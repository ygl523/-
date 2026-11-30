#!/usr/bin/env python3
"""Local task control for both complete seven-axis P7 arms."""
import argparse
from datetime import datetime
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import threading
import time

from arm_control_driver import HardwareDriver, SimulationDriver
from arm_control_engine import ControlEngine
from feedback_diagnostics import attach_feedback_diagnostics
from arm_safety import load as load_safety
from control_visuals import VisualResources
from control_io import AsyncAudit, run_control_loop

ROOT = Path(__file__).resolve().parents[1]


def handler_for(engine, csrf, port):
    visuals = VisualResources(engine.driver.simulated)
    nonce = secrets.token_urlsafe(24)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, payload, content_type="application/json", encoding=None):
            data = (json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
                    if content_type == "application/json" else payload)
            if content_type.startswith("text/html"):
                data = data.replace(b"{{CSP_NONCE}}", nonce.encode())
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            self.wfile.write(data)

        def valid_host(self):
            return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

        def do_GET(self):
            if not self.valid_host():
                return self.respond(403, {"error": "Host rejected"})
            if self.path == "/api/state":
                return self.respond(200, engine.state())
            if self.path == "/api/session":
                return self.respond(200, {"csrf": csrf})
            resource = visuals.read(self.path, "gzip" in self.headers.get("Accept-Encoding", ""))
            if resource:
                status, kind, data, encoding = resource
                # JSON resources here are already serialized bytes.
                return self.respond(status, data, kind + "; charset=utf-8" if kind == "application/json" else kind, encoding)
            self.respond(404, {"error": "Not found"})

        def do_POST(self):
            host = self.headers.get("Host", "")
            if (not self.valid_host() or self.headers.get("Origin") not in (None, f"http://{host}")
                    or not secrets.compare_digest(self.headers.get("X-CCF-CSRF", ""), csrf)
                    or self.headers.get("Content-Type") != "application/json"):
                return self.respond(403, {"error": "Control request origin or token rejected"})
            if self.path not in ("/api/claim", "/api/command"):
                return self.respond(404, {"error": "Not found"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError("Invalid request size")
                self.connection.settimeout(2)
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError("JSON object required")
                result = (engine.claim() if self.path == "/api/claim"
                          else engine.command(payload))
                self.respond(200, result)
            except (ValueError, TypeError) as exc:
                self.respond(409, {"error": str(exc)})
            except Exception as exc:
                self.respond(503, {"error": str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--deadline", help="Optional shutdown time: ISO timestamp including UTC offset")
    parser.add_argument("--parent-pid", type=int, help="Follow the existing pipeline during an arm-only reload")
    parser.add_argument("--parent-run-id")
    args = parser.parse_args()
    if bool(args.parent_pid) != bool(args.parent_run_id):
        parser.error('--parent-pid and --parent-run-id must be provided together')
    deadline = None
    if args.deadline:
        parsed = datetime.fromisoformat(args.deadline)
        if parsed.tzinfo is None:
            parser.error("--deadline needs an explicit UTC offset")
        deadline = parsed.timestamp()
        if deadline <= time.time():
            parser.error("--deadline must be in the future")
    if not 1024 <= args.port <= 65535:
        parser.error("Invalid port")
    (ROOT / "reports").mkdir(exist_ok=True)
    lock_name = "arm-simulation.lock" if args.simulate else "arm-control.lock"
    lock = (ROOT / "reports" / lock_name).open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    audit = AsyncAudit(ROOT / "reports" / ("arm-simulation.jsonl" if args.simulate else "arm-control.jsonl"))
    sides = ("left", "right")
    driver = None
    try:
        safety_settings = load_safety()
        driver = SimulationDriver(audit) if args.simulate else HardwareDriver(audit)
        engine = ControlEngine(driver, deadline=deadline, audit=audit, safety_settings=safety_settings)
        attach_feedback_diagnostics(engine)
    except BaseException:
        if driver is not None:
            driver.close()
        audit.close()
        raise
    server = None
    stop = threading.Event()
    def worker():
        run_control_loop(engine, stop, lambda: server.shutdown())
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    def follow_parent():
        while not stop.wait(.2):
            try:
                os.kill(args.parent_pid, 0)
                parent = json.loads((ROOT / 'reports/local-pipeline.json').read_text())
                if (parent.get('pid') == args.parent_pid and not parent.get('stopped')
                        and parent.get('run_id') == args.parent_run_id):
                    continue
            except (OSError, ValueError):
                pass
            server.shutdown()
            return
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    thread = threading.Thread(target=worker, daemon=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(engine, secrets.token_urlsafe(32), args.port))
        thread.start()
        if args.parent_pid:
            threading.Thread(target=follow_parent, daemon=True).start()
        audit({"event": "start", "simulated": args.simulate, "allowed_sides": sides, "observe_sides": sorted(engine.observe_sides), "deadline_unix": deadline})
        print(f"{'SIMULATION' if args.simulate else 'HARDWARE'} http://127.0.0.1:{args.port}/; allowed sides: {sides}", flush=True)
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(timeout=2)
        engine.close()
        if server:
            server.server_close()
        audit({"event": "closed"})
        audit.close()


if __name__ == "__main__":
    main()
