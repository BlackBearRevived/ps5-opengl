# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay the retained PS5 measurements using the same native gate parsers."""
from datetime import datetime
import importlib
import json
from pathlib import Path
import re
import statistics
import unittest

import transfer_profile

root = Path(__file__).resolve().parents[1]
startup = importlib.import_module("check-startup")
indirect = importlib.import_module("check-indirect")
imgui = importlib.import_module("summarize-imgui-benchmark")
transfers = importlib.import_module("check-transfers")
showcase = importlib.import_module("check-showcase")
median = statistics.median


def load(archive):
    return json.loads((root / "validation" / ("2026-12-28-" + archive + ".json")).read_text())


def log(capture):
    return "\n".join(capture["observations"])


class HardwareComparisons(unittest.TestCase):
    def setUp(self):
        self.startup = load("startup")
        self.draw = load("workloads")

    def test_matched_builds(self):
        log_hashes = set()
        for group in (self.startup, self.draw):
            self.assertEqual(group["firmware"], "6.02")
            for key, run in group.items():
                if not isinstance(run, dict):
                    continue
                if "builds" in run:
                    a, b = (run["builds"][k] for k in ("control", "candidate"))
                    self.assertEqual(a["test_git_object"], b["test_git_object"])
                    for k in ("sdk_manifest_sha256", "eboot_sha256"):
                        self.assertNotEqual(a[k], b[k])
                    self.assertEqual(a["runtime_driver_sha256"] == b["runtime_driver_sha256"],
                                     key in ("offscreen", "completion"))
                    captures = run["captures"]
                    self.assertEqual([r["build"] for r in captures],
                                     ["control", "candidate", "candidate", "control"])
                    builds = [a, b]
                else:
                    builds, captures = [run["build"]], [run["capture"]]
                times = [datetime.fromisoformat(r["utc"].replace("Z", "+00:00")) for r in captures]
                self.assertEqual(sorted(set(times)), times)
                for r in captures:
                    digest = r["log_sha256"]
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")
                    if key == "mipmap" and r["build"] == "control":
                        continue
                    self.assertNotIn(digest, log_hashes)
                    log_hashes.add(digest)
                    self.assertNotRegex(log(r), r"/(data|mnt|home|sandbox)/|192\.168\.")
                for build in builds:
                    for name in ("source", "app_source", "tree", "test_git_object"):
                        self.assertRegex(build[name], r"^[0-9a-f]{40}$")
                    for name in ("eboot_sha256", "sdk_manifest_sha256", "runtime_driver_sha256",
                                 "shader_cache_header_sha256"):
                        self.assertRegex(build[name], r"^[0-9a-f]{64}$")

    def test_shared_transfer_captures(self):
        # The middle pair in A B C C B A is compared against the same B launches.
        first, second = self.draw["transfers"], self.draw["mipmap"]
        self.assertEqual(first["builds"]["candidate"], second["builds"]["control"])
        original = [dict(c, build="control") for c in first["captures"] if c["build"] == "candidate"]
        self.assertEqual(original, [c for c in second["captures"] if c["build"] == "control"])
        self.assertEqual(second["builds"]["candidate"], self.draw["depth"]["builds"]["control"])

    def test_first_completed_frame(self):
        for key, expected in (("compiler_cache", (30.304, 33.587, 30.769, 33.567)),
                              ("offscreen", (29.947, 33.651, 19.900, 16.663))):
            observed = []
            for build in ("control", "candidate"):
                records = []
                for capture in self.startup[key]["captures"]:
                    if capture["build"] != build:
                        continue
                    profiled = key != "compiler_cache" or build == "candidate"
                    records.extend(startup.check(log(capture), require_profile=profiled)["measurements"])
                    opens = 0 if key == "offscreen" and build == "candidate" else 6
                    self.assertEqual(capture["video_opens"], opens)
                    self.assertEqual(capture["video_closes"], opens)
                    self.assertEqual(len(capture["preparations"]), opens)
                for warm in (0, 1):
                    rows = records[warm::2]
                    self.assertEqual(len(rows), 6)
                    observed.append(round(median(r["first_ns"] for r in rows) / 1e6, 3))
                    if profiled:
                        for r in rows:
                            self.assertEqual(r["shader"]["hits"], 11 * warm)
                            self.assertEqual(r["shader"]["compute_hits"], warm)
                            self.assertEqual(r["shader"]["compilations"], 11 * (1 - warm))
                            self.assertEqual((r["linked"]["geometry_compiles"],
                                              r["linked"]["geometry_reuse"]), (1, 7))
                if key == "offscreen" and build == "candidate":
                    counters = [r["shader"] for r in records]
                    self.assertEqual([s["process_longest_ns"] for s in counters[5::6]],
                                     [740112, 738909])
                    for field, warm, value in (("compile_ns", 0, 4.354), ("store_ns", 0, 0.930),
                                               ("lookup_ns", 1, 0.509), ("compile_ns", 1, 0)):
                        self.assertEqual(round(median(s[field] for s in counters[warm::2]) / 1e6, 3),
                                         value)
            self.assertEqual(tuple(observed), expected)

    def test_slot_collisions(self):
        runs = self.startup
        a, b = runs["same_sdk_baseline"], runs["paired_slots"]
        self.assertEqual(a["build"]["sdk_manifest_sha256"], b["build"]["sdk_manifest_sha256"])
        for key, warm_hits in (("original_collisions", 9), ("same_sdk_baseline", 11), ("paired_slots", 11)):
            text = log(runs[key]["capture"])
            rows = startup.check(text, require_profile=True)["measurements"]
            self.assertEqual([r["shader"]["hits"] for r in rows[1::2]], [warm_hits] * 3)
            if key == "paired_slots":
                self.assertIn("[slot-probe] entries=11 slots=30 collisions=2", text)
                self.assertEqual([r["shader"]["second_hits"] for r in rows], [0, 0, 0, 2, 0, 2])
                self.assertTrue(all((r["files"], r["bytes"]) == (11, 42384) for r in rows))

    def test_indirect_and_completion(self):
        for group in ("indirect", "completion"):
            results = {}
            for build in ("control", "candidate"):
                rows, profiles = [], []
                for capture in self.draw[group]["captures"]:
                    if capture["build"] != build:
                        continue
                    text = log(capture)
                    part = indirect.check(text)
                    counters = indirect.profile(text, part)
                    self.assertEqual((counters["cpu"]["records"], counters["queue"]["submissions"],
                                      counters["queue"]["retired"]), (213164, 2918, 1826))
                    rows.extend(part)
                    profiles.append(counters)
                results[build] = rows, profiles

            def time_ms(name, n, stat):
                times = [r[stat + "_ns"] for r in results[name][0] if r["n"] == n]
                self.assertEqual(len(times), 8)
                return round(median(times) / 1e6, 3)

            before = results["control"][1]
            after = results["candidate"][1]
            if group == "indirect":
                self.assertEqual([p["descriptors"]["misses"] for p in before + after],
                                 [45800, 45800, 2984, 3176])
                self.assertEqual([time_ms(b, 1024, "p50") for b in results], [13.942, 12.591])
                for counters in before + after:
                    cpu = counters["cpu"]
                    self.assertLess((cpu["map_cycles"] + cpu["decode_cycles"]) / cpu["total_cycles"], 0.014)
            else:
                for profiles, expected in ((before, (67, 67)), (after, (68, 0))):
                    totals = tuple(sum(p["pauses"][key] for p in profiles)
                                   for key in ("past_spin", "full_sleeps"))
                    self.assertEqual(totals, expected)
                self.assertEqual([time_ms(b, 2, "p99") for b in results], [1.372, 0.522])
                self.assertEqual([round(p["queue"]["wait_ns"] / 1e6, 3) for p in before + after],
                                 [58.902, 57.522, 42.179, 38.891])

    def test_transfer_costs(self):
        for key, case, expected in (
                ("transfers", "rgba8", (1.7664, 0.3616)),
                ("transfers", "inset", (1.7040, 0.3605)),
                ("mipmap", "mipmap", (0.5108, 0.3605)),
                ("depth", "depth", (1.5421, 0.4495))):
            times = {"control": [], "candidate": []}
            for capture in self.draw[key]["captures"]:
                data = transfers.check(log(capture))
                values = {r["case"]: r["p50_ns"] for r in data["measurements"]}
                times[capture["build"]].append(values[case])
                self.assertEqual(data["paths"]["mip-small"]["calls"], 245)
                self.assertEqual(data["paths"]["mip-gpu"]["calls"], 70)
            self.assertEqual(tuple(round(median(row) / 1e6, 4) for row in times.values()), expected)
        expanded = self.draw["levels"]
        self.assertEqual(expanded["build"]["sdk_manifest_sha256"],
                         self.draw["mipmap"]["builds"]["candidate"]["sdk_manifest_sha256"])
        self.assertNotEqual(expanded["build"]["test_git_object"],
                            self.draw["mipmap"]["builds"]["candidate"]["test_git_object"])
        paths = transfers.check(log(expanded["capture"]))["paths"]
        self.assertEqual(paths["texture-sync"]["calls"], 1019)

    def test_imgui_pacing(self):
        render_p50, render_p99 = [], []
        for capture in self.draw["imgui"]["captures"]:
            info = imgui.summarize(log(capture), case=1, aggregate=True)
            self.assertFalse(info["display_fps_measured"])
            self.assertEqual(info["mode"], "PS5")
            self.assertEqual(info["descriptors"], {"hits": 16470, "misses": 9, "retained": 9})
            self.assertEqual([info["queue"][k] for k in ("submissions", "retired")], [1831, 1831])
            row, = info["cases"]
            self.assertEqual((row["width"], row["height"], row["target_fps"]), (1920, 1080, 60))
            self.assertEqual((row["frames"], row["driver_draws"], row["warmup_frames"]), (1800, 5400, 30))
            self.assertEqual((row["render_misses"], row["frame_misses"]), (0, 0))
            self.assertTrue(row["target_met"])
            self.assertAlmostEqual(row["achieved_fps"], 60, places=3)
            render_p50.append(round(row["render_p50_ms"], 4))
            render_p99.append(round(row["render_p99_ms"], 4))
        self.assertEqual(render_p50, [0.1908, 0.1895, 0.1890, 0.1906])
        self.assertEqual(render_p99, [0.3425, 0.2824, 0.2798, 0.2928])

    def test_showcase(self):
        reports = [showcase.check(log(capture)) for capture in self.draw["showcase"]["captures"]]
        stats = []
        for run in reports:
            self.assertEqual(run["snapshot"], dict(instances="9160915d", particles="f423d8c9",
                                                   opaque="631eb0ea"))
            self.assertEqual(run["reference"], dict(gems=2729, cubes=890, different=65291,
                                                    rgb=[13099891, 13447373, 15235398], rgba="61b1d855"))
            frames = run["frames"]
            queue = run["profile"]["queue"]
            self.assertEqual((queue["retired"], queue["entries"], queue["submissions"]),
                             (frames * 4, frames * 18, frames * 16))
            self.assertEqual(run["profile"]["descriptors"]["misses"], 23)
            cpu = run["cpu"]
            self.assertLess((cpu["map_cycles"] + cpu["decode_cycles"]) / cpu["total_cycles"], 0.01)
            self.assertEqual(run["pacing"]["over_1_5"], 0)
            stats.append(round(run["pacing"]["p99_ns"] / 1e6, 3))
        self.assertEqual(stats, [17.234, 17.232, 17.264, 17.333])

    def test_single_pixel(self):
        timings = []
        for capture in self.draw["texel"]["captures"]:
            text = log(capture)
            report = transfer_profile.check(text)
            self.assertEqual((report["presents"], report["snapshots"]), (601, 2))
            control = capture["build"] == "control"
            order = ["read-color", "texture-sync"]
            self.assertEqual(report["by_cpu_ns"], order if control else order[::-1])
            self.assertEqual(report["cpu_flushes"], {
                "calls": 3118, "bytes": 6787975324 if control else 5785852,
            })
            self.assertEqual(text.count("[ps5-gallium] shared-render-pool bytes=335544320 "), 1)
            color = report["paths"]["read-color"]
            self.assertEqual((color["calls"], color["bytes"]), (24, 96))
            sync = report["paths"]["texture-sync"]
            self.assertEqual((sync["calls"], sync["retired_batches"]), (49, 10))
            self.assertEqual((color["peak_frame_calls"], color["peak_frame_bytes"]), (20, 80))
            for row in ("render buffer PASS", "sharing PASS", "offscreen PASS", "timers PASS",
                        "arrays stride=32 PASS", "indexed stride=32 PASS", "swaps PASS interval0=600 interval1=1",
                        "deferred context deletion PASS", "cleanup=1 result=PASS"):
                self.assertEqual(text.count("[ps5-gl-regression] " + row), 1)
            self.assertIn("close=00000000 frames=601", text)
            timings.append(color["ns"])
        self.assertEqual(timings, [114260420, 36325, 34242, 114276862])

    def test_imgui_grids(self):
        # p50/p95/p99 render time, p99 frame interval in ms, render and
        # frame misses, then descriptor misses and retired batches.
        expected = {
            256: [
                [5.1854, 5.5129, 6.4255, 16.6782, 0, 0, 17247, 3662],
                [5.208, 5.5281, 6.4632, 16.756, 0, 0, 17247, 3662],
                [5.2311, 5.5328, 6.4873, 16.6765, 0, 0, 17247, 3662],
                [5.1713, 5.4779, 5.7852, 16.6937, 0, 0, 17247, 3662],
            ],
            512: [
                [11.4014, 12.0254, 12.4041, 16.7278, 0, 0, 1406976, 5493],
                [10.2414, 10.7591, 11.2537, 16.6762, 0, 0, 46296, 5493],
                [10.1776, 10.7202, 11.2389, 16.6779, 0, 0, 45864, 5493],
                [11.404, 11.9852, 12.1438, 16.722, 0, 0, 1406976, 5493],
            ],
        }
        for key, meters in (("grid", 256), ("dense", 512)):
            results = []
            waits = []
            for capture in self.draw[key]["captures"]:
                info = imgui.summarize(log(capture), case=1, aggregate=True, grid=meters)
                self.assertEqual(info["mode"], "PS5")
                self.assertFalse(info["display_fps_measured"])
                self.assertEqual(info["workload"], "imgui-grid-completed" if meters == 256 else
                                 "imgui-grid-512-completed")
                row, = info["cases"]
                self.assertEqual((row["width"], row["height"], row["target_fps"]), (1920, 1080, 60))
                self.assertEqual((row["frames"], row["warmup_frames"]), (1800, 30))
                self.assertTrue(row["target_met"])
                self.assertAlmostEqual(row["achieved_fps"], 60.0, places=2)
                self.assertEqual(row["driver_draws"], (meters + 3) * row["frames"])
                self.assertEqual(row["frame_budget_tolerance_ms"], 0.25)
                queue = info["queue"]
                self.assertEqual(queue["entries"], 1831 * (meters + 3))
                self.assertEqual(queue["submissions"], 9155 if meters == 256 else 16479)
                waits.append((queue["blocking"], queue["wait_ns"]))
                counters = info["descriptors"]
                self.assertEqual(counters["hits"] + counters["misses"], queue["entries"] * 3)
                results.append([round(row[k], 4) for k in
                                ("render_p50_ms", "render_p95_ms", "render_p99_ms", "frame_p99_ms")]
                               + [row["render_misses"], row["frame_misses"],
                                  counters["misses"], queue["retired"]])
            self.assertEqual(results, expected[meters])
            if meters == 512:
                self.assertEqual(waits, [
                    (3556, 70081850), (3641, 84628376),
                    (3643, 94586077), (3479, 31868792),
                ])
