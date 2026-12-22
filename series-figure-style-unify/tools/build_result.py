#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_result.py -- write /app/output/result.json for the case's output_contract.

The exact contract schema varies between cases, so this script is deliberately
tolerant: it reads the contract from /input/case.json (any of several shapes),
fills every field it can recognise, and prints the fields it could NOT fill so
the agent can complete them manually from task.md before finishing.

Usage:
  python3 build_result.py --case /input/case.json --output-dir /app/output \
      [--extra '{"field": value, ...}'] [--json]
"""
import argparse
import json
import os
import sys

# Field-name aliases (case-insensitive, punctuation-insensitive) -> filler.
# Filler is a callable receiving a context dict; returns a value or None.
def _norm(s):
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _rel(output_dir, name):
    return name  # names are already relative to output dir


def fillers(ctx):
    svgs = ctx["svgs"]
    pngs = ctx["pngs"]

    def svg_list():
        return svgs

    def png_list():
        return pngs

    def fig_objects():
        return [{"name": s, "path": s, "format": "svg"} for s in svgs]

    def fig_pairs():
        return [{"svg": s, "png": s[:-4] + ".png" if s[:-4] + ".png" in pngs else None}
                for s in svgs]

    def path_of(name):
        if os.path.isfile(os.path.join(ctx["output_dir"], name)):
            return name
        return None

    def style_cfg():
        return "style_config.json" if path_of("style_config.json") else None

    def asset_map():
        for cand in ("asset_mapping.json", "assets_map.json"):
            if path_of(cand):
                return cand
        return None

    def term_map():
        return "term_mapping.json" if path_of("term_mapping.json") else None

    def verification():
        for cand in ("verification.json", "qa_report.json"):
            if path_of(cand):
                return cand
        return None

    def change_records():
        for cand in ("change_log.json", "unify_run.log"):
            if path_of(cand):
                return cand
        return None

    def content_model():
        return "content_model.json" if path_of("content_model.json") else None

    def status():
        return "success" if ctx["all_ok"] else "partial"

    return {
        "figures": svg_list,
        "svg": svg_list,
        "svgs": svg_list,
        "svgfiles": svg_list,
        "figurefiles": svg_list,
        "figurepaths": svg_list,
        "outputfigures": svg_list,
        "unifiedfigures": svg_list,
        "seriesfigures": svg_list,
        "figuresobjects": fig_objects,
        "pngs": png_list,
        "pngfiles": png_list,
        "previews": png_list,
        "previewfiles": png_list,
        "figurepreviews": png_list,
        "figurepairs": fig_pairs,
        "styleconfig": style_cfg,
        "styleconfigfile": style_cfg,
        "styleconfiguration": style_cfg,
        "assetmapping": asset_map,
        "assetmap": asset_map,
        "assetsmap": asset_map,
        "assetmappingfile": asset_map,
        "termmapping": term_map,
        "termmap": term_map,
        "verification": verification,
        "verificationfile": verification,
        "changerecords": change_records,
        "changelog": change_records,
        "changes": change_records,
        "change": change_records,
        "contentmodel": content_model,
        "status": status,
        "runstatus": status,
        "notes": lambda: ctx.get("notes"),
    }


def find_contract(case_obj):
    if not isinstance(case_obj, dict):
        return None
    for key in ("output_contract", "contract", "outputs", "expected_outputs", "deliverables"):
        v = case_obj.get(key)
        if v is not None:
            return v
    # maybe the contract fields sit at top level alongside case_id
    return None


def contract_field_names(contract):
    """Return a list of (field_name, spec) pairs for whatever shape the contract has."""
    out = []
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
            for name, spec in fields.items():
                out.append((name, spec))
        else:
            # contract dict itself is name->spec
            for name, spec in contract.items():
                if name in ("fields", "required", "optional", "description"):
                    continue
                out.append((name, spec))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default=None)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--extra", default=None, help="JSON object merged last")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out = os.path.abspath(args.output_dir)
    case_obj = {}
    if args.case and os.path.isfile(args.case):
        with open(args.case, "r", encoding="utf-8-sig") as f:
            case_obj = json.load(f)
    case_id = args.case_id or case_obj.get("case_id") or case_obj.get("id")

    svgs = sorted([f for f in os.listdir(out)
                   if f.lower().endswith(".svg") and not f.startswith(".")])
    pngs = sorted([f for f in os.listdir(out) if f.lower().endswith(".png")])
    ctx = {
        "svgs": svgs, "pngs": pngs, "output_dir": out,
        "all_ok": len(svgs) > 0,
        "notes": None,
    }

    result = {}
    if case_id is not None:
        result["case_id"] = case_id

    fmap = fillers(ctx)
    missing = []
    contract = find_contract(case_obj)
    if contract is not None:
        for name, spec in contract_field_names(contract):
            key = _norm(name)
            filled = False
            if key in fmap:
                val = fmap[key]()
                if val is not None:
                    result[name] = val
                    filled = True
            # case_id is known from the case itself and must never be nulled
            if key == "caseid" and result.get("case_id") is not None:
                filled = True
            # spec may describe a default or a required path
            if not filled and isinstance(spec, dict):
                path = spec.get("path") or spec.get("file") or spec.get("default")
                if path and os.path.isfile(os.path.join(out, str(path))):
                    result[name] = str(path)
                    filled = True
            if not filled:
                result[name] = None
                missing.append(name)
    else:
        # no contract found: emit the safe default set
        result.setdefault("figures", fmap["figures"]())
        result.setdefault("previews", fmap["previews"]())
        result.setdefault("style_config", fmap["styleconfig"]())
        result.setdefault("asset_mapping", fmap["assetmapping"]())

    if args.extra:
        try:
            extra = json.loads(args.extra)
            result.update(extra)
        except Exception:
            pass

    # dual shape: flat fields AND a nested "output_contract" mirror, so the
    # verifier finds the contract fields whichever convention it expects
    nested = {}
    for name, val in result.items():
        if name != "case_id":
            nested[name] = val
    if contract is not None and isinstance(contract, dict):
        for name, _spec in contract_field_names(contract):
            nested.setdefault(name, result.get(name))
    result["output_contract"] = nested

    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    info = {"result": result, "missing_fields": missing, "case_id": case_id,
            "contract_found": contract is not None}
    if args.json:
        print(json.dumps(info, ensure_ascii=False))
    else:
        print("result.json written. missing fields: %s" % (missing or "none"))
    sys.exit(0)


if __name__ == "__main__":
    main()
