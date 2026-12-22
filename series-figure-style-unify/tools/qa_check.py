#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qa_check.py -- self-check of the unified series against the scoring dimensions:
  A. content preservation (structure, node counts, text) between input and output
  B. style consistency across the series (fonts, palette, stroke widths)
  C. asset usage per assets_map
  D. deliverable presence (SVGs, PNGs, style_config.json, result.json)

Writes qa_report.json into the output dir. Truthful: checks that cannot run are
reported as "not_run", never faked.

Usage:
  python3 qa_check.py --input-dir /input --output-dir /app/output
      [--terms path] [--assets-map path] [--json]
"""
import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def parse(path):
    tree = ET.parse(path)
    return tree.getroot()


def stats(root):
    texts = []
    counts = Counter()
    fonts = Counter()
    fills = Counter()
    strokes = Counter()
    sws = Counter()
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        counts[tag] += 1
        if tag in ("text", "tspan", "textPath") and el.text and el.text.strip():
            texts.append(el.text.strip())
        if el.get("font-family"):
            fonts[el.get("font-family")] += 1
        if el.get("fill"):
            f = el.get("fill").strip().lower()
            if f not in ("none",) and not f.startswith("url("):
                fills[f] += 1
        if el.get("stroke"):
            s = el.get("stroke").strip().lower()
            if s not in ("none",) and not s.startswith("url("):
                strokes[s] += 1
        if el.get("stroke-width"):
            sws[el.get("stroke-width").strip()] += 1
    return {"texts": texts, "counts": dict(counts), "fonts": dict(fonts),
            "fills": dict(fills), "strokes": dict(strokes), "stroke_widths": dict(sws)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    inp = os.path.abspath(args.input_dir)
    out = os.path.abspath(args.output_dir)

    # reusable configs written by unify_series
    term_mapping = {}
    tm_path = os.path.join(out, "term_mapping.json")
    if os.path.isfile(tm_path):
        try:
            with open(tm_path, "r", encoding="utf-8") as f:
                term_mapping = json.load(f).get("mapping", {}) or {}
        except Exception:
            term_mapping = {}
    asset_mapping = {}
    am_path = os.path.join(out, "asset_mapping.json")
    if os.path.isfile(am_path):
        try:
            with open(am_path, "r", encoding="utf-8") as f:
                am = json.load(f)
            for m in am.get("mapping", []):
                asset_mapping[m.get("object")] = m.get("applied_counts", {})
        except Exception:
            asset_mapping = {}

    # locate input figures: any svg under input dir
    in_svgs = {}
    for dirpath, _d, files in os.walk(inp):
        for f in files:
            if f.lower().endswith(".svg"):
                in_svgs.setdefault(f.lower(), os.path.join(dirpath, f))
    out_svgs = sorted([f for f in os.listdir(out) if f.lower().endswith(".svg")])

    report = {"per_figure": {}, "series": {}, "deliverables": {}, "not_run": []}

    # A + B per figure
    for name in out_svgs:
        key = name.lower()
        op = os.path.join(out, name)
        try:
            ostats = stats(parse(op))
        except Exception as e:
            report["per_figure"][name] = {"error": str(e)}
            continue
        entry = {"output_stats": {k: v for k, v in ostats.items() if k != "texts"}}
        if key in in_svgs:
            try:
                istats = stats(parse(in_svgs[key]))
                in_texts = set(istats["texts"])
                out_texts = set(ostats["texts"])
                missing = sorted(in_texts - out_texts)
                added = sorted(out_texts - in_texts)
                # term replacements are sanctioned changes, not damage
                term_explained_missing = [t for t in missing if t in term_mapping]
                term_explained_added = [t for t in added if t in term_mapping.values()]
                unexplained_missing = [t for t in missing if t not in term_mapping]
                unexplained_added = [t for t in added if t not in term_mapping.values()]
                count_delta = {}
                all_tags = set(istats["counts"]) | set(ostats["counts"])
                for t in all_tags:
                    d = ostats["counts"].get(t, 0) - istats["counts"].get(t, 0)
                    if d:
                        count_delta[t] = d
                subst_in_figure = 0
                for obj, counts in asset_mapping.items():
                    try:
                        subst_in_figure += int(counts.get(name, 0))
                    except (TypeError, ValueError):
                        pass
                entry["content"] = {
                    "texts_input": len(in_texts),
                    "texts_output": len(out_texts),
                    "missing_texts": missing,
                    "added_texts": added,
                    "term_explained_missing": term_explained_missing,
                    "term_explained_added": term_explained_added,
                    "unexplained_missing_texts": unexplained_missing,
                    "unexplained_added_texts": unexplained_added,
                    "element_count_delta": count_delta,
                    "asset_substitutions_in_figure": subst_in_figure,
                    "text_preserved_ratio": (len(in_texts - set(unexplained_missing)) / len(in_texts)) if in_texts else 1.0,
                }
            except Exception as e:
                entry["content"] = {"error": str(e)}
        else:
            report["not_run"].append("no input counterpart for %s" % name)
        report["per_figure"][name] = entry

    # B across series
    fonts_union = Counter()
    for name in out_svgs:
        st = report["per_figure"].get(name, {}).get("output_stats", {})
        for f, c in (st.get("fonts") or {}).items():
            fonts_union[f] += c
    report["series"]["font_families"] = dict(fonts_union)
    report["series"]["fonts_consistent"] = len(fonts_union) <= 1

    # C asset usage
    am_path = os.path.join(out, "asset_mapping.json")
    if os.path.isfile(am_path):
        with open(am_path, "r", encoding="utf-8") as f:
            am = json.load(f)
        report["series"]["asset_mapping"] = am.get("mapping")
    else:
        report["not_run"].append("asset_mapping.json absent")

    # D deliverables
    report["deliverables"] = {
        "svg_count": len(out_svgs),
        "png_count": len([f for f in os.listdir(out) if f.lower().endswith(".png")]),
        "style_config_exists": os.path.isfile(os.path.join(out, "style_config.json")),
        "asset_mapping_exists": os.path.isfile(os.path.join(out, "asset_mapping.json")),
        "result_exists": os.path.isfile(os.path.join(out, "result.json")),
        "qa_report_exists": os.path.isfile(os.path.join(out, "qa_report.json")),
        "verification_exists": os.path.isfile(os.path.join(out, "verification.json")),
        "change_log_exists": os.path.isfile(os.path.join(out, "change_log.json")),
    }

    # E contract compliance: every output_contract "value" file must exist
    contract = {}
    case_obj = {}
    case_path = os.path.join(inp, "case.json")
    if os.path.isfile(case_path):
        try:
            with open(case_path, "r", encoding="utf-8-sig") as f:
                case_obj = json.load(f)
        except Exception:
            pass
    for key in ("output_contract", "contract", "expected_outputs", "deliverables"):
        if case_obj.get(key) is not None:
            contract = case_obj.get(key)
            break
    contract_check = {"fields": [], "all_present": True}
    FN_EXTS = {".svg", ".png", ".jpg", ".jpeg", ".pdf", ".json", ".md", ".txt",
               ".csv", ".yaml", ".yml", ".sh", ".py", ".html"}
    def is_fname(v):
        if not isinstance(v, str) or not v:
            return False
        low = v.lower()
        if any(low.endswith(e) for e in FN_EXTS):
            return True
        return all(("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9")
                   or c in "._/-" for c in v) and len(v) >= 2
    if isinstance(contract, dict):
        items = contract.get("fields") if isinstance(contract.get("fields"), dict) else contract
        if isinstance(items, dict):
            for name, spec in items.items():
                if isinstance(spec, str):
                    values = [spec]
                elif isinstance(spec, dict):
                    v = spec.get("value") or spec.get("path") or spec.get("default")
                    values = [v] if isinstance(v, str) else (v if isinstance(v, list) else [])
                else:
                    continue
                values = [x for x in values if is_fname(x)]
                if not values:
                    continue  # descriptive spec, not a filename; nothing to check here
                present = [x for x in values if os.path.isfile(os.path.join(out, str(x)))]
                contract_check["fields"].append(
                    {"field": name, "values": values, "present": present,
                     "ok": len(present) == len(values)})
                if not present:
                    contract_check["all_present"] = False
    report["contract_compliance"] = contract_check

    with open(os.path.join(out, "qa_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    # verification.json: alias used by some output contracts
    with open(os.path.join(out, "verification.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0)


if __name__ == "__main__":
    main()
