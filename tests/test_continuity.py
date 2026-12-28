import copy
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from shot_continuity import InvalidPlan, validate, as_csv, as_markdown, unused_scene_ids

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "greenhouse.json"


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(FIXTURE.read_text())

    def check_failure(self, match, transform):
        transform(self.plan)
        with self.assertRaisesRegex(InvalidPlan, match):
            validate(self.plan)

    def test_valid_timeline_and_normalized_ratio(self):
        title, ratio, rows = validate(self.plan)
        self.assertEqual((title, ratio), ("Morning in the greenhouse", "16:9"))
        self.assertEqual([r["end_ms"] for r in rows], [5000, 10000, 15000])
        self.assertEqual(rows[1]["aspect"], "16:9")
        self.assertEqual(rows[1]["transition"], "match")

    def test_unused_scene_ids_are_reported_without_flagging_used_scenes(self):
        self.plan["scenes"].extend([
            {"id": "unused-a", "name": "Unused A"},
            {"id": "unused-b", "name": "Unused B"},
        ])
        _, _, rows = validate(self.plan)
        self.assertEqual(unused_scene_ids(self.plan, rows), ["unused-a", "unused-b"])

    def test_no_unused_scenes(self):
        _, _, rows = validate(self.plan)
        self.assertEqual(unused_scene_ids(self.plan, rows), [])

    def test_gap(self):
        self.check_failure("timeline gap", lambda p: p["shots"][1].update(start_ms=5001))

    def test_overlap(self):
        self.check_failure("timeline overlap", lambda p: p["shots"][1].update(start_ms=4999))

    def test_start_must_be_zero(self):
        self.check_failure("timeline gap", lambda p: p["shots"][0].update(start_ms=1))

    def test_positive_duration(self):
        for invalid in (0, True, 1.5, -1):
            with self.subTest(invalid=invalid):
                p = copy.deepcopy(self.plan)
                p["shots"][0]["duration_ms"] = invalid
                with self.assertRaisesRegex(InvalidPlan, "integer"):
                    validate(p)

    def test_scene_reference(self):
        self.check_failure("unknown scene", lambda p: p["shots"][0].update(scene="missing"))

    def test_duplicate_shot(self):
        self.check_failure("duplicate shot", lambda p: p["shots"][1].update(id="s01"))

    def test_duplicate_scene(self):
        self.check_failure("duplicate scene", lambda p: p["scenes"][1].update(id="greenhouse"))

    def test_ratio_mismatch(self):
        self.check_failure("aspect mismatch", lambda p: p["shots"][1].update(aspect="9:16"))

    def test_invalid_ratio(self):
        self.check_failure("expected positive", lambda p: p["shots"][1].update(aspect="0:16"))

    def test_mismatched_frame(self):
        self.check_failure("frame mismatch", lambda p: p["shots"][1].update(start_frame="other"))

    def test_match_across_scenes(self):
        self.check_failure("crosses scenes", lambda p: p["shots"][2].update(transition="match"))

    def test_first_match(self):
        self.check_failure("first shot", lambda p: p["shots"][0].update(transition="match"))

    def test_unknown_field(self):
        self.check_failure("unknown", lambda p: p["shots"][0].update(preset="not a setting"))

    def test_csv_formula_protection_and_quoting(self):
        self.plan["shots"][0]["description"] = '=SUM(1,2)'
        self.plan["shots"][1]["description"] = 'leaf, "green"'
        _, _, rows = validate(self.plan)
        decoded = list(csv.DictReader(io.StringIO(as_csv(rows))))
        self.assertEqual(decoded[0]["description"], "'=SUM(1,2)")
        self.assertEqual(decoded[1]["description"], 'leaf, "green"')
        self.assertEqual(decoded[2]["end_ms"], "15000")

    def test_markdown_escape(self):
        self.plan["shots"][0]["description"] = "A | B <b>"
        title, ratio, rows = validate(self.plan)
        rendered = as_markdown(title, ratio, rows)
        self.assertIn(r"A \| B \<b\>", rendered)

    def test_cli_summary_and_error_status(self):
        cmd = [sys.executable, str(ROOT / "shot_continuity.py"), str(FIXTURE)]
        run = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout), (0, "Valid: 3 shots, duration 15000 ms, aspect 16:9\n"))
        self.assertEqual(run.stderr, "")
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text('{"title":"a","title":"b"}')
            run = subprocess.run([*cmd[:-1], str(bad)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("duplicate JSON key", run.stderr)
            self.assertEqual(run.stdout, "")

    def test_unused_scene_warning_does_not_pollute_export_stdout(self):
        plan = copy.deepcopy(self.plan)
        plan["scenes"][0]["id"] = " greenhouse "
        plan["scenes"].extend([
            {"id": " unused-a ", "name": "Unused A"},
            {"id": "unused-b", "name": "Unused B"},
        ])
        _, _, rows = validate(plan)
        self.assertEqual(unused_scene_ids(plan, rows), ["unused-a", "unused-b"])

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "plan.json"
            path.write_text(json.dumps(plan))
            warning = "Warning: scenes never used by any shot: unused-a, unused-b\n"
            for output_format in ("summary", "csv", "markdown"):
                with self.subTest(output_format=output_format):
                    baseline = subprocess.run(
                        [sys.executable, str(ROOT / "shot_continuity.py"), str(FIXTURE),
                         "--format", output_format],
                        capture_output=True, text=True,
                    )
                    run = subprocess.run(
                        [sys.executable, str(ROOT / "shot_continuity.py"), str(path),
                         "--format", output_format],
                        capture_output=True, text=True,
                    )
                    self.assertEqual(run.returncode, 0)
                    self.assertEqual(run.stderr, warning)
                    self.assertEqual(run.stdout, baseline.stdout)

    def test_cli_csv(self):
        run = subprocess.run([sys.executable, str(ROOT / "shot_continuity.py"), str(FIXTURE),
                              "--format", "csv"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(run.stdout)))), 3)


if __name__ == "__main__":
    unittest.main()
