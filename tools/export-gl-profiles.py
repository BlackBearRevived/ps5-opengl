#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Extract a complete paired Core / Compatibility inventory from the contracts app."""
import argparse
import hashlib
import json
from pathlib import Path
import re

GATE = Path(__file__).resolve().parents[1] / "tests/ps5/egl_public_gl46_contracts.c"
LIMITS = set(re.findall(r"LIMIT\((GL_[A-Z0-9_]+)\)", GATE.read_text()))
LIMITS.update(f"GL_MAX_COMPUTE_WORK_GROUP_{key}[{i}]"
              for key in ("SIZE", "COUNT") for i in range(3))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def parse(text):
    lines = text.splitlines()
    events = [s.removeprefix("[ps5-contract] ") for s in lines if s.startswith("[ps5-contract] ")]
    require(len(events) == 9 and events[0] == "begin" and events[-1] == "result=PASS",
            "incomplete, failed or repeated contracts gate")
    require([s for s in lines if s.startswith("[ps5-opengl-native] gate completed")] ==
            ["[ps5-opengl-native] gate completed status=0"], "missing clean return")
    require(re.fullmatch(r"configs=PASS largest=[1-9][0-9]*x8 order=2,1", events[1]),
            "missing config and largest-pbuffer coverage")
    require(events[3] == "compatibility=PASS client_arrays=1 display_list=1 immediate=1",
            "missing compatibility pixel checks")
    require(events[5] == "sharing=PASS no_error=both reset=both texture_program_pixel=1",
            "missing sharing checks")
    require(events[6:8] == [f"lifetime=PASS glthread_request={i} separate_read_draw=1 reinitialize=1"
                           for i in (0, 1)], "missing lifetime checks")
    scope = [s for s in lines if s.startswith(("[ps5-contract] lifetime=", "[ps5-egl] glthread="))]
    require(scope == ["[ps5-contract] " + events[6], "[ps5-egl] glthread=1",
                      "[ps5-egl] glthread=1", "[ps5-contract] " + events[7]],
            "missing GLThread activation in the requested lifetime")
    require(all(s.startswith(("[ps5-profile] core ", "[ps5-profile] compatibility "))
                for s in lines if s.startswith("[ps5-profile]")), "unknown profile")
    profiles = {}
    for name, mask, index in (("core", 1, 4), ("compatibility", 2, 2)):
        prefix = f"[ps5-profile] {name} "
        record = {"limits": {}, "extensions": []}
        for row in lines:
            if not row.startswith(prefix):
                continue
            key, value = row[len(prefix):].split(" ", 1)
            if key == "extension":
                require(re.fullmatch(r"GL_[A-Za-z0-9_]+", value), "bad extension")
                record["extensions"].append(value)
            elif key == "limit":
                token, count = value.split()
                require(token not in record["limits"] and count.isdecimal(), "bad or repeated limit")
                record["limits"][token] = int(count)
            else:
                require(key in {"renderer", "count", "version", "shading"} and key not in record,
                        "unexpected or duplicate profile information")
                require(value.isprintable() and "/" not in value and "\\" not in value, "unsafe field")
                record[key] = int(value) if key == "count" else value
        require(record["renderer"] and re.match(r"4\.6(\s|$)", record["version"]) and
                re.match(r"4\.60(\s|$)", record["shading"]), "version mismatch")
        require(set(record["limits"]) == LIMITS, "missing or unexpected limits")
        count = record["count"]
        require(count > 0 and len(record["extensions"]) == len(set(record["extensions"])) == count,
                "extension set incomplete or repeated")
        require(events[index] == f"profile={name} version=4.6 mask={mask} extensions={count}",
                "profile summary mismatch")
        record["extensions"].sort()
        profiles[name] = record
    a, b = profiles["core"], profiles["compatibility"]
    return dict(profiles=profiles, checks=events, glthread_enabled_contexts=2,
                core_only=sorted(set(a["extensions"]) - set(b["extensions"])),
                compatibility_only=sorted(set(b["extensions"]) - set(a["extensions"])),
                differing_limits=sorted(k for k in LIMITS if a["limits"][k] != b["limits"][k]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--eboot", type=Path, required=True)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--sdk-revision", required=True)
    parser.add_argument("--app-revision", required=True)
    args = parser.parse_args()
    try:
        report = parse(args.log.read_text())
        for sha in (args.sdk_revision, args.app_revision):
            require(re.fullmatch(r"[0-9a-f]{40}", sha), "expected full source commit IDs")
        report.update(schema=1, app_revision=args.app_revision, sdk_revision=args.sdk_revision,
                      app_sha256=hashlib.sha256(args.eboot.read_bytes()).hexdigest(),
                      sdk_manifest_sha256=hashlib.sha256((args.sdk / "manifest.sha256").read_bytes()).hexdigest())
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
