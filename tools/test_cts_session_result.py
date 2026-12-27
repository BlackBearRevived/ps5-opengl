#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the actual CTS session loop and controller with no console traffic."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TestSessionResult(unittest.TestCase):
    def test_collects_after_failure_without_losing_the_error(self):
        source = (ROOT / "conformance/vk-gl-cts/external/openglcts/modules/ps5/glcPS5Main.cpp").read_text()
        check = source[source.index("bool sessionPassed("):source.index("// One session, as glcts")]
        start = source.index("    const int count = (int)sessions.size();")
        loop = source[start:source.index("  } catch", start)]
        code = r"""
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <vector>
namespace tcu {
struct TestRunStatus {
    bool isComplete = true;
    int numExecuted = 1, numPassed = 1, numFailed = 0, numDeviceLost = 0;
};
}
""" + check + r"""
struct Session { std::string fileName; std::vector<std::string> args; };
static Session nativeWindowSession(Session session) { return session; }
static bool fileExists(const std::string &) { return false; }
static std::string marker, state;
static void klog(const char *text) { marker = text; }
static int finish(const char *text, int result) { state = text; return result; }
static int failAt;
static tcu::TestRunStatus inject;
static std::vector<int> calls;
static tcu::TestRunStatus runSession(int, int, const std::string &, const Session &,
                                     int index, int, bool, bool, bool) {
    calls.push_back(index);
    return index == failAt ? inject : tcu::TestRunStatus{};
}
static int invoke(bool nativeWindow, int bad, tcu::TestRunStatus value) {
    failAt = bad;
    inject = value;
    calls.clear();
    std::string dir;
    int archive = 0, *platform = &archive;
    std::vector<Session> sessions(11);
    struct {
        int first, last;
        bool logFlush = false, shaderSources = false, logImages = false, onlyCaseLists = false;
    } control{nativeWindow ? 3 : 1, nativeWindow ? 6 : 11};
""" + loop + r"""
}
int main() {
    // Replay a session 4 ResourceError between passing native groups.
    assert(invoke(true, 4, {false, 1, 0, 1, 0}) == 1);
    assert((calls == std::vector<int>{3, 4, 5, 6}));
    assert(state == "runner_failed" && marker == "[ps5-opengl-cts] sessions failed\n");
    assert(invoke(true, 4, {}) == 0);
    assert(state == "runner_finished" && marker == "[ps5-opengl-cts] sessions finished\n");
    assert(invoke(false, 0, {true, 1, 0, 1, 0}) == 1 && calls.size() == 12);
    assert(invoke(false, 8, {true, 0, 0, 0, 0}) == 1);
    assert(invoke(false, 8, {true, 1, 0, 0, 1}) == 1);
    assert(invoke(false, 8, {false, 1, 1, 0, 0}) == 1);
    // Optional cases can be unsupported in the primary run.
    assert(invoke(false, 8, {true, 2, 1, 0, 0}) == 0);
    assert(invoke(true, 4, {true, 2, 1, 0, 0}) == 1);
}
"""
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "sessions"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", str(exe)], input=code, text=True, check=True)
            subprocess.run([exe], check=True, stdout=subprocess.DEVNULL)

    def test_controller_preserves_evidence(self):
        source = (ROOT / "tools/cts-console-run.sh").read_text()
        launch = source[source.index("launch() {"):source.index("\ncase ")]
        # No external services. Use a fresh log per invocation, and wait for
        # the complete fixture before the controller reads its first line.
        script = r"""
set -uo pipefail
host=unused title=unused remote_root=unused hang_seconds=20
preflight() { echo checked >> checks; }
put_verified() { :; }
controller() { echo "$1" >> commands; }
fetch_run() { echo "$1" > fetched; }
nc() { cat fixture; }
sleep() { wait "$klog_pid" 2>/dev/null || true; }
kill() { :; }
""" + launch + '\nlaunch demo sessions 3 6 "$PWD"\n'
        old = "session 4/11 done executed=1 passed=0 failed=1 not_supported=0 warnings=0 complete=0 seconds=0"
        for lines, expected in [(["sessions failed"], "failed"),
                                ([old, "sessions finished"], "failed"),
                                (["runner fatal: missing plan"], "fatal"),
                                (["LaunchFlowError.unused"], "crashed"),
                                (["session 1/11 start first.qpa"], "hung"),
                                (["sessions finished"], "finished"),
                                (["official run finished"], "finished")]:
            with self.subTest(lines=lines), tempfile.TemporaryDirectory() as temp:
                work = Path(temp)
                (work / "fixture").write_text("".join(f"[ps5-opengl-cts] {row}\n" for row in lines))
                result = subprocess.run(["bash", "-c", script], cwd=temp, timeout=10, capture_output=True)
                self.assertEqual(result.returncode, int(expected in ("failed", "fatal")), result.stderr)
                self.assertEqual((work / "last-state.txt").read_text().split()[0], expected)
                self.assertEqual((work / "fetched").read_text(), "demo\n")
                commands = ["launch"] if expected == "crashed" else ["launch", "close"]
                self.assertEqual((work / "commands").read_text().splitlines(), commands)
                self.assertEqual((work / "checks").read_text(), "checked\nchecked\n")


if __name__ == "__main__":
    unittest.main()
