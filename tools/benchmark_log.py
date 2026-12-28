# SPDX-License-Identifier: GPL-3.0-or-later
"""Common validation and CLI for the native performance gates."""

import argparse
import hashlib
import json
from pathlib import Path
import re


def gate(text, tag):
    lines = text.splitlines()
    exits = [s for s in lines if s.startswith("[ps5-opengl-native] gate completed")]
    records = [s for s in lines if s.startswith(f"[{tag}]")]
    if (exits != ["[ps5-opengl-native] gate completed status=0"] or not records
            or records[-1] != f"[{tag}] result=PASS"
            or re.search(r"\[ps5-gallium\] draw(?:-rejected| dropped)", text)):
        raise ValueError(f"incomplete or failed {tag} capture")
    return records[:-1]


def timer_source(text):
    tag = "[ps5-timer-source]"
    if tag not in text:
        return None
    lines = [s for s in text.splitlines() if s.startswith(tag + " ")]
    if len(lines) != 1 or text.count(tag) != 1:
        raise ValueError("ambiguous timer source")
    source = fields(lines[0], ("gpu", "frequency_hz"))
    if (source["gpu"] not in (0, 1) or not 0 < source["frequency_hz"] < 1 << 32 or
            (not source["gpu"] and source["frequency_hz"] != 1_000_000_000)):
        raise ValueError("invalid timer source or frequency")
    return source


def fields(line, names, skip=1):
    values = line.split()[skip:]
    if (len(names) != len(values) or
            any(not re.fullmatch(k + r"=[0-9]+", v) for k, v in zip(names, values))):
        raise ValueError("missing, duplicated or invalid counters")
    return {k: int(v.split("=")[1]) for k, v in zip(names, values)}


def summary(text, tag, keys):
    lines = [s for s in text.splitlines() if s.startswith(tag + " ")]
    if len(lines) != 1 or text.count(tag) != 1:
        raise ValueError(f"missing or duplicate {tag}")
    return fields(lines[0], keys)


def queue_profile(text):
    queue = summary(text, "[ps5-queue-summary]",
                    ("batches", "entries", "submissions", "retired", "blocking", "wait_ns"))
    reuse = summary(text, "[ps5-descriptor-reuse]", ("hits", "misses", "retained"))
    if not (0 < queue["batches"] == queue["retired"] <= queue["submissions"] <= queue["entries"]
            and queue["blocking"] <= queue["retired"] and (queue["blocking"] or not queue["wait_ns"])):
        raise ValueError("inconsistent queue retirement")
    if reuse["retained"] > 768 or not reuse["hits"] or not reuse["misses"]:
        raise ValueError("invalid descriptor reuse totals")
    result = dict(queue=queue, descriptors=reuse)
    if "[ps5-queue-pauses]" in text:
        pauses = summary(text, "[ps5-queue-pauses]", ("past_spin", "full_sleeps", "peak_wait_ns"))
        if (pauses["past_spin"] > queue["blocking"] or
                (pauses["full_sleeps"] and not pauses["past_spin"]) or
                not pauses["peak_wait_ns"] <= queue["wait_ns"] <= pauses["peak_wait_ns"] * queue["blocking"]):
            raise ValueError("invalid blocking wait counts")
        result["pauses"] = pauses
    return result


def run(check, description, *, optional_profile=False):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("log", type=Path)
    if optional_profile:
        parser.add_argument("--require-profile", action="store_true",
                            help="require the candidate profiling counters")
    args = vars(parser.parse_args())
    try:
        data = args.pop("log").read_bytes()
        report = check(data.decode(), **args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(log_sha256=hashlib.sha256(data).hexdigest(), **report), indent=2))
