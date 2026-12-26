# SPDX-License-Identifier: GPL-3.0-or-later
"""Public CTS row format and comparisons across historical and detailed exports."""

import collections
import csv
import gzip
import importlib
import re

from cts_inventory import configuration

RULES = importlib.import_module("cts-notsupported-report")
HEADERS = ["session", "case", "status", "configuration", "reason", "rule_id"]
WARNINGS = {"QualityWarning", "CompatibilityWarning"}


def check_status(text, counts):
    """Check the runner's independent, final status against the accepted QPA results."""
    expected = dict(complete=1, executed=sum(counts.values()), passed=counts.get("Pass", 0),
                    failed=0, not_supported=counts.get("NotSupported", 0),
                    warnings=sum(counts.get(code, 0) for code in WARNINGS),
                    waived=counts.get("Waiver", 0), device_lost=0)
    fields = " ".join(f"{key}={value}" for key, value in expected.items())
    if not re.fullmatch(re.escape(fields) + r" seconds=[0-9]+\.[0-9]", text):
        raise ValueError("runner status missing, incomplete or inconsistent with QPA results")


def read_status(run, name, counts, logs):
    if set(logs) != {name}:
        raise ValueError(f"{name}: release run requires one continuous log")
    status = (run / (name + ".status")).read_text().strip()
    check_status(status, counts)
    return status


def public_reason(case, code, detail):
    if code == "Pass":
        return "Pass"
    text = " ".join(detail.split())
    text = re.sub(r"(?<!\S)(?:[A-Za-z]:[\\/]|/)[^\s]+", "<path>", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<address>", text)
    if not text or not text.isprintable() or len(text) > 512:
        raise ValueError(f"{case}: review missing, non-text or long {code} reason before publishing")
    return text


def rule_id(case, code, reason):
    if code == "NotSupported":
        index = RULES.classify(case, reason)
        if index is None:
            raise ValueError(f"{case}: NotSupported results are not justified")
        return f"ns-{index}"
    return f"status-{code}"


def detailed(name, args, expected, results):
    config = configuration(args)
    for case in expected:
        status, detail = results[case]
        reason = public_reason(case, status, detail)
        yield name, case, status, config, reason, rule_id(case, status, reason)


def validate(rows, sessions, report):
    """Independently rebuild the report with reasons from the distributed CSV."""
    configs = {s["log"]: configuration(s["command_line"].split()) for s in sessions}
    collected = collections.defaultdict(dict)
    for row in rows:
        name, case, status = row["session"], row["case"], row["status"]
        if row["configuration"] != configs.get(name):
            raise ValueError(f"{case}: configuration mismatch")
        why = public_reason(case, status, row["reason"])
        if row["reason"] != why or row["rule_id"] != rule_id(case, status, why):
            raise ValueError(f"{case}: public reason or classification rule mismatch")
        collected[name.removesuffix(".qpa")][case] = (status, why)
    reproduced = RULES.report_results(report["run"], sorted(collected.items()))
    if report != reproduced:
        raise ValueError("classification report disagrees with per-case evidence")


def index(evidence):
    with gzip.open(evidence / "cases.csv.gz", "rt", encoding="utf-8", newline="") as stream:
        return {(row["session"], row["case"]): row["status"] for row in csv.DictReader(stream)}


def compare(baseline, current):
    before, after = index(baseline), index(current)

    def describe(keys):
        return [dict(session=k[0], case=k[1], before=before.get(k), after=after.get(k))
                for k in sorted(keys)]

    out = {"baseline": baseline.name, "candidate": current.name,
           "missing": describe(before.keys() - after.keys()),
           "added": describe(after.keys() - before.keys()),
           "changed": describe(k for k in before.keys() & after.keys() if before[k] != after[k])}
    for key, statuses in (("warnings", WARNINGS), ("waivers", {"Waiver"})):
        out[key] = describe(k for k in before.keys() | after.keys()
                            if before.get(k) in statuses or after.get(k) in statuses)
    return out
