# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

check = importlib.import_module("check-startup").check


def example(profile):
    lines = []
    for i in range(6):
        pair, warm = divmod(i, 2)
        lines.append(f"[ps5-startup] pair={pair} warm={warm} setup_ns=10 link_ns=3 draw_ns=7 "
                     "first_ns=20 frames=32 steady_ns=150 peak_ns=7 files=3 bytes=600 pixels=3 words=12288")
        if profile:
            n, hits = 3 * (pair + 1), (i + 1) // 2
            lines.append(f"[ps5-shader-summary] scope=process hits={3*hits} compute_hits={hits} "
                         f"misses={n} bypass=0 read_bytes={hits*600} writes={n} written_bytes={n*200} "
                         f"compilations={n} failures=0 lookup_ns={i+1} compile_ns={n*4} longest_ns=4 store_ns={n}")
            lines.append("[ps5-linked-summary] scope=context geometry_reuse=7 geometry_compiles=2 "
                         "geometry_compile_ns=11 tessellation_reuse=0 tessellation_compiles=0 tessellation_compile_ns=0")
    return "\n".join(lines + ["[ps5-startup] result=PASS", "[ps5-opengl-native] gate completed status=0"])


class StartupCaptureTest(unittest.TestCase):
    def test_matched_controls(self):
        self.assertEqual(check(example(False))["medians"]["cold"]["first_ns"], 20)
        rows = check(example(True), True)["measurements"]
        self.assertEqual([r["shader"]["compute_hits"] for r in rows], [0, 1] * 3)
        self.assertEqual([r["shader"]["written_bytes"] for r in rows], [600, 0] * 3)
        self.assertEqual(rows[-1]["shader"]["process_longest_ns"], 4)
        self.assertEqual(rows[-1]["linked"]["geometry_reuse"], 7)

    def test_second_slot_accounting(self):
        logs = example(True).splitlines()
        profile = []
        for line in logs:
            if line.startswith("[ps5-shader-summary]"):
                i = sum(s.startswith("[ps5-shader-summary]") for s in profile)
                profile.append(f"[ps5-shader-slots] scope=process second_probes={i+1} second_hits={(i+1)//2}")
            profile.append(line)
        full = "\n".join(profile)
        rows = check(full, True)["measurements"]
        self.assertEqual([r["shader"]["second_probes"] for r in rows], [1] * 6)
        self.assertEqual([r["shader"]["second_hits"] for r in rows], [0, 1] * 3)
        for old, new in (("[ps5-shader-slots]", ""), ("second_probes=2", "second_probes=0"),
                         ("second_hits=2", "second_hits=0"), ("second_hits=0", "second_hits=1"),
                         ("second_probes=1", "second_probes=4")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check(full.replace(old, new, 1))

    def test_directory_capacity(self):
        for count in (1, 1024, 1025):
            text = example(False).replace("files=3 bytes=600", f"files={count} bytes={65536*count}")
            if count <= 1024:
                self.assertEqual(check(text)["measurements"][0]["files"], count)
            else:
                with self.assertRaises(ValueError):
                    check(text)

    def test_bad_capture(self):
        with self.assertRaises(ValueError):
            check(example(False), True)
        for a, b in (("scope=process", "scope=context"), ("pair=0", "pair=1"),
                     ("[ps5-linked-summary]", ""), ("compute_hits=1", "compute_hits=0"),
                     ("compilations=3", "compilations=4"), ("failures=0", "failures=1"),
                     ("words=12288", "words=4096"), ("pixels=3", "pixels=1"),
                     ("frames=32", "frames=5"), ("bytes=600", "bytes=602"),
                     ("first_ns=20", "first_ns=17"), ("peak_ns=7", "peak_ns=500"),
                     ("warm=0", "warm=0 warm=0"), ("status=0", "status=2"),
                     ("result=PASS", "result=FAIL"), ("lookup_ns=4", "lookup_ns=0")):
            with self.subTest(a=a), self.assertRaises(ValueError):
                check(example(True).replace(a, b, 1))
