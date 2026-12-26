#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Verify exported official-run evidence (tools/export-cts-official-run.py).

Checks the published files against each other; it does not rerun any test.
"""

from __future__ import annotations

import argparse
import collections
import csv
import gzip
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cts_evidence
import cts_inventory

ACCEPTED = {"Pass", "NotSupported", "QualityWarning", "CompatibilityWarning", "Waiver"}
DATA_FILES = {"cases.csv.gz", "cts-run-summary.xml", "notsupported.json", "notsupported.md", "run.json"}
WINDOW_FILE = "window-surface-cases.csv"
WINDOW_PREFIX = "KHR-NoContext."


def require(condition: bool, message: str) -> None:
    if not condition:
        sys.exit(f"official-run evidence: {message}")


def check_logs(logs, expected):
    require(set(logs) == expected, "release run contains resumed or missing QPA logs")
    require(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in logs.values()),
            "malformed raw log hash")


def verify(evidence: Path, require_release=False) -> dict:
    sums = {}
    for line in (evidence / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        require(name not in sums and (evidence / name).resolve().parent == evidence.resolve(),
                f"bad checksum entry {name}")
        require(hashlib.sha256((evidence / name).read_bytes()).hexdigest() == digest,
                f"checksum mismatch: {name}")
        sums[name] = digest
    run = json.loads((evidence / "run.json").read_text())
    require(run["schema"] in (1, 2), "unknown export schema")
    if require_release:
        require(run["cts_release"] == cts_inventory.RELEASE, "wrong or unpinned release")
        require(re.fullmatch(r"[0-9a-f]{40}", run["source_commit"]), "invalid source commit")
        require(re.fullmatch(r"[0-9a-f]{64}", run["eboot_sha256"]), "invalid test binary hash")
    detailed_release = run["schema"] == 2 and run["cts_release"] == cts_inventory.RELEASE
    if detailed_release:
        require(run["cts_revision"] == cts_inventory.REVISION, "wrong release source")
    window = run.get("window_surface_run")
    require(set(sums) == DATA_FILES | ({WINDOW_FILE} if window else set()),
            "incomplete checksum inventory")
    with gzip.open(evidence / "cases.csv.gz", "rt", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = cts_evidence.HEADERS
        require(reader.fieldnames == (columns if run["schema"] == 2 else columns[:3]), "bad CSV header")
        rows = list(reader)
    require(rows and all(None not in row and None not in row.values() for row in rows), "bad CSV row")
    cts_inventory.verify(run["cts_release"], run["sessions"],
                         ((row["session"], row["case"]) for row in rows))
    per_session = collections.defaultdict(collections.Counter)
    seen = set()
    for row in rows:
        key = (row["session"], row["case"])
        require(key not in seen, f"duplicate result {key}")
        seen.add(key)
        require(row["status"] in ACCEPTED, f"{row['case']}: {row['status']}")
        per_session[row["session"]][row["status"]] += 1
    require([s["log"] for s in run["sessions"]] == list(dict.fromkeys(r["session"] for r in rows)),
            "session inventory or order mismatch")
    totals = collections.Counter()
    for index, session in enumerate(run["sessions"], 1):
        require(session["index"] == index, "session index mismatch")
        counts = per_session[session["log"]]
        if require_release or detailed_release:
            check_logs(session["raw_logs_sha256"], {session["log"]})
        if detailed_release:
            cts_evidence.check_status(session["runner_status"], counts)
        require(dict(sorted(counts.items())) == session["results"] and
                sum(counts.values()) == session["cases"], f"{session['log']}: count mismatch")
        totals.update(counts)
    require(sum(totals.values()) == run["totals"]["cases"] == len(rows), "total mismatch")
    require(run["totals"] == dict(totals, cases=len(rows),
                                  warnings=sum(totals[c] for c in cts_evidence.WARNINGS)),
            "status or warning totals mismatch")

    summary = ET.parse(evidence / "cts-run-summary.xml").getroot()
    require(summary.get("Type") == "gl46" and summary.get("Conformant") == "True",
            "runner summary is not conformant")
    runs = list(summary.iter("TestRun"))
    require([e.get("FileName") for e in runs] == [s["log"] for s in run["sessions"]],
            "runner summary sessions mismatch")
    for element, session in zip(runs, run["sessions"]):
        result = element.find("TestResult")
        require(element.get("CmdLine") == session["command_line"], "command line mismatch")
        counts = session["results"]
        require(result is not None and len(element.findall("TestResult")) == 1 and
                int(result.get("Failed")) == 0 and int(result.get("DeviceLost")) == 0 and
                int(result.get("Warnings")) == sum(counts.get(c, 0) for c in cts_evidence.WARNINGS) and
                int(result.get("Waived")) == counts.get("Waiver", 0) and
                int(result.get("Passed")) == session["results"].get("Pass", 0) and
                int(result.get("NotSupported")) == session["results"].get("NotSupported", 0) and
                int(result.get("Executed")) == session["cases"], f"{session['log']}: summary mismatch")

    notsupported = json.loads((evidence / "notsupported.json").read_text())
    require(notsupported["unclassified"] == [], "unjustified NotSupported results")
    if run["schema"] == 2:
        cts_evidence.validate(rows, run["sessions"], notsupported)
        require(cts_evidence.RULES.markdown(notsupported) == (evidence / "notsupported.md").read_text(),
                "classification markdown mismatch")
    require(sum(rule["cases"] for rule in notsupported["rules"].values()) ==
            totals.get("NotSupported", 0), "NotSupported justification count mismatch")
    for session in run["sessions"]:
        key = session["log"].removesuffix(".qpa")
        require(notsupported["sessions"][key]["results"] == session["results"],
                "classification session totals mismatch")
        require(sum(notsupported["sessions"][key]["not_supported"].values()) ==
                session["results"].get("NotSupported", 0), f"{session['log']}: NotSupported mismatch")

    if window:
        # Every surface-type NotSupported result of the official run passes in the window run.
        skipped = {(row["session"], row["case"]) for row in rows
                   if row["status"] == "NotSupported" and row["case"].startswith(WINDOW_PREFIX)}
        with (evidence / WINDOW_FILE).open(newline="") as stream:
            reader = csv.DictReader(stream)
            require(reader.fieldnames == cts_evidence.HEADERS[:3], "bad supplementary header")
            window_rows = list(reader)
            require(all(None not in row and None not in row.values() for row in window_rows),
                    "bad supplementary row")
        require(window["environment"] == "PS5_CTS_OFFSCREEN_WINDOW=1", "wrong supplementary mode")
        require(all(row["status"] == "Pass" for row in window_rows), "window run has a result other than Pass")
        ran = {(row["session"], row["case"]) for row in window_rows}
        require(len(ran) == len(window_rows) == window["cases"], "window run count mismatch")
        sessions = collections.Counter(name for name, _ in ran)
        if require_release or detailed_release:
            check_logs(window["raw_logs_sha256"], set(sessions))
        if detailed_release:
            require(set(window["runner_status"]) == set(sessions), "supplementary status mismatch")
            for name, count in sessions.items():
                cts_evidence.check_status(window["runner_status"][name], {"Pass": count})
        require(ran == {key for key in seen if key[1].startswith(WINDOW_PREFIX)},
                "supplementary inventory mismatch")
        require(skipped <= ran and len(skipped) == window["covers_not_supported"],
                "window run does not cover the surface-type results")
        require(sum(rule["cases"] for rule in notsupported["rules"].values()
                    if rule["class"] == "surface-type") == len(skipped),
                "surface-type justification count mismatch")
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--require-release", action="store_true",
                        help="require the pinned release rather than a development fixture")
    parser.add_argument("--baseline", type=Path, help="also verify and compare a previous export")
    parser.add_argument("--diff", type=Path, help="write the exact case comparison as JSON")
    args = parser.parse_args()
    if args.diff and not args.baseline:
        parser.error("--diff requires --baseline")
    try:
        run = verify(args.evidence, args.require_release)
        if args.baseline:
            verify(args.baseline, args.require_release)
            delta = cts_evidence.compare(args.baseline, args.evidence)
            print("Comparison", " ".join(f"{k}={len(v)}" for k, v in delta.items()
                                         if isinstance(v, list)))
            encoded = json.dumps(delta, indent=2) + "\n"
            if args.diff:
                args.diff.write_text(encoded)
            else:
                print(encoded, end="")
            require(not (delta["added"] or delta["missing"]), "baseline case inventory changed")
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError) as exc:
        parser.error(str(exc))
    totals = run["totals"]
    window = run.get("window_surface_run")
    print(f"PASS: {args.evidence.name}: {totals['cases']} results in {len(run['sessions'])} sessions, "
          f"{totals.get('Pass', 0)} Pass, {totals.get('NotSupported', 0)} justified NotSupported, "
          f"{totals['warnings']} warnings, 0 failures" +
          (f"; window run {window['cases']} Pass" if window else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
