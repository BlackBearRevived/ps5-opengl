#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

import csv
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
EXPORT = TOOLS / "export-cts-official-run.py"
VERIFY = TOOLS / "verify-cts-official-run.py"


def log(cases):
    lines = []
    for name, (status, why) in cases.items():
        lines += [f"#beginTestCaseResult {name}",
                  f'<TestCaseResult><Result StatusCode="{status}">{why}</Result></TestCaseResult>',
                  "#endTestCaseResult"]
    return "\n".join(lines) + "\n"


class OfficialRunTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.run = root / "run"
        self.mustpass = root / "dist"
        self.evidence = root / "2026-01-01-gl46-conformance"
        (self.run / "plan").mkdir(parents=True)
        self.mustpass.mkdir()
        (root / "eboot.bin").write_bytes(b"test binary")
        self.eboot = root / "eboot.bin"
        (self.mustpass / "a.txt").write_text("KHR-GL46.a.one\nKHR-GL46.sparse_buffer_tests.x\n")
        (self.mustpass / "b.txt").write_text("KHR-GL46.b.one\n")
        (self.mustpass / "c.txt").write_text("KHR-NoContext.c.one\nKHR-NoContext.c.two\n")
        (self.run / "plan" / "cts-run-summary.xml").write_text(
            '<?xml version="1.0"?><Summary Type="gl46" Conformant="False">'
            '<TestRun FileName="config-a.qpa" CmdLine="--deqp-caselist-file=a.txt --deqp-surface-width=64"/>'
            '<TestRun FileName="config-b.qpa" CmdLine="--deqp-caselist-file=b.txt"/>'
            '<TestRun FileName="config-c.qpa" CmdLine="--deqp-caselist-file=c.txt"/></Summary>')
        self.write("config-a.qpa", {
            "KHR-GL46.a.one": ("Fail", "first attempt"),
            "KHR-GL46.sparse_buffer_tests.x": ("NotSupported", "GL_ARB_sparse_buffer is not supported")})
        # A resumed part supersedes the earlier result of the same case.
        self.write("config-a.qpa.resume", {"KHR-GL46.a.one": ("Pass", "Pass")})
        self.write("config-b.qpa", {"KHR-GL46.b.one": ("CompatibilityWarning", "legal")})
        # The runner skips a case that insists on a window surface.
        self.write("config-c.qpa", {
            "KHR-NoContext.c.one": ("NotSupported", "Test not supported in non-windowed context"),
            "KHR-NoContext.c.two": ("Pass", "Pass")})
        for name in ("config-a.qpa.resume.status", "config-b.qpa.status", "config-c.qpa.status"):
            (self.run / name).write_text("done\n")
        # The supplementary run of that session with an offscreen surface as the window.
        self.window = root / "window"
        (self.window / "plan").mkdir(parents=True)
        (self.window / "plan" / "cts-run-summary.xml").write_text(
            (self.run / "plan" / "cts-run-summary.xml").read_text())
        self.write_window({"KHR-NoContext.c.one": ("Pass", "Pass"), "KHR-NoContext.c.two": ("Pass", "Pass")})
        (self.window / "config-c.qpa.status").write_text("done\n")

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, name, cases):
        (self.run / name).write_text(log(cases))

    def write_window(self, cases):
        (self.window / "config-c.qpa").write_text(log(cases))

    def export(self, window=False):
        return subprocess.run(
            [sys.executable, str(EXPORT), str(self.run), str(self.evidence), "--mustpass",
             str(self.mustpass), "--commit", "0123abc", "--eboot", str(self.eboot),
             "--cts", "opengl-cts-test", "--date", "2026-01-01"] +
            (["--window-run", str(self.window)] if window else []), capture_output=True, text=True)

    def verify(self):
        return subprocess.run([sys.executable, str(VERIFY), str(self.evidence)],
                              capture_output=True, text=True)

    def reseal(self, name):
        sums = self.evidence / "SHA256SUMS"
        old = sums.read_text().splitlines()
        digest = hashlib.sha256((self.evidence / name).read_bytes()).hexdigest()
        sums.write_text("\n".join(f"{digest}  {name}" if line.endswith(f"  {name}")
                                  else line for line in old) + "\n")

    def test_release_requires_continuous_complete_status(self):
        import cts_evidence
        name = "config-a.qpa"
        status = self.run / (name + ".status")
        counts = {"Pass": 1, "CompatibilityWarning": 2, "QualityWarning": 1,
                  "NotSupported": 1, "Waiver": 1}
        text = ("complete=1 executed=6 passed=1 failed=0 not_supported=1 "
                "warnings=3 waived=1 device_lost=0 seconds=0.7")
        status.write_text(text + "\n")
        self.assertEqual(cts_evidence.read_status(self.run, name, counts, {name}), text)
        with self.assertRaisesRegex(ValueError, "continuous"):
            cts_evidence.read_status(self.run, name, counts, {name, name + ".resume"})
        for value in ("complete=1", "executed=6", "warnings=3", "device_lost=0", "seconds=0.7"):
            with self.subTest(field=value):
                status.write_text(text.replace(value, value.split("=")[0] + "=9"))
                with self.assertRaisesRegex(ValueError, "status"):
                    cts_evidence.read_status(self.run, name, counts, {name})

    def test_resealed_release_case_substitution(self):
        # The replacement is a unique Pass. All counts and checksums still agree.
        import shutil
        archive = TOOLS.parent / "validation/2026-10-01-gl46-conformance"
        shutil.copytree(archive, self.evidence)
        path = self.evidence / "cases.csv.gz"
        with gzip.open(path, "rt") as stream:
            header, first = next(stream), next(stream)
            remaining = stream.read()
        session, _, status = first.split(",")
        self.assertEqual(status.strip(), "Pass")
        with gzip.open(path, "wt") as stream:
            stream.write(header + f"{session},KHR-GL46.substitute,{status}" + remaining)
        self.reseal(path.name)
        self.assertIn("must-pass inventory mismatch", self.verify().stderr)

    def test_supplementary_crash_and_corrupt_rows(self):
        self.assertEqual(self.export(window=True).returncode, 0)
        cases = self.evidence / "window-surface-cases.csv"
        cases.write_text(cases.read_text().replace(",Pass", ",Pass,extra"))
        self.reseal(cases.name)
        self.assertIn("bad supplementary row", self.verify().stderr)
        (self.window / "crashes.txt").write_text("unexpected termination")
        self.assertIn("recorded crashes", self.export(window=True).stderr)

    def test_reviewable_reasons_and_reclassification(self):
        self.write("config-b.qpa", {"KHR-GL46.b.one": (
            "CompatibilityWarning", " first  &amp; second  /home/private/test 192.0.2.1 ")})
        self.assertEqual(self.export().returncode, 0)
        path = self.evidence / "cases.csv.gz"
        with gzip.open(path, "rt") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[0]["configuration"], "surface-width=64")
        self.assertEqual(rows[1]["rule_id"], "ns-0")
        self.assertEqual(rows[2]["reason"], "first & second <path> <address>")
        self.assertEqual(self.verify().returncode, 0)
        for column, value in (("rule_id", "ns-1"), ("configuration", "default"),
                              ("reason", ""), ("case", "KHX.a")):
            with self.subTest(column=column):
                altered = [dict(row) for row in rows]
                altered[1][column] = value
                with gzip.open(path, "wt") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(altered)
                self.reseal(path.name)
                self.assertNotEqual(self.verify().returncode, 0)

    def test_duplicate_result_and_session_are_rejected(self):
        path = self.run / "config-b.qpa"
        initial = path.read_text()
        path.write_text(initial + initial)
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate result", result.stderr)
        path.write_text(initial)
        plan = self.run / "plan" / "cts-run-summary.xml"
        plan.write_text(plan.read_text().replace("config-a.qpa", "config-b.qpa"))
        self.assertNotEqual(self.export().returncode, 0)

    def test_refuses_unpinned_and_false_release(self):
        self.assertEqual(self.export().returncode, 0)
        result = subprocess.run([sys.executable, str(VERIFY), str(self.evidence), "--require-release"],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        path = self.evidence / "run.json"
        data = json.loads(path.read_text())
        data.update(cts_release="opengl-cts-4.6.8.1",
                    cts_revision="067e8832315e79817ede1c4863804e440f5d1c80")
        path.write_text(json.dumps(data))
        self.reseal(path.name)
        self.assertIn("inventory mismatch", self.verify().stderr)

    def test_wrong_warning_or_waiver_summary(self):
        self.assertEqual(self.export().returncode, 0)
        xml = self.evidence / "cts-run-summary.xml"
        original = xml.read_text()
        for field in ("Warnings", "Waived", "DeviceLost"):
            with self.subTest(field=field):
                xml.write_text(original.replace(f'{field}="0"', f'{field}="1"', 1))
                self.reseal(xml.name)
                self.assertNotEqual(self.verify().returncode, 0)

    def test_configuration_probe_is_separate_from_mustpass(self):
        self.write("configs.qpa", {"CTS-Configs.es2": ("Pass", "Pass"),
                                   "CTS-Configs.gl46": ("Pass", "Pass")})
        (self.run / "configs.qpa.status").write_text(
            "complete=1 executed=2 passed=2 failed=0 not_supported=0 "
            "warnings=0 waived=0 device_lost=0 seconds=0.1\n")
        result = self.export(window=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.evidence / "notsupported.json").read_text())
        self.assertEqual(set(report["sessions"]), {"config-a", "config-b", "config-c"})
        self.assertEqual(json.loads((self.evidence / "run.json").read_text())["totals"]["cases"], 5)
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_invalid_configuration_probe(self):
        status = self.run / "configs.qpa.status"
        good = ("complete=1 executed=1 passed=1 failed=0 not_supported=0 "
                "warnings=0 waived=0 device_lost=0 seconds=0.1\n")
        for name, code, outcome in (
                ("CTS-Configs.gl46", "Fail", good),
                ("KHR-GL46.b.one", "Pass", good),
                ("CTS-Configs.gl46", "Pass", good.replace("device_lost=0", "device_lost=1")),
                ("CTS-Configs.gl46", "Pass", good.replace("passed=1", "passed=2")),
                ("CTS-Configs.gl46", "Pass", None)):
            with self.subTest(name=name, code=code, outcome=outcome):
                self.write("configs.qpa", {name: (code, code)})
                if outcome is None:
                    status.unlink(missing_ok=True)
                else:
                    status.write_text(outcome)
                self.assertNotEqual(self.export().returncode, 0)

    def test_report_reconstruction(self):
        self.assertEqual(self.export().returncode, 0)
        path = self.evidence / "notsupported.json"
        data = json.loads(path.read_text())
        data["rules"]["0"]["class"] = "surface-type"
        path.write_text(json.dumps(data))
        self.reseal(path.name)
        self.assertNotEqual(self.verify().returncode, 0)

    def test_exact_diff_including_waivers(self):
        self.assertEqual(self.export().returncode, 0)
        previous = self.evidence
        self.evidence = previous.parent / "new"
        self.write("config-b.qpa", {"KHR-GL46.b.one": ("Waiver", "example waiver")})
        self.assertEqual(self.export().returncode, 0)
        diff = previous.parent / "diff.json"
        result = subprocess.run([sys.executable, str(VERIFY), str(self.evidence),
                                 "--baseline", str(previous), "--diff", str(diff)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(diff.read_text())
        self.assertFalse(data["missing"] or data["added"])
        self.assertEqual(data["changed"], [dict(session="config-b.qpa", case="KHR-GL46.b.one",
                                                before="CompatibilityWarning", after="Waiver")])
        self.assertEqual(data["warnings"], data["changed"])
        self.assertEqual(data["waivers"], data["changed"])

    def test_export_and_verify(self):
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("5 results in 3 sessions, 2 Pass, 2 justified NotSupported, 1 warnings", result.stdout)
        readme = (self.evidence / "README.md").read_text()
        self.assertIn("**5 results in 3 sessions with 2 Pass, 2 NotSupported, 1 warnings, 0 waivers, 0 failures.**", readme)
        self.assertNotIn("window", readme)
        # A changed result no longer matches the checksums.
        with gzip.open(self.evidence / "cases.csv.gz", "wt") as stream:
            stream.write("session,case,status\nconfig-a.qpa,KHR-GL46.a.one,Pass\n")
        self.assertNotEqual(self.verify().returncode, 0)

    def test_window_run(self):
        result = self.export(window=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("window run 2 Pass", result.stdout)
        readme = (self.evidence / "README.md").read_text()
        self.assertIn("The 1 surface-type results", readme)
        self.assertIn("all 2 cases of those sessions pass", readme)
        # The window results are part of the checked evidence.
        cases = self.evidence / "window-surface-cases.csv"
        cases.write_text(cases.read_text().replace("KHR-NoContext.c.one", "KHR-NoContext.c.other"))
        self.assertNotEqual(self.verify().returncode, 0)

    def test_window_run_must_pass_and_cover(self):
        self.write_window({"KHR-NoContext.c.one": ("Fail", "Fail"), "KHR-NoContext.c.two": ("Pass", "Pass")})
        result = self.export(window=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("KHR-NoContext.c.one is Fail", result.stderr)
        self.write_window({"KHR-NoContext.c.two": ("Pass", "Pass")})
        result = self.export(window=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("surface-type cases were not run", result.stderr)

    def test_refuses_failures(self):
        self.write("config-a.qpa.resume", {"KHR-GL46.a.one": ("Fail", "still failing")})
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not accepted", result.stderr)

    def test_refuses_missing_and_unfinished(self):
        self.write("config-b.qpa", {})
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("without a result", result.stderr)
        self.write("config-b.qpa", {"KHR-GL46.b.one": ("Pass", "Pass")})
        (self.run / "config-b.qpa.status").unlink()
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not complete", result.stderr)

    def test_refuses_unjustified_notsupported(self):
        self.write("config-b.qpa", {"KHR-GL46.b.one": ("NotSupported", "something is missing")})
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not justified", result.stderr)


if __name__ == "__main__":
    unittest.main()
