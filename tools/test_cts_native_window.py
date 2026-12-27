#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the diagnostic session routing independently of the PS5 SDK."""
import importlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import cts_inventory

ROOT = Path(__file__).resolve().parents[1]


class NativeWindowTest(unittest.TestCase):
    def test_independent_result_checks(self):
        checker = importlib.import_module("check-cts-native-window")
        pin = json.loads(cts_inventory.INVENTORY.read_text())
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            inventory = run / "test-pin.json"
            (run / "plan").mkdir()
            plan, log = [], []
            for item in pin["sessions"]:
                plan.append('<TestRun FileName="{}" CmdLine="{}"/>'.format(
                    item["log"], item["command_line"]))
                i = item["index"]
                if not 3 <= i <= 6:
                    continue
                count = item["cases"]
                cases = [f"case.{i}.{j}" for j in range(count)]
                listing = run / item["command_line"].split()[0].split("=", 1)[1]
                listing.parent.mkdir(parents=True, exist_ok=True)
                listing.write_text("\n".join(cases) + "\n")
                item["cases_sha256"] = cts_inventory.digest(cases)
                qpa = run / ("native-" + item["log"])
                status = run / (qpa.name + ".status")
                status.write_text(f"complete=1 executed={count} passed={count} failed=0 "
                                  "not_supported=0 warnings=0 waived=0 device_lost=0 seconds=1.0\n")
                qpa.write_text('#sessionInfo commandLineParameters "--deqp-surface-type=window '
                               '--deqp-gl-config-id=1 --deqp-surface-width=1920 --deqp-surface-height=1080"\n'
                               + "".join(f"#beginTestCaseResult {name}\n"
                                         '<Result StatusCode="Pass">Pass</Result>\n'
                                         "#endTestCaseResult\n" for name in cases))
                log.append(checker.PREFIX + f"session={i}")
                window = checker.PREFIX + "window config=1 size=1920x1080 double=1 gl="
                if i == 4:
                    log += [window + "4.0 reused=0 reset=lose"]
                    log += [window + "4.0 reused=1 reset=lose"] * 4
                else:
                    log.append(window + "4.5 reused=0 reset=default")
            (run / "plan/cts-run-summary.xml").write_text("<Plan>" + "".join(plan) + "</Plan>")
            inventory.write_text(json.dumps(pin))
            stdout = run / "stdout.txt"
            stdout.write_text("\n".join(log))
            with mock.patch.object(cts_inventory, "INVENTORY", inventory):
                report = checker.check(run, run)
                self.assertEqual(sum(len(row["passed"]) for row in report["sessions"]), 22)
                for path, old, new in ((stdout, "double=1", "double=0"),
                                       (stdout, "session=4", "session=3"),
                                       (stdout, "4.0 reused=1", "4.0 reused=0"),
                                       (stdout, "4.0 reused=0", "4.5 reused=0"),
                                       (stdout, "4.0 reused=1", "4.0"),
                                       (stdout, "reused=1 reset=lose", "reused=1 reset=none"),
                                       (stdout, "reused=1 reset=lose", "reused=1 reset=default"),
                                       (qpa, "type=window", "type=pbuffer"),
                                       (qpa, "case.6.1", "case.6.0"),
                                       (qpa, 'StatusCode="Pass"', 'StatusCode="Fail"'),
                                       (status, "passed=8", "passed=7"),
                                       (listing, "case.6.1", "unknown")):
                    saved = path.read_text()
                    self.assertIn(old, saved)
                    path.write_text(saved.replace(old, new, 1))
                    with self.assertRaises(ValueError):
                        checker.check(run, run)
                    path.write_text(saved)
                (run / "official.qpa").touch()
                with self.assertRaises(ValueError):
                    checker.check(run, run)

    def test_shared_window_ownership(self):
        source = (ROOT / "conformance/vk-gl-cts/framework/platform/ps5/tcuPS5Platform.cpp").read_text()
        owner = source[source.index("class WindowSurface final"):source.index("class RenderContext :")]
        code = r"""
#include <cassert>
#include <memory>
#include <stdexcept>
using EGLConfig = int;
using EGLDisplay = int;
using EGLSurface = int;
constexpr int EGL_NO_SURFACE = 0;
namespace glu {
enum ResetNotificationStrategy {
    RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED,
    RESET_NOTIFICATION_STRATEGY_NO_RESET_NOTIFICATION,
    RESET_NOTIFICATION_STRATEGY_LOSE_CONTEXT_ON_RESET,
};
}
namespace tcu {
struct ResourceError : std::runtime_error { using std::runtime_error::runtime_error; };
struct NotSupportedError : std::runtime_error { using std::runtime_error::runtime_error; };
}
static int created, destroyed;
static bool deny;
int eglCreateWindowSurface(int d, int cfg, int window, const int *attrs) {
    assert(d == 1 && cfg == 2 && window == 0 && !attrs);
    if (deny) return EGL_NO_SURFACE;
    assert(created == destroyed);
    return ++created;
}
void eglDestroySurface(int d, int s) {
    assert(d == 1 && s == created && destroyed + 1 == created);
    ++destroyed;
}
""" + owner + r"""
int main() {
    using namespace glu;
    auto unspecified = RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED;
    for (auto parent : {unspecified, RESET_NOTIFICATION_STRATEGY_NO_RESET_NOTIFICATION,
                        RESET_NOTIFICATION_STRATEGY_LOSE_CONTEXT_ON_RESET}) {
        assert(resolveResetStrategy(unspecified, parent) == parent);
        for (auto request : {RESET_NOTIFICATION_STRATEGY_NO_RESET_NOTIFICATION,
                             RESET_NOTIFICATION_STRATEGY_LOSE_CONTEXT_ON_RESET})
            assert(resolveResetStrategy(request, parent) == request);
    }
    deny = true;
    try { WindowSurface::acquire(1, 2, nullptr); assert(false); }
    catch (const tcu::ResourceError &) {}
    deny = false;
    for (bool baseFirst : {true, false}) {
        auto base = WindowSurface::acquire(1, 2, nullptr);
        assert(base->handle() == created && destroyed == created - 1);
        for (int d : {1, 3}) {
            try { WindowSurface::acquire(d, d == 1 ? 4 : 2, base); assert(false); }
            catch (const tcu::NotSupportedError &) {}
        }
        std::shared_ptr<WindowSurface> peers[4];
        for (auto &peer : peers) {
            peer = WindowSurface::acquire(1, 2, base);
            assert(peer->handle() == base->handle());
        }
        assert(base.use_count() == 5);
        if (baseFirst) base.reset();
        for (auto &peer : peers) {
            assert(peer->handle() == created && created == destroyed + 1);
            peer.reset();
        }
        base.reset();
        assert(destroyed == created);
    }
    assert(created == 2 && destroyed == 2);
}
"""
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "window"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", str(exe)], input=code, text=True, check=True)
            subprocess.run([exe], check=True)

    def test_session_routing(self):
        source = (ROOT / "conformance/vk-gl-cts/external/openglcts/modules/ps5/glcPS5Main.cpp").read_text()
        helpers = source[source.index("struct Control {"):source.index("void klog(")]
        plan = json.loads(cts_inventory.INVENTORY.read_text())["sessions"]
        code = r"""
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
""" + helpers + r"""
template<typename F>
void rejected(F test) {
    try { test(); } catch (const std::runtime_error &) { return; }
    assert(false);
}

int main() {
    unsetenv("PS5_CTS_NATIVE_WINDOW");
    unsetenv("PS5_CTS_OFFSCREEN_WINDOW");
    Control c;
    assert(!nativeWindowRun(c));
    setenv("PS5_CTS_NATIVE_WINDOW", "1", 1);
    rejected([&]{ nativeWindowRun(c); });
    c.first = 3; c.last = 6;
    assert(nativeWindowRun(c));
    c.mode = "official";
    rejected([&]{ nativeWindowRun(c); });
    c.mode = "sessions";
    c.onlyCaseLists = true;
    rejected([&]{ nativeWindowRun(c); });
    c.onlyCaseLists = false;
    setenv("PS5_CTS_OFFSCREEN_WINDOW", "1", 1);
    rejected([&]{ nativeWindowRun(c); });
    unsetenv("PS5_CTS_NATIVE_WINDOW");
    assert(!nativeWindowRun(c));
    const char *rows[] = {
""" + ",\n".join(json.dumps(row["command_line"]) for row in plan) + r"""
    };
    int index = 0;
    for (auto row : rows) {
        Session session;
        session.fileName = "original.qpa";
        std::istringstream stream(row);
        std::string word;
        while (stream >> word) session.args.push_back(word);
        if (++index < 3 || index > 6) {
            rejected([&]{ nativeWindowSession(session); });
            continue;
        }
        const auto original = session.args;
        const auto native = nativeWindowSession(session);
        assert(session.args == original && session.fileName == "original.qpa");
        assert(native.fileName == "native-original.qpa" && native.args.size() == original.size());
        int changes = 0;
        for (size_t j = 0; j < original.size(); ++j) {
            auto expected = original[j];
            if (expected == "--deqp-surface-width=64") expected = "--deqp-surface-width=1920";
            if (expected == "--deqp-surface-height=64") expected = "--deqp-surface-height=1080";
            if (expected == "--deqp-surface-type=pbuffer") expected = "--deqp-surface-type=window";
            if (expected == "--deqp-gl-config-id=2") expected = "--deqp-gl-config-id=1";
            assert(expected == native.args[j]);
            changes += expected != original[j];
        }
        assert(changes == 4);
        session.args.push_back("--deqp-gl-config-id=1");
        rejected([&]{ nativeWindowSession(session); });
        session.args = native.args;
        rejected([&]{ nativeWindowSession(session); });
    }
}
"""
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "routing"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", str(exe)], input=code, text=True, check=True)
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
