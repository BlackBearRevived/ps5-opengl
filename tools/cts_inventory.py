#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pin the PS5 GL 4.6 runner plan using only upstream must-pass manifests."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

RELEASE = "opengl-cts-4.6.8.1"
REVISION = "067e8832315e79817ede1c4863804e440f5d1c80"
INVENTORY = (Path(__file__).resolve().parents[1] /
             "conformance/vk-gl-cts/gl46-4.6.8.1-inventory.json")


def digest(cases):
    return hashlib.sha256("".join(f"{case}\n" for case in cases).encode()).hexdigest()


def options(args):
    return dict(arg.removeprefix("--deqp-").split("=", 1)
                for arg in args if arg.startswith("--deqp-") and "=" in arg)


def configuration(args):
    opts = options(args)
    keys = ("gl-context-type", "gl-config-id", "gl-config-name", "surface-type",
            "surface-width", "surface-height", "base-seed")
    return " ".join(f"{key}={opts[key]}" for key in keys if key in opts) or "default"


def build(data):
    """Expand the release runner's EGL configuration selection, independently of QPA."""
    sessions = []
    # First available EGL config for AOSP, no-context and single-config cases.
    # The four main sessions use the conformance config. Both select EGL id 2.
    for suite in ("aosp_mustpass", "khronos_mustpass_noctx", "khronos_mustpass_single",
                  "khronos_mustpass"):
        path = Path("gl_cts/data/mustpass/gl") / suite / "main"
        manifest = ET.parse(data / path / "mustpass.xml")
        entries = list(manifest.iter("Configuration"))
        if suite == "khronos_mustpass":
            entries = [e for e in entries if e.attrib["caseListFile"] == "gl46-main.txt"
                       and e.attrib["useForFirstEGLConfig"] == "True"]
        for number, entry in enumerate(entries):
            file = entry.attrib["caseListFile"]
            if suite == "khronos_mustpass_single" and file != "gl46-khr-single.txt":
                continue
            cases = [s.strip() for s in (data / path / file).read_text().splitlines() if s.strip()]
            if len(cases) != len(set(cases)) or not cases:
                raise ValueError(f"empty or duplicate case list {file}")
            cfg = 2 if suite == "khronos_mustpass" else 1
            opts = options(entry.attrib["commandLine"].split())
            w, h = opts["surface-width"], opts["surface-height"]
            seed = opts.get("base-seed", "-1")
            surface = opts.get("surface-type", "pbuffer")
            log = f"config-{Path(file).stem}-cfg-{cfg}-run-{number}-width-{w}-height-{h}"
            if seed != "-1":
                log += f"-seed-{seed}"
            args = [f"--deqp-caselist-file={(path / file).as_posix()}",
                    f"--deqp-screen-rotation={opts['screen-rotation']}",
                    f"--deqp-surface-width={w}", f"--deqp-surface-height={h}",
                    f"--deqp-watchdog={opts['watchdog']}", f"--deqp-base-seed={seed}"]
            if surface == "fbo":
                args.append(f"--deqp-gl-config-name={opts['gl-config-name']}")
            args += [f"--deqp-surface-type={surface}", "--deqp-gl-config-id=2",
                     "--deqp-gl-context-type=egl"]
            sessions.append(dict(index=len(sessions) + 1, log=log + "-egl.qpa",
                                 command_line=" ".join(args), cases=len(cases),
                                 cases_sha256=digest(cases)))
    if len(sessions) != 11 or sum(s["cases"] for s in sessions) != 122799:
        raise ValueError("unexpected release matrix size")
    return dict(cts_release=RELEASE, revision=REVISION, sessions=sessions)


def verify(release, sessions, pairs):
    """Check contiguous ordered sessions and every ordered case against the release pin."""
    if release != RELEASE:
        return
    expected = json.loads(INVENTORY.read_text())
    if expected["cts_release"] != RELEASE or expected["revision"] != REVISION:
        raise ValueError("unexpected CTS inventory source")
    if len(sessions) != len(expected["sessions"]):
        raise ValueError("release session inventory mismatch")
    pairs = iter(pairs)
    for actual, pin in zip(sessions, expected["sessions"]):
        for key in ("index", "log", "command_line", "cases"):
            if actual.get(key) != pin[key]:
                raise ValueError(f"release session {pin['index']} {key} mismatch")
        names = []
        for _ in range(pin["cases"]):
            name, case = next(pairs, (None, None))
            if name != pin["log"]:
                raise ValueError("release result order mismatch")
            names.append(case)
        if digest(names) != pin["cases_sha256"]:
            raise ValueError(f"{pin['log']}: must-pass inventory mismatch")
    if next(pairs, None) is not None:
        raise ValueError("extra release results")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="upstream external/openglcts/data")
    parser.add_argument("--print", action="store_true", help="print a proposed pin for review")
    args = parser.parse_args()
    proposed = build(args.data)
    if args.print:
        print(json.dumps(proposed, indent=2))
    elif proposed != json.loads(INVENTORY.read_text()):
        parser.error("the release must-pass sources do not match the pinned inventory")
    else:
        print(f"{RELEASE}: all 11 ordered sessions and 122799 must-pass results match")


if __name__ == "__main__":
    main()
