# Runway Shot Continuity

**A local shot-list validator and production handoff exporter for creators planning AI-assisted video sequences.**

Independent community utility. Not affiliated with or endorsed by Runway. No API key, account, rendering, or network access required.

A shot list may look fine until the next editor discovers a missing frame reference, overlapping shots, or an inconsistent canvas. This tool checks a clear editorial plan before anyone spends generation credits. It exports a deterministic timeline for a collaborator.

## Quickstart

Python 3.10+; no third-party dependencies.

```sh
python shot_continuity.py examples/greenhouse.json
python shot_continuity.py examples/greenhouse.json --format csv > handoff.csv
python shot_continuity.py examples/greenhouse.json --format markdown > handoff.md
python -m unittest discover -s tests -v
```

Expected validation result:

```text
Valid: 3 shots, duration 15000 ms, aspect 16:9
```

## Input and workflow

Copy the original greenhouse example and edit the JSON in a text editor. A plan has a title, project aspect, scenes (each with an ID and name), and an ordered array of shots. Every shot has:

- `id` and `scene`: unique shot ID and a declared scene ID.
- `start_ms`, `duration_ms`: nonnegative integer start and positive integer duration; start at 0, no gaps or overlapping clips.
- `aspect`: positive integer width:height; equivalent ratios like `1920:1080` normalize to `16:9`.
- `transition`: `cut` or `match`. The initial shot is a cut. A match remains in the same scene and uses the preceding shot's end-frame label.
- `start_frame`, `end_frame`: labels (not paths or actual media); use letters, numbers, underscores and hyphens.
- `description`: editorial direction. It is not executed.

By default the check stops at the first invalid entry. To see independent problems together, run `python shot_continuity.py examples/greenhouse.json --collect-errors`. Diagnostics go to stderr and identify the field (for example, `shots[1].duration_ms`). A missing or invalid time does not imply a gap in the next shot. Malformed JSON is still a single read error, and invalid plans never produce a partial export. Exit status: 0 = validated/output produced; 1 = invalid plan or unreadable file; 2 = CLI usage error.

Generated CSV protects formula-leading text with an apostrophe; import as text when working with untrusted data. Markdown escapes metacharacters. All input/output is local; the program never reads the named frame labels, fetches assets, or executes a description.

## Why Runway-oriented?

Runway's official [Image to Video Prompting Guide](https://help.runwayml.com/hc/en-us/articles/48324313115155-Image-to-Video-Prompting-Guide) discusses motion, timing and continuing sequences across clips with the preceding final frame. The editorial match-frame label is inspired by that workflow, not a Runway API field. Consult current [Gen-4 Video Prompting Guide](https://help.runwayml.com/hc/en-us/articles/39789879462419-Gen-4-Video-Prompting-Guide) or the actual model interface when choosing production settings.

This utility's schema is its own. It validates declared editorial durations/aspect ratios, not provider model limits, settings, rendered footage, visual continuity, or asset existence. It supports a single contiguous timeline, not audio, dissolves or multi-track editing. No footage is generated.

## Contribute

See [CONTRIBUTING](CONTRIBUTING.md) and the [roadmap](ROADMAP.md). Small tested fixes, original sample plans and usability feedback are welcome. Please use synthetic input and omit confidential production details.
