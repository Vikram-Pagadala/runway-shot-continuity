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


def validate(plan, *, collect_errors=False):
    errors = []

    def problem(path, message, field=None):
        # Keep the original first-error messages in the default mode.
        if field is not None and collect_errors:
            path = f"{path}.{field}"
        message = f"{path}: {message}"
        if not collect_errors:
            raise InvalidPlan(message)
        errors.append(message)

    def object_fields(obj, expected, path):
        if not collect_errors:
            fields(obj, expected, path)
            return obj
        if not isinstance(obj, dict):
            problem(path, "expected object")
            return {}
        for key in sorted(expected - obj.keys()):
            problem(path, "missing field", key)
        for key in sorted(obj.keys() - expected):
            problem(path, "unknown field", key)
        return obj

    def value(obj, key, check, path="", *args):
        if key not in obj:
            return None  # fields() already diagnosed this
        try:
            return check(obj[key], f"{path}.{key}" if path else key, *args)
        except InvalidPlan as exc:
            if not collect_errors:
                raise
            errors.append(str(exc))
            return None

    def items(key):
        if key not in plan:
            return []
        if not isinstance(plan[key], list) or not plan[key]:
            problem(key, "expected non-empty array")
            return []
        return plan[key]

    plan = object_fields(plan, {"title", "aspect", "scenes", "shots"}, "plan")
    title = value(plan, "title", string)
    ratio = value(plan, "aspect", aspect)
    scenes = {}
    scene_items = items("scenes")
    scene_ids_complete = bool(scene_items)
    for i, scene in enumerate(scene_items):
        path = f"scenes[{i}]"
        scene = object_fields(scene, {"id", "name"}, path)
        key = value(scene, "id", identifier, path)
        if key is None:
            # A missing or invalid declaration can't identify reference errors.
            scene_ids_complete = False
        elif key in scenes:
            problem(path, f"duplicate scene {key}", "id")
        name = value(scene, "name", string, path)
        if key is not None:
            scenes[key] = name

    rows, seen = [], set()
    expected_start = 0
    for i, shot in enumerate(items("shots")):
        path = f"shots[{i}]"
        shot = object_fields(shot, SHOT_FIELDS, path)
        row = {key: value(shot, key, string, path) for key in ("description", "transition")}
        for key in ("id", "scene", "start_frame", "end_frame"):
            row[key] = value(shot, key, identifier, path)
        if row["id"] is not None:
            if row["id"] in seen:
                problem(path, f"duplicate shot {row['id']}", "id")
            seen.add(row["id"])
        if row["scene"] is not None and scene_ids_complete and row["scene"] not in scenes:
            problem(path, f"unknown scene {row['scene']}", "scene")
        row["scene_name"] = scenes.get(row["scene"])
        row["aspect"] = value(shot, "aspect", aspect, path)
        if ratio is not None and row["aspect"] is not None and row["aspect"] != ratio:
            problem(path, f"aspect mismatch ({row['aspect']} vs {ratio})", "aspect")
        start = value(shot, "start_ms", integer, path, 0)
        duration = value(shot, "duration_ms", integer, path, 1)
        if start is not None and expected_start is not None and start != expected_start:
            kind = "gap" if start > expected_start else "overlap"
            problem(path, f"timeline {kind}; expected {expected_start} ms", "start_ms")
        row["start_ms"], row["duration_ms"] = start, duration
        row["end_ms"] = start + duration if start is not None and duration is not None else None
        if row["transition"] is not None and row["transition"] not in {"cut", "match"}:
            problem(path, "transition must be cut or match", "transition")
        if row["transition"] == "match":
            if i == 0:
                problem(path, "first shot must use cut", "transition")
            else:
                previous = rows[-1]
                if previous["scene"] in scenes and row["scene"] in scenes:
                    if previous["scene"] != row["scene"]:
                        problem(path, "match transition crosses scenes", "transition")
                    elif (previous["end_frame"] is not None and row["start_frame"] is not None
                          and previous["end_frame"] != row["start_frame"]):
                        problem(path, "match transition frame mismatch", "start_frame")
        # Keep the immediately preceding shot even when some of its fields are invalid.
        # A later complete interval can supply the next boundary again.
        expected_start = row["end_ms"]
        rows.append(row)
    if errors:
        raise InvalidPlan("\n".join(errors))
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
    parser.add_argument("--collect-errors", action="store_true",
                        help="List independent validation errors together on stderr")
    args = parser.parse_args(argv)
    try:
        plan = read_plan(args.plan)
        title, ratio, rows = validate(plan, collect_errors=args.collect_errors)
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
