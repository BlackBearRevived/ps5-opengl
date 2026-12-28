# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

report = importlib.import_module("check-indirect")


def example():
    lines = ["[ps5-indirect] begin"]
    for n, samples in ((2, 100), (64, 100), (1024, 8), (8192, 3)):
        for indexed in range(2):
            span = 32 * (n - 1) + 16 + 4 * indexed
            for gpu in range(2):
                lines.append(f"[ps5-indirect] n={n} indexed={indexed} gpu={gpu} span={span} "
                             f"samples={samples} producer_ns=1 submit_ns=2 finish_ns=3 "
                             "p50_ns=5 p95_ns=7 p99_ns=8 max_ns=8")
    lines.extend(["[ps5-indirect] result=PASS",
                  "[ps5-batch-summary] config gpu-present=1 multidraw=1 deferred=1 eligible=160076 "
                  "reject-input=0 reject-shader=0 reject-query=0 reject-framebuffer=0 reject-depth=0 "
                  "reject-vertex=0 reject-texture=0 profile=1",
                  "[ps5-opengl-native] gate completed status=0"])
    return "\n".join(lines)


class IndirectReportTest(unittest.TestCase):
    def test_complete(self):
        rows = report.check(example())
        self.assertEqual(len(rows), 16)
        self.assertEqual(rows[3]["span"], 52)
        self.assertEqual(rows[15]["span"], 262132)

    def test_missing_or_invalid(self):
        for old, new in (("span=52", "span=64"), ("samples=8", "samples=100"),
                         ("gpu=1", "gpu=0"), ("submit_ns=2", "submit_ns=-2"),
                         ("[ps5-batch-summary]", "[other]"), ("profile=1", "profile=0"),
                         ("eligible=160076", "eligible=160075"), ("reject-input=0", "reject-input=1"),
                         ("p95_ns=7", "p95_ns=4"), ("status=0", "status=2"),
                         ("result=PASS", "result=FAIL"), ("n=64 ", "n=64 n=64 ")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                report.check(example().replace(old, new, 1))

    def test_hidden_error_and_duplicate_capture(self):
        for extra in ("[ps5-gallium] draw-rejected status=-2 mode=4",
                      "[ps5-gallium] draw dropped status=-1 mode=4", example()):
            with self.assertRaises(ValueError):
                report.check(extra + "\n" + example())

    def test_lifetime_counters(self):
        text = example() + (
            "\n[ps5-indirect-summary] calls=892 records=213164 maps=1768 map_cycles=1 "
            "decode_cycles=5 draw_cycles=90 total_cycles=96\n"
            "[ps5-queue-summary] batches=500 entries=160076 submissions=4200 retired=500 "
            "blocking=234 wait_ns=9102\n"
            "[ps5-descriptor-reuse] hits=93999 misses=1921 retained=768\n")
        rows = report.check(text)
        self.assertEqual(report.profile(text, rows)["queue"]["retired"], 500)
        pause = "[ps5-queue-pauses] past_spin=5 full_sleeps=2 peak_wait_ns=3301\n"
        detail = text.replace("wait_ns=9102", "wait_ns=9102000") + pause.replace("3301", "3301000")
        self.assertEqual(report.profile(detail, rows)["pauses"]["past_spin"], 5)
        for invalid in (detail + pause, detail.replace("past_spin=5", "past_spin=235"),
                        detail.replace("past_spin=5", "past_spin=0"),
                        detail.replace("3301000", "9102001"), detail.replace("3301000", "30")):
            with self.assertRaises(ValueError):
                report.profile(invalid, rows)
        for old, new in (("892", "891"), ("213164", "213165"), ("1768", "1784"),
                         ("total_cycles=96", "total_cycles=97"), ("wait_ns=9102", "wait_ns=-1"),
                         ("retired=500", "retired=499"), ("submissions=4200", "submissions=2"),
                         ("retained=768", "retained=769"), ("maps=1768", "maps=1768 maps=1")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                report.profile(text.replace(old, new, 1), rows)
        for broken in (example(), text + text):
            with self.assertRaises(ValueError):
                report.profile(broken, rows)
