#!/usr/bin/env python3
"""Run offline tests and save a machine-readable report under this add-on."""
import argparse
import io
import json
from pathlib import Path
import platform
import unittest

import cv2
from locate import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT) or output.exists():
        parser.error("Report must be a new file below this add-on")
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    report = {"python": platform.python_version(), "opencv": cv2.__version__,
              "tests_run": result.testsRun, "success": result.wasSuccessful(),
              "errors": len(result.errors), "failures": len(result.failures),
              "test_log": log.getvalue()}
    if args.before and args.after:
        before = json.loads(args.before.read_text())
        after = json.loads(args.after.read_text())
        added = sorted(set(after)-set(before))
        removed = sorted(set(before)-set(after))
        changed = sorted(p for p in set(before)&set(after) if before[p] != after[p])
        report["preservation"] = {"before_file_count": len(before), "after_file_count": len(after),
                                  "added": added, "removed": removed, "changed": changed,
                                  "unchanged": not (added or removed or changed),
                                  "scope": "Two existing projects including environments; excludes logs, reports, caches, .git, .tools"}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print(json.dumps({k:v for k,v in report.items() if k != "test_log"}))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
