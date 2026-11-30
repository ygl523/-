#!/usr/bin/env python3
"""Serve one camera on loopback for viewing through an SSH tunnel.

Use --serial with Orbbec SDK for RGB-D, or --device with ffmpeg for V4L2 MJPEG.
A single capture supplies all viewers; the camera is never opened per viewer.
"""

import argparse
import io
import json
import os
import signal
import subprocess
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Capture:
    def __init__(self, device, size, fps):
        self.device, self.size, self.fps = device, size, fps
        self.condition = threading.Condition()
        self.jpeg = None
        self.frames = 0
        self.started = time.monotonic()
        self.updated = 0.0
        self.error = None
        self.stopping = False
        self.process = subprocess.Popen([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
            "-f", "v4l2", "-input_format", "mjpeg", "-video_size", size,
            "-framerate", str(fps), "-i", device,
            "-c:v", "copy", "-f", "image2pipe", "pipe:1",
        ], stdout=subprocess.PIPE)
        self.thread = threading.Thread(target=self.read_frames, daemon=True)
        self.thread.start()

    def read_frames(self):
        buffer = bytearray()
        try:
            while not self.stopping:
                chunk = self.process.stdout.read1(65536)
                if not chunk:
                    if not self.stopping:
                        self.error = "ffmpeg stopped or camera disconnected"
                    break
                buffer.extend(chunk)
                while True:
                    start = buffer.find(b"\xff\xd8")
                    if start < 0:
                        buffer[:] = buffer[-1:]
                        break
                    end = buffer.find(b"\xff\xd9", start + 2)
                    if end < 0:
                        if start:
                            del buffer[:start]
                        break
                    jpeg = bytes(buffer[start:end + 2])
                    del buffer[:end + 2]
                    with self.condition:
                        self.jpeg = jpeg
                        self.frames += 1
                        self.updated = time.monotonic()
                        self.condition.notify_all()
                if len(buffer) > 16 * 1024 * 1024:
                    raise RuntimeError("Invalid MJPEG stream: no frame boundary within 16 MiB")
        except Exception as exc:
            self.error = str(exc)
        finally:
            with self.condition:
                self.condition.notify_all()

    def status(self):
        now = time.monotonic()
        return {"device": self.device, "size": self.size, "requested_fps": self.fps,
                "frames": self.frames, "average_fps": round(self.frames / max(now - self.started, 0.001), 2),
                "last_frame_age_s": round(now - self.updated, 3) if self.updated else None,
                "error": self.error, "ffmpeg_pid": self.process.pid}

    def close(self):
        self.stopping = True
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        with self.condition:
            self.condition.notify_all()
        self.thread.join(timeout=2)
        self.process.stdout.close()


class OrbbecCapture:
    """Keep one SDK pipeline open; never depend on mutable UVC node numbering."""

    def __init__(self, serial, size, fps, depth_size=None, jpeg_quality=80, color_png=False):
        import cv2
        import numpy as np
        import pyorbbecsdk as ob
        from probe_camera import choose_profiles, describe_profile

        self.cv2, self.np, self.ob = cv2, np, ob
        self.device, self.size, self.fps = serial, size, fps
        self.condition = threading.Condition()
        self.jpeg = self.color_png = self.depth_png = self.depth_preview = None
        self.lossless_color = color_png
        self.frames = 0
        self.started = time.monotonic()
        self.updated = 0.0
        self.error = None
        self.stopping = False
        self.context = ob.Context()
        self.camera = self.context.query_devices().get_device_by_serial_number(serial)
        if self.camera is None:
            raise RuntimeError(f"Camera {serial} unavailable")
        self.pipeline = ob.Pipeline(self.camera)
        info = self.camera.get_device_info()
        self.name, self.firmware = info.get_name(), info.get_firmware_version()
        width, height = map(int, size.split("x"))
        depth_width, depth_height = map(int, depth_size.split('x')) if depth_size else (None, None)
        color_profile, depth_profile = choose_profiles(self.pipeline, width, height, fps, depth_width, depth_height)
        self.jpeg_quality = jpeg_quality
        self.calibration = {"serial": serial, "color": describe_profile(color_profile),
                            "depth": describe_profile(depth_profile), "depth_aligned_to_color": False,
                            "depth_scale_mm": None, "name": self.name, "firmware": self.firmware}
        extrinsic = depth_profile.get_extrinsic_to(color_profile)
        self.calibration['depth_to_color'] = {
            'rotation_row_major': np.asarray(extrinsic.rot).ravel().tolist(),
            'translation_m': (np.asarray(extrinsic.transform).ravel()*0.001).tolist(),
            'source': 'OrbbecSDK depth_profile.get_extrinsic_to(color_profile)',
        }
        self.color_timestamp_ms = self.depth_timestamp_ms = None
        config = ob.Config()
        config.enable_stream(color_profile)
        config.enable_stream(depth_profile)
        self.pipeline.start(config)
        self.thread = threading.Thread(target=self.read_frames, daemon=True)
        self.thread.start()

    def read_frames(self):
        np, cv2, ob = self.np, self.cv2, self.ob
        try:
            while not self.stopping:
                frames = self.pipeline.wait_for_frames(1000)
                if frames is None:
                    continue
                color, depth = frames.get_color_frame(), frames.get_depth_frame()
                if color is None or depth is None:
                    continue
                raw = np.frombuffer(color.get_data(), dtype=np.uint8)
                if color.get_format() == ob.OBFormat.MJPG:
                    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
                elif color.get_format() == ob.OBFormat.RGB:
                    bgr = cv2.cvtColor(raw.reshape(color.get_height(), color.get_width(), 3), cv2.COLOR_RGB2BGR)
                elif color.get_format() == ob.OBFormat.YUYV:
                    bgr = cv2.cvtColor(raw.reshape(color.get_height(), color.get_width(), 2), cv2.COLOR_YUV2BGR_YUY2)
                else:
                    raise RuntimeError(f"Unsupported color format {color.get_format()}")
                if bgr is None:
                    continue
                depth_raw = np.frombuffer(depth.get_data(), dtype=np.uint16).reshape(depth.get_height(), depth.get_width())
                depth_scale = depth.get_depth_scale()
                preview = cv2.applyColorMap(np.uint8(np.clip(depth_raw.astype(np.float32) * depth_scale / 2000 * 255, 0, 255)), cv2.COLORMAP_TURBO)
                preview[depth_raw == 0] = 0
                ok_color, jpg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
                lossless = None
                if self.lossless_color:
                    ok_lossless, color_png = cv2.imencode('.png', bgr, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                    if not ok_lossless: raise RuntimeError('Lossless color encoding failed')
                    lossless = color_png.tobytes()
                ok_depth, png = cv2.imencode(".png", depth_raw, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                ok_preview, depth_jpg = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 75])
                if not (ok_color and ok_depth and ok_preview):
                    raise RuntimeError("Image encoding failed")
                with self.condition:
                    self.jpeg, self.depth_png, self.depth_preview = jpg.tobytes(), png.tobytes(), depth_jpg.tobytes()
                    self.color_png = lossless
                    self.calibration["depth_scale_mm"] = depth_scale
                    self.color_timestamp_ms = color.get_timestamp()
                    self.depth_timestamp_ms = depth.get_timestamp()
                    self.frames += 1
                    self.updated = time.monotonic()
                    self.condition.notify_all()
        except Exception as exc:
            self.error = str(exc)
            with self.condition:
                self.condition.notify_all()

    def status(self):
        now = time.monotonic()
        return {"serial": self.device, "backend": "OrbbecSDK", "size": self.size,
                "requested_fps": self.fps, "frames": self.frames,
                "average_fps": round(self.frames / max(now - self.started, 0.001), 2),
                "last_frame_age_s": round(now - self.updated, 3) if self.updated else None,
                "error": self.error, "capture_pid": os.getpid(), "depth_available": self.depth_png is not None,
                "name": self.name, "firmware": self.firmware,
                "color_png_available": self.color_png is not None,
                "depth_size": f'{self.calibration["depth"]["width"]}x{self.calibration["depth"]["height"]}',
                "color_timestamp_ms": self.color_timestamp_ms, "depth_timestamp_ms": self.depth_timestamp_ms}

    def close(self):
        self.stopping = True
        with self.condition:
            self.condition.notify_all()
        self.thread.join(timeout=3)
        self.pipeline.stop()


def handler_for(capture):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.connection.settimeout(10)
            try:
                self.handle_get()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

        def handle_get(self):
            path = self.path.split("?", 1)[0]
            if path == "/health":
                status = capture.status()
                healthy = status["frames"] > 0 and not status["error"] and status["last_frame_age_s"] < 5
                self.reply(200 if healthy else 503, "application/json", json.dumps(status).encode())
            elif path == "/calibration.json" and hasattr(capture, "calibration"):
                self.reply(200, "application/json", json.dumps(capture.calibration).encode())
            elif path == '/rgbd.zip' and hasattr(capture, 'calibration'):
                with capture.condition:
                    jpeg, depth = capture.jpeg, capture.depth_png
                    metadata = {'health': capture.status(), 'calibration': dict(capture.calibration)}
                    fresh = capture.updated and time.monotonic()-capture.updated < .5
                if not (jpeg and depth and fresh) or capture.error:
                    self.reply(503, 'text/plain', b'No fresh RGB-D frame'); return
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED) as bundle:
                    bundle.writestr('color.jpg', jpeg)
                    bundle.writestr('depth.png', depth)
                    bundle.writestr('metadata.json', json.dumps(metadata))
                self.reply(200, 'application/zip', buffer.getvalue())
            elif path in ("/depth.png", "/depth-preview.jpg"):
                with capture.condition:
                    content = getattr(capture, "depth_png" if path == "/depth.png" else "depth_preview", None)
                    fresh = capture.updated and time.monotonic() - capture.updated < 5
                if content and fresh and not capture.error:
                    self.reply(200, "image/png" if path == "/depth.png" else "image/jpeg", content)
                else:
                    self.reply(503, "text/plain", b"No fresh depth frame available")
            elif path in ("/snapshot.jpg", "/snapshot.png"):
                with capture.condition:
                    jpeg = capture.jpeg if path.endswith('.jpg') else getattr(capture, 'color_png', None)
                    fresh = capture.updated and time.monotonic() - capture.updated < 5
                if jpeg and fresh and not capture.error:
                    self.reply(200, "image/jpeg" if path.endswith('.jpg') else 'image/png', jpeg)
                else:
                    self.reply(503, "text/plain", b"No fresh frame available")
            elif path == "/stream.mjpg":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                sequence = -1
                while not capture.stopping and not capture.error:
                    with capture.condition:
                        capture.condition.wait_for(
                            lambda: capture.frames != sequence or capture.stopping or capture.error,
                            timeout=5)
                        if capture.stopping or capture.error or time.monotonic() - capture.updated > 5:
                            break
                        jpeg, sequence = capture.jpeg, capture.frames
                    if jpeg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " +
                                         str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                        self.wfile.flush()
            elif path == "/":
                page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>CCF 远程相机</title>
<style>body{max-width:960px;margin:32px auto;padding:0 20px;font:16px system-ui;background:#101820;color:#e5eef5}
img{width:100%;max-width:800px;border-radius:12px;background:#000}a{color:#79cfff}pre{white-space:pre-wrap}</style>
<h1>Gemini 335L · 远程实时画面</h1><p>640 × 480 · 10 fps · SSH 回传</p>
<img src="/stream.mjpg" alt="远程相机实时画面"><p><a href="/snapshot.jpg">当前截图</a> · <a href="/depth.png">16 位原始深度</a> · <a href="/calibration.json">相机内参</a></p>
<p>深度预览（未与彩色图对齐）</p><img id="depth" src="/depth-preview.jpg" alt="深度预览">
<pre id="status">正在获取状态…</pre><script>async function update(){try{let r=await fetch('/health');
let s=await r.json();document.getElementById('status').textContent=`已接收 ${s.frames} 帧 · 平均 ${s.average_fps} fps · 最近帧 ${s.last_frame_age_s} 秒前`+(s.error?'\\n'+s.error:'');}
catch(e){document.getElementById('status').textContent='连接中断，请检查 SSH 隧道';}}update();setInterval(update,2000);setInterval(()=>{document.getElementById('depth').src='/depth-preview.jpg?t='+Date.now();},1000);</script></html>'''
                self.reply(200, "text/html; charset=utf-8", page.encode())
            else:
                self.reply(404, "text/plain", b"Not found")

        def reply(self, code, content_type, body):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            if len(args) < 2 or str(args[1]) not in ("200", "503"):
                super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--device", help="Verified V4L2 MJPEG capture device")
    selector.add_argument("--serial", help="Use Orbbec SDK and select an exact camera serial")
    parser.add_argument("--size", default="640x480")
    parser.add_argument("--fps", type=int, default=10)
    parser.add_argument('--depth-size')
    parser.add_argument('--jpeg-quality', type=int, default=80)
    parser.add_argument('--color-png', action='store_true', help='Publish lossless full-resolution color for calibration')
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.device and not Path(args.device).exists():
        parser.error("Camera device does not exist")
    capture = OrbbecCapture(args.serial, args.size, args.fps, args.depth_size, args.jpeg_quality, args.color_png) if args.serial else Capture(args.device, args.size, args.fps)
    server = None
    def stop(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        with capture.condition:
            capture.condition.wait_for(lambda: capture.jpeg is not None or capture.error, timeout=20)
        if not capture.jpeg:
            raise RuntimeError(capture.error or "No frames received within 20 seconds")
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(capture))
        server.daemon_threads = True
        print(json.dumps({"listening": f"http://127.0.0.1:{args.port}", **capture.status()}), flush=True)
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        # A second terminal/parent signal must not interrupt USB cleanup.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if server:
            server.server_close()
        capture.close()


if __name__ == "__main__":
    main()
