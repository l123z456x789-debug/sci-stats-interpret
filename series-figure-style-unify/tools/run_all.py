#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_all.py -- one-shot pipeline driver for the G01 series-figure skill.

Zero-argument entry for the runtime agent: discovers inputs and outputs
automatically, runs the whole deterministic chain, and prints what (if
anything) still needs manual/image-tool action.

  unify (style+assets+terms) -> render PNGs -> self-check -> build result.json
  -> render contract PNGs -> final self-check

Usage:
  python3 /skills/weekly-skill/tools/run_all.py
  python3 run_all.py --input /input --output /app/output --work /app/work
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def run(args, cwd=None):
    r = subprocess.run([sys.executable] + args, cwd=cwd,
                       capture_output=True, text=True)
    return r


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def find_input(root):
    for base in (root, os.path.join(root, "inputs")):
        if base and os.path.isdir(base):
            for name in ("case.json", "style.json", "task.md"):
                if os.path.isfile(os.path.join(base, name)):
                    return root
    # case files may live at /input while figures are at /input/inputs/**
    if os.path.isdir(os.path.join(root, "inputs")):
        return root
    return root


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--skip-render", action="store_true")
    args = ap.parse_args()

    input_dir = find_input(args.input)
    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    case_path = os.path.join(input_dir, "case.json")
    if not os.path.isfile(case_path):
        alt = os.path.join(args.input, "case.json")
        if os.path.isfile(alt):
            case_path = alt

    print("== [1/6] unify series figures ==")
    r = run([os.path.join(HERE, "unify_series.py"),
             "--input-dir", input_dir, "--output-dir", args.output,
             "--work-dir", args.work, "--json"])
    print(r.stdout.strip())
    if r.returncode not in (0, 3):
        print(r.stderr[-2000:])

    if not args.skip_render:
        print("== [2/6] render PNG previews ==")
        r = run([os.path.join(HERE, "svg_render.py"),
                 "--output-dir", args.output, "--json"])
        print(r.stdout.strip())

    print("== [3/6] self-check ==")
    r = run([os.path.join(HERE, "qa_check.py"),
             "--input-dir", input_dir, "--output-dir", args.output, "--json"])
    print(r.stdout.strip()[:1500])

    print("== [4/6] build result.json ==")
    r = run([os.path.join(HERE, "build_result.py"),
             "--case", case_path, "--output-dir", args.output, "--json"])
    print(r.stdout.strip()[:2000])
    info = None
    for line in r.stdout.strip().splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                info = json.loads(line)
            except Exception:
                pass

    # contract PNGs that could not be produced because no renderer was found
    needs = []
    if info:
        needs = info.get("png_needs_render") or []
    if needs and not args.skip_render:
        print("== [5/6] render contract PNGs (named pairs) ==")
        pairs = {}
        for png_name, svg_name in needs:
            pairs[png_name] = svg_name
        r = run([os.path.join(HERE, "svg_render.py"),
                 "--output-dir", args.output,
                 "--pairs", json.dumps(pairs, ensure_ascii=False), "--json"])
        print(r.stdout.strip()[:800])
        r = run([os.path.join(HERE, "build_result.py"),
                 "--case", case_path, "--output-dir", args.output, "--json"])
        print(r.stdout.strip()[:2000])

    print("== [6/6] final self-check ==")
    r = run([os.path.join(HERE, "qa_check.py"),
             "--input-dir", input_dir, "--output-dir", args.output, "--json"])
    print(r.stdout.strip()[:1500])

    final = load_json(os.path.join(args.output, "result.json"))
    if final:
        missing = [k for k, v in final.items()
                   if k != "output_contract" and v is None]
        print("RESULT: %s fields, missing=%s"
              % (len(final), missing or "none"))
        if missing:
            print("ACTION: fill missing fields; for missing PNGs call the "
                  "image tool with a faithful description of the SVG, then "
                  "re-run build_result.py.")
    else:
        print("ERROR: result.json missing")


if __name__ == "__main__":
    main()
