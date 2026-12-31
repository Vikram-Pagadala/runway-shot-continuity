import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from shot_continuity import InvalidPlan, validate

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "greenhouse.json"


def run_cli(path, *args):
    return subprocess.run([sys.executable, str(ROOT / "shot_continuity.py"), str(path), *args],
                          capture_output=True, text=True)


class CollectErrorsTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def diagnostics(self):
        with self.assertRaises(InvalidPlan) as caught:
            validate(self.plan, collect_errors=True)
        return str(caught.exception).splitlines()

    def test_independent_fields_and_exact_default_error(self):
        self.plan["title"] = ""
        self.plan["shots"][0].update(duration_ms=0, aspect="broken")
        self.plan["shots"][2]["description"] = ""
        self.assertEqual(self.diagnostics(), [
            "title: expected non-empty text",
            "shots[0].aspect: expected positive width:height, e.g. 16:9",
            "shots[0].duration_ms: expected integer >= 1",
            "shots[2].description: expected non-empty text",
        ])
        with self.assertRaisesRegex(InvalidPlan, "^title: expected non-empty text$"):
            validate(self.plan)

    def test_missing_fields_do_not_hide_other_errors_or_invent_cascades(self):
        del self.plan["scenes"][0]["id"]
        self.plan["scenes"][1]["name"] = ""
        del self.plan["shots"][0]["start_ms"]
        self.plan["shots"][0]["typo"] = 4
        self.plan["shots"][1]["end_frame"] = "not an id!"
        self.plan["shots"][2]["start_ms"] += 1
        errors = self.diagnostics()
        self.assertIn("scenes[0].id: missing field", errors)
        self.assertIn("scenes[1].name: expected non-empty text", errors)
        self.assertIn("shots[0].start_ms: missing field", errors)
        self.assertIn("shots[0].typo: unknown field", errors)
        self.assertIn("shots[1].end_frame: use letters, digits, underscores or hyphens", errors)
        self.assertIn("shots[2].start_ms: timeline gap; expected 10000 ms", errors)
        self.assertEqual(len(errors), 6)  # no invented unknown scene or gap at shot 1

    def test_non_objects_break_adjacency_without_restarting_the_timeline(self):
        self.plan["shots"][0] = None
        self.plan["shots"][1]["start_frame"] = "new"
        self.assertEqual(self.diagnostics(), ["shots[0]: expected object"])
        self.plan["shots"][2]["start_ms"] -= 1
        self.assertEqual(self.diagnostics()[-1], "shots[2].start_ms: timeline overlap; expected 10000 ms")

    def test_invalid_frame_does_not_generate_a_match_error(self):
        self.plan["shots"][0]["end_frame"] = ""
        self.plan["shots"][1]["id"] = "s01"
        self.assertEqual(self.diagnostics(), [
            "shots[0].end_frame: expected non-empty text",
            "shots[1].id: duplicate shot s01",
        ])

    def test_cli_exports_and_status_codes(self):
        for fmt in ("summary", "csv", "markdown"):
            plain = run_cli(FIXTURE, "--format", fmt)
            combined = run_cli(FIXTURE, "--collect-errors", "--format", fmt)
            self.assertEqual((combined.returncode, combined.stdout, combined.stderr), (0, plain.stdout, ""))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text('{"title":"","aspect":"none","scenes":[],"shots":[]}', encoding="utf-8")
            invalid = run_cli(path, "--collect-errors", "--format", "csv")
            self.assertEqual((invalid.returncode, invalid.stdout), (1, ""))
            self.assertEqual(len(invalid.stderr.splitlines()), 4)
            path.write_text("{", encoding="utf-8")
            malformed = run_cli(path, "--collect-errors")
            self.assertEqual((malformed.returncode, malformed.stdout), (1, ""))
            self.assertEqual(len(malformed.stderr.splitlines()), 1)
            self.assertEqual(run_cli(path, "--collect-errors", "--format", "mp4").returncode, 2)

    def test_collect_errors_with_unused_scene_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            self.plan["scenes"][0]["id"] = " greenhouse "
            self.plan["shots"][0]["scene"] = " greenhouse "
            self.plan["scenes"].append({"id": " unused ", "name": "Not filmed"})
            path.write_text(json.dumps(self.plan), encoding="utf-8")
            for fmt in ("summary", "csv", "markdown"):
                with self.subTest(valid=True, fmt=fmt):
                    baseline = run_cli(FIXTURE, "--format", fmt)
                    combined = run_cli(path, "--collect-errors", "--format", fmt)
                    self.assertEqual(combined.returncode, 0)
                    self.assertEqual(combined.stdout, baseline.stdout)
                    self.assertEqual(combined.stderr, "Warning: scenes never used by any shot: unused\n")

            self.plan["shots"][0]["duration_ms"] = 0
            self.plan["shots"][2]["description"] = ""
            path.write_text(json.dumps(self.plan), encoding="utf-8")
            for fmt in ("summary", "csv", "markdown"):
                with self.subTest(valid=False, fmt=fmt):
                    invalid = run_cli(path, "--collect-errors", "--format", fmt)
                    self.assertEqual((invalid.returncode, invalid.stdout), (1, ""))
                    self.assertEqual(invalid.stderr.splitlines(), [
                        "Invalid: shots[0].duration_ms: expected integer >= 1",
                        "shots[2].description: expected non-empty text",
                    ])
