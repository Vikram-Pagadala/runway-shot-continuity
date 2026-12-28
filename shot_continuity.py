#!/usr/bin/env python3
"""Offline shot-list continuity validator and handoff exporter."""
import argparse
import csv
import io
import json
import math
import re
import sys
from pathlib import Path

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
RATIO = re.compile(r"([1-9][0-9]{0,5}):([1-9][0-9]{0,5})\Z")
SHOT_FIELDS = {
    "id", "scene", "start_ms", "duration_ms", "aspect",
    "transition", "start_frame", "end_frame", "description",
}


class InvalidPlan(ValueError):
    """The plan cannot be safely handed off."""


def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidPlan(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def read_plan(path):
    # Only open the file explicitly provided by the user. Frame IDs are labels.
    with Path(path).open("r", encoding="utf-8") as stream:
        return json.load(stream, object_pairs_hook=unique_pairs)


def string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise InvalidPlan(f"{field}: expected non-empty text")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise InvalidPlan(f"{field}: control characters are not allowed")
    return value.strip()


def identifier(value, field):
    value = string(value, field)
    if not ID.fullmatch(value):
        raise InvalidPlan(f"{field}: use letters, digits, underscores or hyphens")
    return value


def aspect(value, field):
    value = string(value, field)
    match = RATIO.fullmatch(value)
    if not match:
        raise InvalidPlan(f"{field}: expected positive width:height, e.g. 16:9")
    a, b = map(int, match.groups())
    divisor = math.gcd(a, b)
    return f"{a // divisor}:{b // divisor}"


def integer(value, field, minimum):
    if type(value) is not int or value < minimum:
        raise InvalidPlan(f"{field}: expected integer >= {minimum}")
    return value


def fields(obj, expected, context):
    if not isinstance(obj, dict):
        raise InvalidPlan(f"{context}: expected object")
    missing, unknown = expected - obj.keys(), obj.keys() - expected
    if missing or unknown:
        raise InvalidPlan(f"{context}: missing {sorted(missing)}; unknown {sorted(unknown)}")


def validate(plan):
    fields(plan, {"title", "aspect", "scenes", "shots"}, "plan")
    title = string(plan["title"], "title")
    ratio = aspect(plan["aspect"], "aspect")
    if not isinstance(plan["scenes"], list) or not plan["scenes"]:
        raise InvalidPlan("scenes: expected non-empty array")
    scenes = {}
    for i, scene in enumerate(plan["scenes"]):
        context = f"scenes[{i}]"
        fields(scene, {"id", "name"}, context)
        key = identifier(scene["id"], context + ".id")
        if key in scenes:
            raise InvalidPlan(f"{context}: duplicate scene {key}")
        scenes[key] = string(scene["name"], context + ".name")
    if not isinstance(plan["shots"], list) or not plan["shots"]:
        raise InvalidPlan("shots: expected non-empty array")
    rows, seen = [], set()
    expected_start = 0
    for i, shot in enumerate(plan["shots"]):
        context = f"shots[{i}]"
        fields(shot, SHOT_FIELDS, context)
        row = {field: string(shot[field], f"{context}.{field}")
               for field in ("description", "transition")}
        for field in ("id", "scene", "start_frame", "end_frame"):
            row[field] = identifier(shot[field], f"{context}.{field}")
        if row["id"] in seen:
            raise InvalidPlan(f"{context}: duplicate shot {row['id']}")
        seen.add(row["id"])
        if row["scene"] not in scenes:
            raise InvalidPlan(f"{context}: unknown scene {row['scene']}")
        row["scene_name"] = scenes[row["scene"]]
        row["aspect"] = aspect(shot["aspect"], context + ".aspect")
        if row["aspect"] != ratio:
            raise InvalidPlan(f"{context}: aspect mismatch ({row['aspect']} vs {ratio})")
        row["start_ms"] = integer(shot["start_ms"], context + ".start_ms", 0)
        row["duration_ms"] = integer(shot["duration_ms"], context + ".duration_ms", 1)
        if row["start_ms"] != expected_start:
            kind = "gap" if row["start_ms"] > expected_start else "overlap"
            raise InvalidPlan(f"{context}: timeline {kind}; expected {expected_start} ms")
        row["end_ms"] = row["start_ms"] + row["duration_ms"]
        if row["transition"] not in {"cut", "match"}:
            raise InvalidPlan(f"{context}: transition must be cut or match")
        if row["transition"] == "match":
            if not rows:
                raise InvalidPlan(f"{context}: first shot must use cut")
            previous = rows[-1]
            if previous["scene"] != row["scene"]:
                raise InvalidPlan(f"{context}: match transition crosses scenes")
            if previous["end_frame"] != row["start_frame"]:
                raise InvalidPlan(f"{context}: match transition frame mismatch")
        expected_start = row["end_ms"]
        rows.append(row)
    return title, ratio, rows


def unused_scene_ids(plan, rows):
    """Return declared scene IDs not referenced by any validated shot."""
    used = {row["scene"] for row in rows}
    declared = (identifier(scene["id"], "scene.id") for scene in plan["scenes"])
    return [scene_id for scene_id in declared if scene_id not in used]


def spreadsheet_safe(value):
    # Spreadsheet applications may interpret CSV cells as formulas.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def as_csv(rows):
    output = io.StringIO(newline="")
    columns = ["id", "scene", "scene_name", "start_ms", "duration_ms", "end_ms",
               "aspect", "transition", "start_frame", "end_frame", "description"]
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    return output.getvalue()


def md(value):
    # Escape Markdown metacharacters and raw HTML from user-supplied text.
    return re.sub(r"([\\`*_\[\]{}()<>#+.!|~-])", r"\\\1", str(value))


def as_markdown(title, ratio, rows):
    lines = [f"# {md(title)}", "",
             f"Aspect: {ratio} · Duration: {rows[-1]['end_ms']} ms · Shots: {len(rows)}",
             "", "| Shot | Scene | Start (ms) | End (ms) | Transition | Frames | Description |",
             "| --- | --- | ---: | ---: | --- | --- | --- |"]
    for row in rows:
        cells = [row["id"], row["scene_name"], row["start_ms"], row["end_ms"],
                 row["transition"], f"{row['start_frame']} → {row['end_frame']}",
                 row["description"]]
        lines.append("| " + " | ".join(md(v) for v in cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="Local JSON shot plan")
    parser.add_argument("--format", choices=("summary", "csv", "markdown"), default="summary")
    args = parser.parse_args(argv)
    try:
        plan = read_plan(args.plan)
        title, ratio, rows = validate(plan)
        unused = unused_scene_ids(plan, rows)
        if unused:
            print(
                "Warning: scenes never used by any shot: " + ", ".join(unused),
                file=sys.stderr,
            )
        if args.format == "csv":
            output = as_csv(rows)
        elif args.format == "markdown":
            output = as_markdown(title, ratio, rows)
        else:
            output = (
                f"Valid: {len(rows)} shots, duration {rows[-1]['end_ms']} ms, aspect {ratio}\n"
            )
        sys.stdout.write(output)
        return 0
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Invalid: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
