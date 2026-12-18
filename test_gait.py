import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

import gait
import render
from sync import match_frames


class GaitTest(unittest.TestCase):
    def test_support_clearance_and_chain_length(self):
        for i in range(1000):
            t = i / 1000
            thigh, knee, shoe = map(math.radians, gait.state(t)["near"])
            x = -gait.LENGTH * (math.sin(thigh) + math.sin(thigh + knee))
            y = gait.pelvis(t) + gait.LENGTH * (
                math.cos(thigh) + math.cos(thigh + knee)
            )
            ax, ay, pitch = gait.ankle(t)
            self.assertAlmostEqual(x, ax)
            self.assertAlmostEqual(y, ay)
            theta = thigh + knee + shoe
            self.assertAlmostEqual(theta, math.radians(pitch))
            pivot = 9 if pitch >= 0 else -3.3
            sole_y = y + 3.4 * math.cos(theta) + pivot * math.sin(theta)
            if t <= gait.STANCE_END:
                self.assertAlmostEqual(sole_y, gait.FLOOR)
                world_x = (
                    x
                    + pivot * math.cos(theta)
                    - 3.4 * math.sin(theta)
                    + gait.STRIDE_TRAVEL * t
                )
                self.assertAlmostEqual(world_x, 22 + pivot)
            else:
                self.assertLess(sole_y, gait.FLOOR)

    def test_phase_landmarks(self):
        bend = lambda t: gait.state(t)["near"][1]
        self.assertLess(bend(0), 10)
        self.assertTrue(15 < bend(0.14) < 24)
        self.assertLess(bend(0.38), 10)
        peak = max(range(100), key=lambda i: bend(i / 100))
        self.assertTrue(70 <= peak <= 76)
        self.assertTrue(55 <= bend(peak / 100) <= 65)
        for i in range(100):
            t = i / 100
            for a, b in zip(gait.state(t)["near"], gait.state(t + 0.5)["far"]):
                self.assertAlmostEqual(a, b)
        self.assertEqual(gait.state(0)["near"], gait.state(1)["near"])

    def test_shipped_figures_and_timing(self):
        ns = "{http://www.w3.org/2000/svg}"
        with TemporaryDirectory() as tmp:
            for compact in (False, True):
                for animated in (False, True):
                    render.build(compact, animated, Path(tmp))
            for file in Path(tmp).glob("*.svg"):
                self.assertEqual(
                    file.read_bytes(), (render.FIG / file.name).read_bytes()
                )
                svg = ET.parse(file)
                animations = [
                    e
                    for e in svg.iter()
                    if e.tag in (ns + "animate", ns + "animateTransform")
                ]
                if "-still" in file.name:
                    self.assertFalse(animations)
                    continue
                self.assertTrue(
                    all(
                        e.get("dur") == f"{gait.DURATION}s"
                        and e.get("repeatCount") == "indefinite"
                        for e in animations
                    )
                )
                knee = svg.find(".//*[@id='near-knee']")[0]
                point = svg.find(".//*[@id='motion-point']")[0]
                angles = list(map(float, knee.get("values").split(";")))
                heights = list(map(float, point.get("values").split(";")))
                top, bottom = (136, 174) if "compact" in file.name else (167, 210)
                self.assertEqual(len(angles), len(heights))
                self.assertEqual(len(angles), len(render.PHASES))
                for t, deg, y in zip(render.PHASES, angles, heights):
                    self.assertAlmostEqual(deg, gait.state(t)["near"][1], delta=0.00051)
                    self.assertAlmostEqual(
                        y, bottom - deg / 90 * (bottom - top), delta=0.001
                    )
                for i in range(4):
                    sample = svg.find(f".//*[@id='frame-{i}']")[0]
                    self.assertEqual(sample.get("keyTimes"), "0;0.25;0.5;0.75;1")
                    self.assertEqual(
                        sample.get("values").split(";"),
                        [str(int(j == i)) for j in (0, 1, 2, 3, 0)],
                    )


class PairingTest(unittest.TestCase):
    def test_offsets_ties_missing_and_boundaries(self):
        self.assertEqual(
            list(match_frames([-5, 5, 16, 31, 60], [0, 10, 30], 5)),
            [(-5, 0), (5, 0), (16, None), (31, 2), (60, None)],
        )
        self.assertEqual(list(match_frames([0], [], 0)), [(0, None)])
        for times in ([1, 1], [2, 1]):
            with self.assertRaises(ValueError):
                list(match_frames([0], times, 0))
        with self.assertRaises(ValueError):
            list(match_frames([0], [0], -1))


class TimingCliTest(unittest.TestCase):
    def run_sync(self, *args):
        root = Path(__file__).resolve().parent
        return subprocess.run(
            [sys.executable, str(root / "sync.py"), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_synthetic_alignment_quickstart(self):
        result = self.run_sync(
            "align", "examples/camera.synthetic.csv", "examples/motion.synthetic.csv",
            "--tolerance-us", "5000",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "camera_us,motion_us,offset_us\n"
            "100,0,-100\n9900,10000,100\n15000,10000,-5000\n30000,,\n40200,40000,-200\n",
        )

    def test_check_reports_missing_frame_and_reused_sample(self):
        result = self.run_sync(
            "check", "examples/camera.synthetic.csv", "examples/motion.synthetic.csv",
            "--tolerance-us", "5000",
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout), {
            "tolerance_us": 5000, "matched_frames": 4, "unmatched_frames": 1,
            "first_unmatched_row": 4, "distinct_motion_samples": 3, "max_abs_offset_us": 5000,
        })

    def test_check_exact_matches_with_reordered_and_repeated_frames(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "camera.csv"
            path.write_text("camera_us\n20000\n0\n0\n", encoding="utf-8-sig")
            result = self.run_sync(
                "check", str(path), "examples/motion.synthetic.csv", "--tolerance-us", "0",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "tolerance_us": 0, "matched_frames": 3, "unmatched_frames": 0,
            "first_unmatched_row": None, "distinct_motion_samples": 2, "max_abs_offset_us": 0,
        })

    def test_check_missing_motion_and_empty_camera_are_distinct(self):
        with TemporaryDirectory() as tmp:
            camera = Path(tmp) / "camera.csv"
            motion = Path(tmp) / "motion.csv"
            motion.write_text("motion_us\n", encoding="utf-8")
            camera.write_text("camera_us\n12\n14\n", encoding="utf-8")
            args = ("check", str(camera), str(motion), "--tolerance-us", "100")
            result = self.run_sync(*args)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout), {
                "tolerance_us": 100, "matched_frames": 0, "unmatched_frames": 2,
                "first_unmatched_row": 1, "distinct_motion_samples": 0, "max_abs_offset_us": None,
            })
            for rows in ("camera_us\n", "camera_us\n12\ninvalid\n"):
                camera.write_text(rows, encoding="utf-8")
                result = self.run_sync(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_demo_without_arguments_preserves_output(self):
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "camera_us,motion_us,offset_us,knee_flexion_deg\n"
            "0,0,0,7.00\n250000,250000,0,20.89\n500000,500000,0,26.33\n750000,750000,0,60.76\n",
        )

    def test_invalid_motion_file_produces_no_partial_report(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "motion.csv"
            for csv_text, diagnostic in (
                ("motion_us\n0\n20\n10\n", "increase strictly"),
                ("motion_us\n0\n0\n", "increase strictly"),
                ("motion_us\n0\n0.5\n", "expected integer microseconds"),
                ("motion_us,seq\n0\n", "wrong number of fields"),
                ("time\n0\n", "expected one motion_us column"),
            ):
                with self.subTest(csv_text=csv_text):
                    path.write_text(csv_text, encoding="utf-8-sig")
                    result = self.run_sync(
                        "align", "examples/camera.synthetic.csv", str(path), "--tolerance-us", "5000",
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertIn(diagnostic, result.stderr)


if __name__ == "__main__":
    unittest.main()
