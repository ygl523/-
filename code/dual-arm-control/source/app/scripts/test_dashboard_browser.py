#!/usr/bin/env python3
"""Browser integration test; only UI-local sliders, no hardware writes."""
import argparse
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8768")
    parser.add_argument("--output", default="reports/dashboard-browser")
    parser.add_argument("--live-cameras", action="store_true")
    parser.add_argument("--live-joints", action="store_true", help="Require real 10+12 partial telemetry at the target")
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1500, "height": 1200}, device_scale_factor=1)
        errors, commands = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: commands.append(req.url) if req.method not in ("GET", "HEAD") else None)
        page.goto(args.url, wait_until="domcontentloaded")
        page.wait_for_function("window.dashboardDiagnostics?.modelReady === true", timeout=120000)
        page.wait_for_selector(".camera-card", timeout=10000)
        assert page.locator(".camera-card").count() == 3
        assert page.locator(".joint-row").count() == 26
        baseline_badge = "部分反馈" if args.live_joints else "未接入"
        page.wait_for_function("expected => document.querySelector('#joint-badge').textContent === expected", arg=baseline_badge)
        if args.live_joints:
            assert page.locator('.joint-state', has_text="实测").count() == 10
            assert page.locator('.joint-state', has_text="近似映射").count() == 12
            assert page.locator('.joint-state', has_text="未接入").count() == 4
            assert "22 / 26" in page.locator('#joint-coverage').inner_text()
        if args.live_cameras:
            page.wait_for_function("document.querySelector('#camera-count').textContent.includes('3 / 3')", timeout=40000)
            page.wait_for_function("[...document.querySelectorAll('.camera-card img')].every(i=>i.complete&&i.naturalWidth===640&&!i.classList.contains('hidden'))", timeout=30000)
            for select in page.locator(".camera-card select").all():
                select.select_option("depth-preview.jpg")
            page.wait_for_timeout(1500)
            assert page.locator(".camera-view img:not(.hidden)").count() == 3
            for select in page.locator(".camera-card select").all():
                select.select_option("snapshot.jpg")
        # VM device assignments can change across daily windows. A page left
        # open must remove the old camera card rather than accumulating cards.
        camera_baseline = page.request.get(args.url + "/api/cameras").json()
        replaced_serial = camera_baseline["cameras"][0]["serial"]
        replacement = {**camera_baseline, "cameras": [
            {**camera_baseline["cameras"][0], "serial": "browser-test-camera", "healthy": False},
            *camera_baseline["cameras"][1:]]}
        page.route("**/api/cameras", lambda route: route.fulfill(json=replacement))
        page.wait_for_selector('.camera-card[data-serial="browser-test-camera"]')
        assert page.locator(".camera-card").count() == 3
        assert page.locator(f'.camera-card[data-serial="{replaced_serial}"]').count() == 0
        page.unroute("**/api/cameras")
        page.wait_for_selector(f'.camera-card[data-serial="{replaced_serial}"]')
        assert page.locator(".camera-card").count() == 3
        page.locator("#preview-mode").check()
        slider = page.locator('.joint-row input[type="range"]').first
        slider.fill("0.2")
        assert page.locator(".joint-state").first.inner_text() == "预览值"
        assert "11.5" in page.locator(".joint-value").first.inner_text()
        page.locator("#preview-mode").uncheck()
        if not args.live_joints:
            assert page.locator(".joint-value").first.inner_text() == "—"
            assert "非实机姿态" in page.locator("#viewer-notice").inner_text()
        # These fixtures exist only in this headless browser's intercepted GETs.
        # Nothing is written to the remote telemetry file or any hardware.
        sample = {"status": "partial", "positions": {"arm_left_L1_Joint": 0.2},
                  "source": "browser-test-fixture", "timestamp_unix": time.time(), "age_s": 0.1,
                  "measured_count": 1, "reason": "浏览器测试夹具 · 非实机"}
        page.route("**/api/joints", lambda route: route.fulfill(json=sample))
        page.wait_for_function("window.dashboardDiagnostics.displayedJointValues.arm_left_L1_Joint === 0.2")
        assert page.locator("#joint-badge").inner_text() == "部分反馈"
        definitions = page.request.get(args.url + "/api/model").json()["joints"]
        positions, quality, raw = {}, {}, {}
        for joint in definitions:
            name = joint["name"]
            if name.startswith("arm_"):
                if name.endswith(("6_Joint", "7_Joint")):
                    continue
                positions[name] = max(joint["lower"], min(0.2, joint["upper"]))
                quality[name] = "measured_rad"
            else:
                positions[name] = (joint["lower"] + joint["upper"]) / 2
                quality[name] = "estimated_from_raw"
                raw[name] = 128
        sample = {**sample, "positions": positions, "quality": quality, "raw_by_joint": raw,
                  "measured_count": 22, "direct_count": 10, "estimated_count": 12}
        page.wait_for_function("document.querySelector('#joint-coverage').textContent.includes('10 实测 / 12 映射')")
        assert page.locator('.joint-state', has_text="实测").count() == 10
        assert page.locator('.joint-state', has_text="近似映射").count() == 12
        assert page.locator('.joint-state', has_text="未接入").count() == 4
        hand_value = page.locator('.joint-row[data-joint="hand_left_lh_thumb_cmc_pitch"] .joint-value')
        assert "128/255" in hand_value.get_attribute("title")
        assert "手部近似映射" in page.locator("#viewer-notice").inner_text()
        sample = {**sample, "status": "stale", "age_s": 3, "reason": "测试夹具已过期"}
        page.wait_for_function("window.dashboardDiagnostics.displayedJointValues.arm_left_L1_Joint === 0")
        assert page.locator("#joint-badge").inner_text() == "反馈过期"
        page.unroute("**/api/joints")
        page.wait_for_function("expected => document.querySelector('#joint-badge').textContent === expected", arg=baseline_badge)
        page.screenshot(path=str(output.with_suffix(".png")), full_page=True)
        diagnostics = page.evaluate("window.dashboardDiagnostics")
        assert not diagnostics["meshErrors"], diagnostics
        assert not errors, errors
        assert not commands, commands
        # A broken telemetry connection must stay visibly offline.
        page.route("**/api/joints", lambda route: route.abort())
        page.wait_for_timeout(1000)
        assert "连接中断" in page.locator("#joint-status").inner_text()
        page.unroute("**/api/joints")
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(1000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(output.with_name(output.name + "-mobile").with_suffix(".png")), full_page=True)
        result = {"url": args.url, "live_cameras": args.live_cameras, "live_joints": args.live_joints, "diagnostics": diagnostics,
                  "page_errors": errors, "non_read_requests": commands,
                  "checks": ["model meshes", "26 joints", "3 camera cards", "camera reassignment removes old cards", "preview isolation", "10 measured / 12 mapped / 4 missing fixture", "raw hand tooltips", "partial/stale telemetry fixtures", "connection loss", "mobile layout"]}
        output.with_suffix(".json").write_text(json.dumps(result, indent=2)+"\n")
        print(json.dumps(result, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
