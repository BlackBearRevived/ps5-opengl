#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check only the independent 1080p PS5 window diagnostics for sessions 3–6."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import re

import cts_evidence
import cts_inventory

RESULTS = importlib.import_module("cts-runner-results")
PREFIX = "[ps5-opengl-cts] native-"


def check(run, mustpass):
    pin = json.loads(cts_inventory.INVENTORY.read_text())["sessions"]
    if RESULTS.plan(run) != [(item["log"], item["command_line"].split()) for item in pin]:
        raise ValueError("unexpected reference plan")
    sessions = pin[2:6]
    names = {"native-" + item["log"] for item in sessions}
    if {p.name for p in run.glob("*.qpa*")} != names | {n + ".status" for n in names}:
        raise ValueError("missing or mixed native window logs")
    if (run / "crashes.txt").exists() and (run / "crashes.txt").read_text().strip():
        raise ValueError("crash during native window run")

    contexts = {}
    reused = {}
    resets = {}
    for line in (run / "stdout.txt").read_text(errors="replace").splitlines():
        if not line.startswith(PREFIX):
            continue
        detail = line[len(PREFIX):]
        start = re.fullmatch(r"session=([3-6])", detail)
        if start:
            index = int(start[1])
            if index != 3 + len(contexts):
                raise ValueError("duplicate or out-of-order native window session")
            contexts[index] = []
            reused[index] = []
            resets[index] = []
            continue
        match = re.fullmatch(r"window config=1 size=1920x1080 double=1 gl=(\d\.\d) "
                             r"reused=([01]) reset=(lose|none|default)", detail)
        if not match or not contexts:
            raise ValueError("invalid native window observation")
        contexts[index].append(match[1])
        reused[index].append(match[2] == "1")
        resets[index].append(match[3])

    # Uniform preservation requires a base context and four shared contexts.
    # They must all bind the same physical window in this diagnostic.
    if (contexts.get(4) != ["4.0"] * 5 or reused.get(4) != [False, True, True, True, True]
            or resets.get(4) != ["lose"] * 5):
        raise ValueError("incomplete GL 4.0 native window sharing group")

    report = []
    for item in sessions:
        index = item["index"]
        name = "native-" + item["log"]
        cases = RESULTS.case_list(item["command_line"].split(), mustpass)
        if not cases or cts_inventory.digest(cases) != item["cases_sha256"]:
            raise ValueError(f"{name}: incorrect case list")
        path = run / name
        records, partial = RESULTS.parse_qpa(path)
        if (partial or set(records) != set(cases) or not contexts.get(index) or
                any(code != "Pass" for code, _ in records.values())):
            raise ValueError(f"{name}: missing window, incomplete or non-passing cases")
        params = [line for line in path.read_text(errors="replace").splitlines()
                  if line.startswith("#sessionInfo commandLineParameters ")]
        for key, value in (("surface-type", "window"), ("gl-config-id", "1"),
                           ("surface-width", "1920"), ("surface-height", "1080")):
            if len(params) != 1 or re.findall(r'--deqp-' + key + r'=([^\s"]+)', params[0]) != [value]:
                raise ValueError(f"{name}: incorrect {key}")
        status = (run / (name + ".status")).read_text().strip()
        cts_evidence.check_status(status, {"Pass": len(cases)})
        report.append(dict(index=index, log=name, log_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           requested_gl_versions=contexts[index], reused_windows=reused[index],
                           reset_strategies=resets[index], status=status, passed=cases))
    return dict(mode="PS5_CTS_NATIVE_WINDOW=1", config=1, width=1920, height=1080,
                double_buffered=True, sessions=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--mustpass", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.run, args.mustpass), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
