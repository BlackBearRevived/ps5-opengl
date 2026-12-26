# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

check = importlib.import_module("check-window-stability").check
PREFIX = "[ps5-stability] "


def receipt(seconds=0, hfr=False):
    lines = [f"{PREFIX}begin seconds={seconds} cache_dir=0"]

    def sample(phase, number):
        active = phase not in ("start", "closed")
        count = int(active)
        size = 30000 * count
        fences = 0 if phase == "start" else len(lines)
        label = f"phase={phase} sample={number}"
        lines.extend([
            f"[ps5-opengl-heap] {label} state=2 live_bytes=12000 blocks=10 failures=0 ambiguous_zero_reallocs=0",
            f"[ps5-opengl-gpu-memory] {label} direct_bytes={size} mapped_bytes={size} "
            f"allocations={count} mappings={count} invalid=0 failures=0",
            f"{PREFIX}{label} created={fences} freed={fences}",
        ])

    sample("start", 0)
    modes = [("1920x1080", 120)] if seconds else [
        (size, rate) for size in ("1920x1080", "2560x1440", "3840x2160") for rate in (60, 120)]
    for i, (mode, rate) in enumerate(modes):
        lines.append(f"{PREFIX}open index={i} mode={mode} requested={rate}")
        hz = rate if hfr else 60
        guarded = i and hfr and modes[i-1][1] == 120
        if guarded:
            lines.append("[ps5-output-reopen] settle_ms=5000 result=00000000")
        start = 5012345 if guarded else 12345
        lines.append(f"{PREFIX}ready index={i} actual={mode} hz={hz} first_us={start}")
        for interval in ([0] if seconds else [0, 1]):
            n = i*2 + interval
            sample("warm", n)
            for minute in range(1, seconds//60 + 1):
                sample("soak", minute)
                lines.append(f"{PREFIX}minute={minute} frames={minute*3600} wall_us={minute*60000000}")
            sample("end", n)
            duration = seconds*1000000 or 1500000
            lines.append(f"{PREFIX}index={i} mode={mode} requested={rate} hz={hz} interval={interval} "
                         f"frames={seconds*60 or 90} timed_us={duration} wall_us={duration} "
                         "p50_us=16600 p95_us=16700 p99_us=17500 max_us=17700 late=0")
        sample("closed", i)
        lines.append(f"{PREFIX}close index={i} ok=1")
    lines.extend([PREFIX + "result=PASS", "[ps5-opengl-native] gate completed status=0"])
    return "\n".join(lines)


class WindowReceiptTest(unittest.TestCase):
    def test_matrix_with_fallback(self):
        result = check(receipt())
        self.assertEqual(len(result["intervals"]), 12)
        self.assertEqual(result["intervals"][-1]["hz"], 60)

    def test_guarded_reopen(self):
        trace = receipt(hfr=True)
        self.assertEqual(check(trace)["guarded_reopens"], [2, 4])
        for old, new in (("result=00000000", "result=00000001"),
                         ("first_us=5012345", "first_us=12345"),
                         ("[ps5-output-reopen]", "[missing]")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                check(trace.replace(old, new, 1))

    def test_timed(self):
        self.assertEqual(check(receipt(7200), 7200)["intervals"][0]["fps"], 60)
        with self.assertRaises(ValueError):
            check(receipt(120), 7200)

    def test_allocation_stability(self):
        for phase, field, updated in (
                ("end", "blocks=10", "blocks=11"), ("soak", "live_bytes=12000", "live_bytes=12001"),
                ("closed", "allocations=0", "allocations=1"),
                ("soak", "mapped_bytes=30000", "mapped_bytes=60000"),
                ("end", "direct_bytes=30000", "direct_bytes=40000")):
            lines = [line.replace(field, updated) if f"phase={phase} " in line else line
                     for line in receipt(120).splitlines()]
            with self.subTest(field=field), self.assertRaises(ValueError):
                check("\n".join(lines), 120)
        with self.assertRaises(ValueError):
            check(receipt().replace("closed sample=5 state=2 live_bytes=12000",
                                    "closed sample=5 state=2 live_bytes=12500"))

    def test_faults(self):
        for old, new in (("freed=0", "freed=1"), ("failures=0", "failures=1"),
                         ("invalid=0", "invalid=1"), ("hz=60", "hz=120"),
                         ("interval=0", "interval=1"), ("sample=0", "sample=1"),
                         ("p99_us=17500", "p99_us=1"), ("ok=1", "ok=0"),
                         ("status=0", "status=1"), ("result=PASS", "result=FAIL")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                check(receipt().replace(old, new, 1))
        with self.assertRaises(ValueError):
            check(receipt() + "\n" + receipt())
        with self.assertRaises(ValueError):
            check(receipt(120).replace("minute=2", "minute=1"), 120)
