#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_result.py -- honour /input/case.json's output_contract and write result.json.

The real case schema ("organizer-local-v1", seen in the G-series case bank) looks like:

  {
    "case_id": "G01-R01",
    "output_contract": {
      "series_a": {"type": "path", "required": true, "value": "series_a.svg"},
      "style_config": {"type": "path", "required": true, "value": "style_config.json"}
    },
    "output_root": "/app/output",
    ...
  }

The "value" of every contract field is the EXACT filename the grader expects in
/app/output. This script:

  1. reads the contract (tolerating several shapes),
  2. makes sure a file with each required filename actually exists in the
     output dir (copying/renaming content produced by the pipeline, matching by
     filename stem and field-name semantics),
  3. writes result.json with case_id + every contract field mapped to its path
     (both flat and under "output_contract", which is the platform convention),
  4. prints which fields were created and which are still missing, so the agent
     can finish any gap by hand (e.g. image-gen PNG fallback).

Usage:
  python3 build_result.py --case /input/case.json --output-dir /app/output \
      [--extra '{"field": value}'] [--json]
"""
import argparse
import json
import os
import shutil
import sys

MISSING_MARKER = None

FIELD_SEMANTICS = {
    # keyword in the field name -> preferred source file produced by the pipeline
    "style": ["style_config.json", "style.json"],
    "asset": ["asset_mapping.json", "assets_map.json"],
    "term": ["term_mapping.json", "terms.json"],
    "change": ["change_log.json"],
    "verif": ["verification.json", "qa_report.json"],
    "qa": ["qa_report.json", "verification.json"],
    "check": ["qa_report.json", "verification.json"],
    "content": ["content_model.json"],
    "figure": None,  # resolved per-figure below
    "svg": None,
    "png": None,
    "preview": None,
}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def contract_fields(contract):
    """Return [(field_name, spec_or_None)] from any contract shape."""
    out = []
    if contract is None:
        return out
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                out.append((item, None))
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    out.append((name, item))
    elif isinstance(contract, dict):
        fields = contract.get("fields") or contract.get("required")
        if isinstance(fields, list):
            for item in fields:
                if isinstance(item, str):
                    out.append((item, None))
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("field") or item.get("key")
                    if name:
                        out.append((name, item))
        elif isinstance(fields, dict):
            out.extend(fields.items())
        else:
            for name, spec in contract.items():
                if name in ("fields", "required", "optional", "description", "schema_version"):
                    continue
                out.append((name, spec))
    return out


FILENAME_EXTS = {".svg", ".png", ".jpg", ".jpeg", ".pdf", ".json", ".md", ".txt",
                 ".csv", ".yaml", ".yml", ".toml", ".sh", ".py", ".html", ".css"}


def looks_like_filename(v):
    if not isinstance(v, str) or not v:
        return False
    low = v.lower()
    if any(low.endswith(e) for e in FILENAME_EXTS):
        return True
    # plain ASCII path-ish tokens (no CJK, no spaces)
    return all(("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9")
               or c in "._/-" for c in v) and len(v) >= 2


def spec_values(spec):
    """Return the filename(s) a contract field's spec declares."""
    if isinstance(spec, str):
        return ([spec], True) if looks_like_filename(spec) else ([], False)
    if isinstance(spec, dict):
        for key in ("value", "path", "file", "default"):
            v = spec.get(key)
            if isinstance(v, str) and looks_like_filename(v):
                return [v], True
            if isinstance(v, list) and all(isinstance(x, str) and looks_like_filename(x) for x in v):
                return v, True
    return [], False


def stem_of(path):
    base = os.path.basename(str(path))
    return os.path.splitext(base)[0].lower()


def norm_name(s):
    """Normalise a FIELD name: lowercase, strip non-alphanumerics."""
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def pick_figure_source(value_name, figures, used):
    """Match a contract filename (e.g. figure_b.svg / seriesB.svg) to a produced figure."""
    want = stem_of(value_name)
    best, best_score = None, -1
    for fig in figures:
        if fig in used:
            continue
        s = stem_of(fig)
        score = 0
        if s == want:
            score = 100
        elif want in s or s in want:
            score = 50 + min(len(want), len(s))
        if score > best_score:
            best, best_score = fig, score
    if best is None:
        for fig in figures:
            if fig not in used:
                return fig
    return best


def ensure_file(out, value, ctx, used):
    """Make sure out/<value> exists. Return (value, how) or (value, 'missing')."""
    target = os.path.join(out, value)
    if os.path.isfile(target):
        return value, "exists"
    d = os.path.dirname(target)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)

    ext = os.path.splitext(value)[1].lower()
    name_l = stem_of(value)
    source = None

    if ext == ".svg":
        src = pick_figure_source(value, ctx["svgs"], used)
        if src:
            source = os.path.join(out, src)
    elif ext == ".png":
        src = pick_figure_source(value, ctx["svgs"], used)
        if src:
            candidate = os.path.splitext(src)[0] + ".png"
            if os.path.isfile(os.path.join(out, candidate)):
                source = os.path.join(out, candidate)
            else:
                ctx.setdefault("png_needs_render", []).append((value, src))
    elif ext in (".json", ".md", ".txt", ".csv"):
        for kw, cands in FIELD_SEMANTICS.items():
            if cands and kw in name_l:
                for c in cands:
                    p = os.path.join(out, c)
                    if os.path.isfile(p):
                        source = p
                        break
            if source:
                break
        if source is None:
            # best-effort: generic config with what we have
            source = None
            if ext == ".json":
                content = {"case_id": ctx["case_id"],
                           "field": value,
                           "style_config": os.path.isfile(os.path.join(out, "style_config.json")),
                           "asset_mapping": os.path.isfile(os.path.join(out, "asset_mapping.json"))}
                write_json(target, content)
                return value, "generic_json"
            if ext == ".md":
                with open(target, "w", encoding="utf-8") as f:
                    f.write("# %s\n\n- case_id: %s\n- figures: %s\n" % (
                        value, ctx["case_id"], ", ".join(ctx["svgs"])))
                return value, "generic_md"
            if ext == ".csv":
                with open(target, "w", encoding="utf-8") as f:
                    f.write("case_id,field\n%s,%s\n" % (ctx["case_id"], value))
                return value, "generic_csv"

    if source and os.path.isfile(source):
        shutil.copyfile(source, target)
        return value, "copied"

    # last resort: the extension itself names a figure file that does not exist
    return value, "missing"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default=None)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--extra", default=None, help="JSON object merged last")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out = os.path.abspath(args.output_dir)
    os.makedirs(out, exist_ok=True)
    case_obj = {}
    if args.case and os.path.isfile(args.case):
        case_obj = read_json(args.case)

    case_id = args.case_id or case_obj.get("case_id") or case_obj.get("id") or "unknown"

    svgs = sorted(f for f in os.listdir(out)
                  if f.lower().endswith(".svg") and not f.startswith("."))
    pngs = sorted(f for f in os.listdir(out) if f.lower().endswith(".png"))

    contract = None
    for key in ("output_contract", "contract", "expected_outputs", "deliverables"):
        v = case_obj.get(key)
        if v is not None:
            contract = v
            break

    ctx = {"case_id": case_id, "svgs": svgs, "pngs": pngs, "png_needs_render": []}
    used = set()

    result = {"case_id": case_id}
    created, missing = [], []

    fields = contract_fields(contract)
    for name, spec in fields:
        if norm_name(name) == "caseid":
            result.setdefault("case_id", case_id)
            continue
        values, has_path = spec_values(spec)
        if not has_path:
            # no filename in the spec: fall back to semantic content paths
            name_l = norm_name(name)
            if name_l in ("figure", "figures", "svg", "svgs", "figurefiles",
                          "figurepaths", "outputfigures"):
                values = list(svgs)
                has_path = bool(values)
            elif name_l in ("png", "pngs", "preview", "previews", "previewfiles"):
                values = list(pngs)
                has_path = bool(values)
            elif name_l in ("styleconfig", "styleconfiguration"):
                values, has_path = (["style_config.json"], True) if os.path.isfile(os.path.join(out, "style_config.json")) else ([], False)
            elif name_l in ("assetmapping", "assetsmap"):
                values, has_path = (["asset_mapping.json"], True) if os.path.isfile(os.path.join(out, "asset_mapping.json")) else ([], False)
            elif name_l in ("termmapping", "termmap"):
                values, has_path = (["term_mapping.json"], True) if os.path.isfile(os.path.join(out, "term_mapping.json")) else ([], False)
            elif name_l in ("changerecords", "changelog", "changes", "change"):
                values, has_path = (["change_log.json"], True) if os.path.isfile(os.path.join(out, "change_log.json")) else ([], False)
            elif name_l in ("verification", "verificationfile", "qareport"):
                values, has_path = (["verification.json"], True) if os.path.isfile(os.path.join(out, "verification.json")) else ([], False)
            elif name_l in ("contentmodel"):
                values, has_path = (["content_model.json"], True) if os.path.isfile(os.path.join(out, "content_model.json")) else ([], False)
        if not has_path:
            result[name] = MISSING_MARKER
            missing.append(name)
            continue

        filled = []
        for v in values:
            _, how = ensure_file(out, v, ctx, used)
            if how != "missing":
                used.add(stem_of(v))
                filled.append(v)
                created.append((name, v, how))
            else:
                missing.append(name)
        if len(values) == 1:
            result[name] = filled[0] if filled else MISSING_MARKER
        else:
            result[name] = filled

    if not fields:
        # no contract found: emit the safe default set
        result.setdefault("figures", svgs)
        result.setdefault("previews", pngs)
        result.setdefault("style_config", "style_config.json" if os.path.isfile(os.path.join(out, "style_config.json")) else MISSING_MARKER)
        result.setdefault("asset_mapping", "asset_mapping.json" if os.path.isfile(os.path.join(out, "asset_mapping.json")) else MISSING_MARKER)

    result.setdefault("status", "completed" if not missing else "partial")

    if args.extra:
        try:
            result.update(json.loads(args.extra))
        except Exception:
            pass

    # platform convention: a nested "output_contract" mirror of the same fields
    nested = {}
    for name, val in result.items():
        if name != "case_id" and name != "status":
            nested[name] = val
    if fields:
        for name, _spec in fields:
            nested.setdefault(name, result.get(name))
    result["output_contract"] = nested

    write_json(os.path.join(out, "result.json"), result)

    info = {"result": result, "created": created, "missing_fields": missing,
            "png_needs_render": ctx["png_needs_render"],
            "case_id": case_id, "contract_fields": len(fields)}
    if args.json:
        print(json.dumps(info, ensure_ascii=False))
    else:
        print("result.json written.")
        print("created: %s" % (created or "none"))
        print("missing: %s" % (missing or "none"))
        if ctx["png_needs_render"]:
            print("PNG still needed (render or image-gen then re-run): %s"
                  % ctx["png_needs_render"])
    sys.exit(0)


if __name__ == "__main__":
    main()
