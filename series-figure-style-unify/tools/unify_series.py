#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unify_series.py -- G01 series figure style unification pipeline (stdlib only).

Deterministic SVG-level processing that keeps scientific content intact:
positions, paths, structure, node counts and text are preserved unless an
explicit input rule (style.json / assets_map.json / terms.csv) says otherwise.

Usage:
  python3 unify_series.py --input-dir /input --output-dir /app/output
                         [--work-dir /app/work]
                         [--style path/to/style.json]
                         [--assets-map path/to/assets_map.json]
                         [--terms path/to/terms.csv]
                         [--figures a.svg,b.svg,...]   # override figure list
                         [--reference a.svg]           # reference figure name
                         [--names outa.svg,outb.svg]   # output basenames (same order as figures)
                         [--json]                      # machine-readable summary to stdout

Exit codes: 0 success (partial allowed, see summary), 2 input missing, 3 all figures failed.
"""
import argparse
import copy
import csv
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
    "blue": "#0000ff", "yellow": "#ffff00", "orange": "#ffa500", "purple": "#800080",
    "gray": "#808080", "grey": "#808080", "cyan": "#00ffff", "magenta": "#ff00ff",
    "pink": "#ffc0cb", "brown": "#a52a2a", "navy": "#000080", "gold": "#ffd700",
    "silver": "#c0c0c0", "teal": "#008080", "lime": "#00ff00", "maroon": "#800000",
    "olive": "#808000", "violet": "#ee82ee", "indigo": "#4b0082", "coral": "#ff7f50",
    "salmon": "#fa8072", "steelblue": "#4682b4", "skyblue": "#87ceeb", "tan": "#d2b48c",
    "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3", "darkgray": "#a9a9a9",
    "darkgrey": "#a9a9a9", "ivory": "#fffff0", "beige": "#f5f5dc",
}

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_RE = re.compile(r"^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9.]+))?\s*\)$")


def norm_color(value):
    """Normalize a CSS color to lowercase #rrggbb or #rrggbbaa; return None if not a color."""
    if value is None:
        return None
    v = value.strip()
    if not v or v.lower() == "none":
        return None
    if v.lower() == "currentcolor":
        return None
    if v.startswith("url("):
        return None  # gradient/pattern reference
    if HEX_RE.match(v):
        v = v[1:]
        if len(v) == 3:
            v = "".join(ch * 2 for ch in v)
        if len(v) == 6:
            return "#" + v.lower()
        if len(v) == 8:
            return "#" + v.lower()
    m = RGB_RE.match(v)
    if m:
        r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        a = m.group(4)
        if a is None:
            return "#%02x%02x%02x" % (r, g, b)
        alpha = int(round(float(a) * 255))
        return "#%02x%02x%02x%02x" % (r, g, b, alpha)
    low = v.lower()
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]
    return None


def hex_to_rgb(h):
    h = h.lstrip("#")
    if len(h) == 8:
        h = h[:6]
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def is_light(c):
    """True when the color is white-ish."""
    try:
        r, g, b = hex_to_rgb(c)
    except Exception:
        return False
    return r > 245 and g > 245 and b > 245


def is_dark_neutral(c):
    """True when near-black achromatic (typical text ink)."""
    try:
        r, g, b = hex_to_rgb(c)
    except Exception:
        return False
    return abs(r - g) < 8 and abs(g - b) < 8 and r < 60


def color_distance(a, b):
    ra, ga, ba = hex_to_rgb(a)
    rb, gb, bb = hex_to_rgb(b)
    return ((ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2) ** 0.5


def localname(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def read_csv_dict(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return {}
    header = [c.strip() for c in rows[0]]
    # try to find the two relevant columns
    key_col = value_col = None
    for idx, h in enumerate(header):
        hl = h.lower()
        if key_col is None and hl in ("term", "original", "source", "label", "from", "old", "raw", "词", "原文"):
            key_col = idx
        if value_col is None and hl in ("standard", "unified", "canonical", "target", "to", "new", "norm", "统一", "标准"):
            value_col = idx
    if key_col is None or value_col is None:
        # fallback: first column -> second column
        if len(header) >= 2:
            key_col, value_col = 0, 1
        else:
            return {}
    mapping = {}
    for row in rows[1:]:
        if len(row) > max(key_col, value_col):
            k = row[key_col].strip()
            v = row[value_col].strip()
            if k and v and k != v:
                mapping[k] = v
    return mapping


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------

def walk_files(root):
    out = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            out.append(os.path.join(dirpath, fn))
    return out


def find_by_basename(candidates, names):
    """names: iterable of basenames to locate among candidates; returns first match per name."""
    by_base = {}
    for p in candidates:
        by_base.setdefault(os.path.basename(p).lower(), []).append(p)
    found = {}
    for name in names:
        hits = by_base.get(name.lower(), [])
        if hits:
            found[name] = hits[0]
    return found


STYLE_NAMES = ["style.json", "styles.json", "style_config.json", "fig_style.json"]
ASSET_MAP_NAMES = ["assets_map.json", "asset_map.json", "assets.json", "asset_mapping.json"]
TERM_NAMES = ["terms.csv", "term_map.csv", "labels.csv", "terminology.csv"]
FIGURE_PATTERN = re.compile(r"^(series[_\-a-z0-9]*|fig(?:ure)?[a-z0-9_\-]*)\.svg$", re.I)


def discover(input_dir):
    files = [f for f in walk_files(input_dir) if os.path.isfile(f)]
    by_base = {}
    for p in files:
        by_base.setdefault(os.path.basename(p).lower(), []).append(p)

    style_path = None
    for nm in STYLE_NAMES:
        if by_base.get(nm):
            style_path = by_base[nm][0]
            break
    assets_map_path = None
    for nm in ASSET_MAP_NAMES:
        if by_base.get(nm):
            assets_map_path = by_base[nm][0]
            break
    terms_path = None
    for nm in TERM_NAMES:
        if by_base.get(nm):
            terms_path = by_base[nm][0]
            break

    svgs = [p for p in files if p.lower().endswith(".svg")]
    case_paths = [p for p in files if os.path.basename(p).lower() == "case.json"]
    return {
        "files": files,
        "style_path": style_path,
        "assets_map_path": assets_map_path,
        "terms_path": terms_path,
        "svgs": svgs,
        "case_path": case_paths[0] if case_paths else None,
    }


# ---------------------------------------------------------------------------
# style extraction (tolerant of many schemas)
# ---------------------------------------------------------------------------

def _first(d, *keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return None


def extract_style(style_obj):
    """Return dict: palette, font_family, text_color, stroke_width, dasharray,
    object_styles {role: {color/fill/stroke/font...}}, color_map {src->dst}, markers."""
    out = {
        "palette": None, "font_family": None, "text_color": None,
        "stroke_width": None, "dasharray": None, "object_styles": {},
        "color_map": {}, "markers": None, "background": None, "stroke_color": None,
    }
    if not isinstance(style_obj, dict):
        return out
    # unwrap single-key style wrappers: {"style": {...}}, {"rules": {...}}, {"theme": {...}}
    for _ in range(2):
        for wk in ("style", "rules", "theme", "requirements", "series_style", "visual"):
            v = style_obj.get(wk)
            if isinstance(v, dict) and any(k in v for k in
                    ("palette", "font", "fonts", "font_family", "colors",
                     "stroke_width", "color_map", "objects", "line")):
                style_obj = v
                break
    # palette: list of colors, or a NAMED dict {primary/secondary/accent/line/text/...}
    pal = _first(style_obj, "palette", "colors_palette", "color_palette", "palette_colors")
    if pal is None and isinstance(style_obj.get("colors"), list):
        pal = style_obj["colors"]
    if pal is None and isinstance(style_obj.get("colors"), dict):
        pal = style_obj["colors"].get("palette") or style_obj["colors"].get("series") \
            or style_obj["colors"].get("list")
    # named roles may also live inside a "colors" dict
    if isinstance(style_obj.get("colors"), dict):
        for key, attr in (("text", "text_color"), ("line", "stroke_color"),
                          ("background", "background")):
            if out[attr] is None and isinstance(style_obj["colors"].get(key), str):
                c = norm_color(style_obj["colors"][key])
                if c:
                    out[attr] = c
    if pal is not None:
        if isinstance(pal, dict):
            role_order = [k for k in ("primary", "secondary", "accent", "tertiary",
                                      "quaternary", "highlight") if k in pal]
            named = [norm_color(str(pal[k])) for k in role_order]
            out["palette"] = [c for c in named if c]
            for key, attr in (("text", "text_color"), ("line", "stroke_color"),
                              ("background", "background")):
                if key in pal and isinstance(pal[key], str):
                    c = norm_color(pal[key])
                    if c:
                        out[attr] = c
            # any remaining named entries that look like colors
            extra = [norm_color(str(v)) for k, v in pal.items()
                     if k not in role_order and k not in ("text", "line", "background")
                     and isinstance(v, str)]
            out["palette"] += [c for c in extra if c]
        elif isinstance(pal, str):
            pal = [x.strip() for x in pal.split(",")]
            out["palette"] = [c for c in (norm_color(x) for x in pal) if c]
        elif isinstance(pal, list):
            norm = [norm_color(str(c)) for c in pal]
            out["palette"] = [c for c in norm if c]
    # font
    fam = None
    font = style_obj.get("font")
    if isinstance(font, dict):
        fam = _first(font, "family", "name", "font_family")
        if fam is None and "size" in font:
            pass
        out["text_color"] = _first(font, "color", "fill", "text_color")
    fam = fam or _first(style_obj, "font_family", "font", "family", "text_font")
    if fam is None:
        fonts = style_obj.get("fonts")
        if isinstance(fonts, list) and fonts:
            fam = fonts[0]
            if isinstance(fam, dict):
                fam = fam.get("family") or fam.get("name")
    if fam is not None:
        out["font_family"] = str(fam).strip()
    out["text_color"] = norm_color(str(out["text_color"])) if out["text_color"] else _first(style_obj, "text_color")
    out["stroke_color"] = norm_color(str(out["stroke_color"])) if out["stroke_color"] else _first(style_obj, "stroke_color", "line_color")
    # stroke
    sw = _first(style_obj, "stroke_width", "line_width", "stroke-width", "outline_width")
    if sw is None:
        stroke = style_obj.get("stroke")
        if isinstance(stroke, dict):
            sw = _first(stroke, "width", "stroke_width")
    if sw is None:
        line = style_obj.get("line")
        if isinstance(line, dict):
            sw = _first(line, "stroke_width", "width")
            if out["stroke_color"] is None:
                out["stroke_color"] = norm_color(str(line.get("color"))) if line.get("color") else None
    if sw is not None:
        try:
            out["stroke_width"] = float(str(sw).replace("px", ""))
        except (TypeError, ValueError):
            out["stroke_width"] = None
    out["dasharray"] = _first(style_obj, "dasharray", "stroke_dasharray", "dash")
    if out["background"] is None:
        out["background"] = norm_color(str(style_obj.get("background"))) if style_obj.get("background") else None
    # color map
    cm = style_obj.get("color_map") or style_obj.get("colors_map") or style_obj.get("color_mapping")
    if isinstance(cm, dict):
        for k, v in cm.items():
            ks, vs = norm_color(str(k)), norm_color(str(v))
            if ks and vs:
                out["color_map"][ks] = vs
    # per-object styles
    objs = style_obj.get("objects") or style_obj.get("object_styles") or style_obj.get("roles")
    if isinstance(objs, dict):
        for role, spec in objs.items():
            entry = {}
            if isinstance(spec, dict):
                col = _first(spec, "color", "fill", "stroke", "colour")
                if col is not None:
                    entry["color"] = norm_color(str(col))
                f = _first(spec, "font", "font_family", "family")
                if f:
                    entry["font"] = str(f)
                w = _first(spec, "stroke_width", "line_width")
                if w is not None:
                    try:
                        entry["stroke_width"] = float(str(w).replace("px", ""))
                    except (TypeError, ValueError):
                        pass
                d = _first(spec, "dasharray", "dash")
                if d is not None:
                    entry["dasharray"] = str(d)
                icon = _first(spec, "icon", "asset", "style")
                if icon and isinstance(icon, str):
                    entry["icon_style"] = icon
            elif isinstance(spec, str):
                entry["color"] = norm_color(spec)
            if entry:
                out["object_styles"][str(role)] = entry
    out["markers"] = style_obj.get("markers") or style_obj.get("marker_style")
    return out


# ---------------------------------------------------------------------------
# role detection
# ---------------------------------------------------------------------------

ROLE_ATTRS = ("id", "class", "data-name", "data-role", "aria-label", "name", "inkscape:label")


def element_identity(el):
    ident = []
    for a in ROLE_ATTRS:
        v = el.get(a)
        if v:
            ident.append(str(v))
    txt = "".join(t.strip() for t in el.itertext())[:80]
    if txt:
        ident.append(txt)
    return ident


def role_match(el, role_tokens):
    """True if any identity string of the element contains any token of the role
    (case-insensitive). Tokens split on whitespace/underscore/hyphen."""
    tokens = set()
    for t in role_tokens:
        tokens.add(t)
        for sub in re.split(r"[\s_\-/]+", t):
            if sub:
                tokens.add(sub)
    hay = " | ".join(element_identity(el)).lower()
    return any(tok.lower() in hay for tok in tokens)


# ---------------------------------------------------------------------------
# palette machinery
# ---------------------------------------------------------------------------

FILL_STYLE_COLOR = re.compile(r"fill:\s*(#(?:[0-9a-fA-F]{3,8})|rgba?\([^)]*\)|[a-zA-Z]+)")


def is_light_bg(c):
    """True for near-white / light achromatic fills (panel backgrounds) that
    should be left alone rather than palette-mapped."""
    try:
        r, g, b = hex_to_rgb(c)
    except Exception:
        return False
    if abs(r - g) > 10 or abs(g - b) > 10:
        return False
    lum = (r + g + b) / (3 * 255.0)
    return lum > 0.82


def collect_usage(roots):
    """Counter of normalized colors used in fill/stroke attributes and style attributes."""
    from collections import Counter
    usage = Counter()

    def scan(el):
        for attr in ("fill", "stroke", "stop-color", "color"):
            v = el.get(attr)
            c = norm_color(v)
            if c and c != "#ffffff" and not is_light_bg(c):
                usage[c] += 1
        st = el.get("style")
        if st:
            for m in FILL_STYLE_COLOR.finditer(st):
                c = norm_color(m.group(1))
                if c and c != "#ffffff" and not is_light_bg(c):
                    usage[c] += 1
        for child in list(el):
            scan(child)

    for root in roots:
        scan(root)
    return usage


def build_mapping(usage, style):
    """usage: Counter of source colors in ONE figure (frequency rank decides the
    slot in the series palette, so parallel roles line up across figures).
    Returns dict src_color -> target_color covering every used color."""
    mapping = dict(style["color_map"])  # explicit wins
    palette = style["palette"]
    if not palette:
        return mapping
    # rank used colors by frequency desc
    ranked = [c for c, _ in usage.most_common()]
    # dark neutral (text ink) handling
    text_inks = [c for c in ranked if is_dark_neutral(c)]
    ranked = [c for c in ranked if not is_dark_neutral(c)]
    # assign first len(palette) ranked colors to palette in order
    for i, src in enumerate(ranked[:len(palette)]):
        if src not in mapping:
            mapping[src] = palette[i]
    # any remaining colors -> nearest palette color
    for src in ranked[len(palette):]:
        if src not in mapping:
            mapping[src] = min(palette, key=lambda p: color_distance(src, p))
    # text inks: map to explicit text color if provided; else keep
    if style["text_color"]:
        for ink in text_inks:
            mapping[ink] = style["text_color"]
    return mapping


def apply_palette(root, mapping):
    """Rewrite fill/stroke/stop-color attributes and inline style colors.
    Subtrees inserted from assets (data-asset) are left as provided."""
    changed = 0

    def remap(v):
        c = norm_color(v)
        if c and c in mapping:
            return mapping[c]
        return v

    def fix_style(st):
        def repl(m):
            c = norm_color(m.group(1))
            if c and c in mapping:
                return "fill:" + mapping[c]
            return m.group(0)
        return FILL_STYLE_COLOR.sub(repl, st)

    stack = [root]
    while stack:
        el = stack.pop()
        in_asset = bool(el.get("data-asset"))
        if in_asset:
            continue  # skip this subtree entirely
        for attr in ("fill", "stroke", "stop-color", "color"):
            if el.get(attr):
                nv = remap(el.get(attr))
                if nv != el.get(attr):
                    el.set(attr, nv)
                    changed += 1
        st = el.get("style")
        if st and "fill:" in st:
            nst = fix_style(st)
            if nst != st:
                el.set("style", nst)
                changed += 1
        stack.extend(list(el))
    return changed


# ---------------------------------------------------------------------------
# font / stroke / terms
# ---------------------------------------------------------------------------

def apply_font(root, family):
    changed = 0
    if not family:
        return 0
    for el in root.iter():
        if localname(el.tag) in ("text", "tspan", "textPath"):
            if el.get("font-family") != family:
                el.set("font-family", family)
                changed += 1
    return changed


SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "line", "polygon", "polyline"}


def apply_stroke(root, width, dasharray, object_styles, stroke_color=None):
    changed = 0
    for el in root.iter():
        tag = localname(el.tag)
        if tag not in SHAPE_TAGS:
            continue
        if el.get("stroke") is None:
            continue
        if stroke_color is not None and norm_color(el.get("stroke")) != stroke_color:
            el.set("stroke", stroke_color)
            changed += 1
        target_w = width
        target_d = dasharray
        for role, spec in object_styles.items():
            if role_match(el, [role]):
                if spec.get("stroke_width") is not None:
                    target_w = spec["stroke_width"]
                if spec.get("dasharray") is not None:
                    target_d = spec["dasharray"]
                break
        if target_w is not None:
            try:
                old = el.get("stroke-width")
                if old is None or abs(float(str(old).replace("px", "")) - target_w) > 1e-9:
                    if abs(target_w - round(target_w)) < 1e-9:
                        el.set("stroke-width", str(int(round(target_w))))
                    else:
                        el.set("stroke-width", str(target_w))
                    changed += 1
            except (TypeError, ValueError):
                pass
        if target_d is not None:
            el.set("stroke-dasharray", str(target_d))
            changed += 1
    return changed


ROLE_CLASS_ATTRS = ("class", "data-role", "data-name")


def role_tokens_of(el):
    toks = set()
    for a in ROLE_CLASS_ATTRS:
        v = el.get(a)
        if v:
            for t in re.split(r"[\s_\-/]+", str(v)):
                t = t.strip().lower()
                if t:
                    toks.add(t)
    return toks


def parent_map(root):
    return {c: p for p in root.iter() for c in list(p)}


def tokens_with_ancestors(el, pmap):
    """Role tokens of the element plus all its ancestors (class/data-role/data-name)."""
    toks = set()
    node = el
    while node is not None:
        toks |= role_tokens_of(node)
        node = pmap.get(node)
    return toks


def derive_role_colors(roots, ref_index):
    """role -> canonical fill color, using the reference figure as the style
    source. Only roles that appear in at least two figures are kept (instance
    ids do not qualify)."""
    from collections import Counter, defaultdict
    presence = defaultdict(set)
    color_votes = defaultdict(list)
    for fi, root in enumerate(roots):
        pmap = parent_map(root)
        for el in root.iter():
            if el.get("data-asset"):
                continue
            fill = norm_color(el.get("fill"))
            if fill and fill != "#ffffff" and not is_light_bg(fill) and not is_dark_neutral(fill):
                toks = tokens_with_ancestors(el, pmap)
                if not toks:
                    continue
                for t in toks:
                    presence[t].add(fi)
                    color_votes[t].append(fill)
    ref_colors = {}
    ref_root = roots[ref_index]
    pmap_ref = parent_map(ref_root)
    for el in ref_root.iter():
        fill = norm_color(el.get("fill"))
        if fill and fill != "#ffffff" and not is_light_bg(fill) and not is_dark_neutral(fill):
            for tok in tokens_with_ancestors(el, pmap_ref):
                ref_colors.setdefault(tok, Counter())
                ref_colors[tok][fill] += 1
    out = {}
    for tok, figs in presence.items():
        if len(figs) < 2:
            continue
        if tok in ref_colors and ref_colors[tok]:
            cnt = ref_colors[tok]
            canonical, votes = cnt.most_common(1)[0]
            total = sum(cnt.values())
            if votes / max(total, 1) < 0.6:
                continue  # role is shared by differently colored objects: skip
        else:
            cnt = Counter(color_votes[tok])
            canonical, votes = cnt.most_common(1)[0]
            if votes / max(sum(cnt.values()), 1) < 0.6:
                continue
        out[tok] = canonical
    return out


def apply_role_colors(root, role_colors):
    """Set canonical fill for elements whose own or ancestors' role tokens
    match a role with a series-wide color."""
    changed = 0
    if not role_colors:
        return 0
    pmap = parent_map(root)
    for el in root.iter():
        tag = localname(el.tag)
        if tag in ("text", "tspan", "textPath", "g"):
            continue
        node = el
        in_asset = False
        while node is not None:
            if node.get("data-asset"):
                in_asset = True
                break
            node = pmap.get(node)
        if in_asset:
            continue
        toks = tokens_with_ancestors(el, pmap)
        if not toks:
            continue
        hits = [t for t in sorted(toks) if t in role_colors]
        if hits:
            target = role_colors[hits[0]]
            if el.get("fill") and norm_color(el.get("fill")) != target:
                el.set("fill", target)
                changed += 1
    return changed


def apply_object_styles(root, object_styles):
    changed = 0
    pmap = parent_map(root)
    for role, spec in object_styles.items():
        for el in root.iter():
            node = el
            in_asset = False
            while node is not None:
                if node.get("data-asset"):
                    in_asset = True
                    break
                node = pmap.get(node)
            if in_asset:
                continue
            if not role_match(el, [role]):
                continue
            if spec.get("color"):
                tag = localname(el.tag)
                if el.get("fill") and tag not in ("text", "tspan"):
                    el.set("fill", spec["color"])
                    changed += 1
                elif el.get("stroke"):
                    el.set("stroke", spec["color"])
                    changed += 1
            if spec.get("font") and localname(el.tag) in ("text", "tspan", "textPath"):
                el.set("font-family", spec["font"])
                changed += 1
    return changed


def apply_terms(root, term_map):
    changed = 0
    for el in root.iter():
        if localname(el.tag) not in ("text", "tspan", "textPath", "a", "title"):
            continue
        t = el.text
        if not t or not t.strip():
            continue
        stripped = t.strip()
        new = stripped
        if stripped in term_map:
            new = term_map[stripped]
        else:
            # whole-word replacement within longer strings
            for k, v in term_map.items():
                pattern = r"(?<![A-Za-z0-9\u4e00-\u9fff])" + re.escape(k) + r"(?![A-Za-z0-9\u4e00-\u9fff])"
                new = re.sub(pattern, v, new)
        if new != stripped:
            lead = t[: len(t) - len(t.lstrip())]
            trail = t[len(t.rstrip()):]
            el.text = lead + new + trail
            changed += 1
    return changed


# ---------------------------------------------------------------------------
# asset substitution
# ---------------------------------------------------------------------------

def _entry_from_dict(item):
    return {"object": item.get("object") or item.get("name") or item.get("target") or item.get("replace"),
            "asset": (item.get("asset") or item.get("file") or item.get("svg")
                      or item.get("source") or item.get("icon")),
            "target": item.get("target") or item.get("selector"),
            "count": item.get("count") or item.get("occurrences"),
            "match": item.get("match") or item.get("by") or item.get("style_key"),
            "figures": item.get("figures") or item.get("apply_to")}


def _entry_from_pair(obj, val):
    e = {"object": obj}
    if isinstance(val, str):
        e["asset"] = val
    elif isinstance(val, list) and val and isinstance(val[0], str):
        e["asset"] = val[0]  # first asset for this object
    elif isinstance(val, dict):
        e.update({"asset": val.get("asset") or val.get("file") or val.get("svg")
                  or val.get("source") or val.get("icon"),
                  "target": val.get("target"),
                  "count": val.get("count"),
                  "match": val.get("match") or val.get("style_key"),
                  "figures": val.get("figures") or val.get("apply_to") or val.get("figure")})
    return e


def asset_entries(assets_map_obj):
    """Return list of entries: {object, asset, target, count, match, figures}."""
    entries = []
    if isinstance(assets_map_obj, list):
        for item in assets_map_obj:
            if isinstance(item, dict):
                e = _entry_from_dict(item)
                if e["asset"]:
                    entries.append(e)
        return entries
    if not isinstance(assets_map_obj, dict):
        return entries

    # wrappers: "assets" / "objects" / "mapping" / "replace" / "replacements"
    inner = None
    for key in ("mapping", "assets", "objects", "replace", "replacements"):
        v = assets_map_obj.get(key)
        if isinstance(v, (dict, list)):
            inner = v
            break
    if inner is None:
        inner = {k: v for k, v in assets_map_obj.items()
                 if k not in ("schema_version", "description", "notes", "__error__")}
        if not inner:
            return entries

    if isinstance(inner, list):
        for item in inner:
            if isinstance(item, dict):
                e = _entry_from_dict(item)
                if e["asset"]:
                    entries.append(e)
    else:
        for obj, val in inner.items():
            e = _entry_from_pair(obj, val)
            if e.get("asset"):
                entries.append(e)
    return entries


def element_bbox(el):
    """Approximate bounding box from numeric attributes of the element and descendants."""
    xs, ys = [], []

    def visit(node):
        x = node.get("x")
        y = node.get("y")
        w = node.get("width")
        h = node.get("height")
        cx = node.get("cx")
        cy = node.get("cy")
        r = node.get("r")
        try:
            if x is not None:
                xs.append(float(x))
            if y is not None:
                ys.append(float(y))
            if w is not None and x is not None:
                xs.append(float(x) + float(w))
                ys.append(float(y) + float(h))
            if cx is not None and r is not None:
                xs.append(float(cx) - float(r)); xs.append(float(cx) + float(r))
                ys.append(float(cy) - float(r)); ys.append(float(cy) + float(r))
            elif cx is not None and cy is not None:
                xs.append(float(cx)); ys.append(float(cy))
        except (TypeError, ValueError):
            pass
        for child in list(node):
            visit(child)

    visit(el)
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _strip_text_children(node):
    """Remove all text-like descendants from a copied element (in place)."""
    for el in list(node.iter()):
        if localname(el.tag) in ("text", "tspan", "textPath"):
            parent = None
            for p in node.iter():
                if el in list(p):
                    parent = p
                    break
            if parent is not None:
                parent.remove(el)


def find_targets(root, entry):
    """Find groups/shapes that represent the object. Returns list of elements."""
    obj_tokens = [str(entry["object"])]
    if entry.get("match"):
        obj_tokens.append(str(entry["match"]))
    targets = []
    for el in root.iter():
        tag = localname(el.tag)
        if tag not in ("g", "symbol", "path", "rect", "circle", "ellipse", "use", "image"):
            continue
        if role_match(el, obj_tokens):
            targets.append(el)
    # filter: prefer elements that are containers (g) or have labels; dedupe nested
    containers = [t for t in targets if localname(t.tag) in ("g", "symbol")]
    if containers:
        # keep outermost containers: remove those whose ancestor is also a target
        outer = []
        for t in containers:
            parent = None
            for p in root.iter():
                if t in list(p):
                    parent = p
                    break
            if parent is None or parent not in containers:
                outer.append(t)
        return outer
    return targets


def substitute_asset(root, entry, asset_root, mapping):
    """Replace the rendering of each target with the asset content, fitted into
    the original bounding box. Returns number of substitutions."""
    targets = find_targets(root, entry)
    if not targets:
        return 0
    asset_children = list(asset_root)
    if not asset_children:
        return 0
    count_limit = None
    if entry.get("count") is not None:
        try:
            count_limit = int(entry["count"])
        except (TypeError, ValueError):
            count_limit = None
    done = 0
    for t in targets:
        if count_limit is not None and done >= count_limit:
            break
        tbbox = element_bbox(t)
        abbox = element_bbox(asset_root)
        # preserve the target's own text labels: they are scientific content.
        # (term normalization has already run, so these carry the canonical wording.)
        original_texts = []
        for el in t.iter():
            if localname(el.tag) in ("text", "tspan", "textPath"):
                original_texts.append(copy.deepcopy(el))
        # clear existing children of the target
        for child in list(t):
            t.remove(child)
        wrapper = ET.Element("{%s}g" % SVG_NS)
        for a in ("id", "class", "data-name", "data-role", "aria-label"):
            if t.get(a):
                wrapper.set(a, t.get(a))
        wrapper.set("data-asset", str(entry["asset"]))
        # copy asset content; drop the asset's own text labels when the target
        # already carried labels, to avoid duplicated/foreign labels
        for child in asset_children:
            copied = copy.deepcopy(child)
            if original_texts:
                _strip_text_children(copied)
            wrapper.append(copied)
        # re-attach the preserved labels after the asset content
        for ot in original_texts:
            wrapper.append(ot)
        # fit: compute scale + translate from bboxes
        if tbbox is not None and abbox is not None:
            tw, th = tbbox[2] - tbbox[0], tbbox[3] - tbbox[1]
            aw, ah = abbox[2] - abbox[0], abbox[3] - abbox[1]
            if aw > 0 and ah > 0 and tw > 0 and th > 0:
                s = min(tw / aw, th / ah)
                tx = tbbox[0] - abbox[0] * s
                ty = tbbox[1] - abbox[1] * s
                wrapper.set("transform", "translate(%g %g) scale(%g)" % (tx, ty, s))
        else:
            # keep position attributes of the target on the wrapper
            for attr in ("x", "y", "cx", "cy"):
                if t.get(attr):
                    wrapper.set(attr, t.get(attr))
        # apply series palette to inserted asset content
        # NOTE: palette/object rules deliberately skip data-asset subtrees
        # (素材用对 > 换色), so this is a no-op; kept for clarity.
        # replace target in tree
        parent = None
        for p in root.iter():
            if t in list(p):
                parent = p
                break
        if parent is not None:
            idx = list(parent).index(t)
            parent.remove(t)
            parent.insert(idx, wrapper)
        done += 1
    return done


# ---------------------------------------------------------------------------
# figure processing
# ---------------------------------------------------------------------------

def load_svg(path):
    try:
        tree = ET.parse(path)
    except ET.ParseError:
        # try removing XML declaration issues
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            content = re.sub(r"^\s*<\?xml[^?]*\?>\s*", "", content)
            tree = ET.parse(io.StringIO(content))
        except Exception:
            raise
    root = tree.getroot()
    for k, v in list(root.attrib.items()):
        if k.startswith("xmlns:") and v != SVG_NS:
            ET.register_namespace(k.split(":", 1)[1], v)
    return tree


def serialize_svg(tree):
    body = ET.tostring(tree.getroot(), encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"


def fingerprint(root):
    texts = []
    counts = {}
    for el in root.iter():
        tag = localname(el.tag)
        counts[tag] = counts.get(tag, 0) + 1
        if tag in ("text", "tspan", "textPath") and el.text and el.text.strip():
            texts.append(el.text.strip())
    return {"element_counts": counts, "texts": texts}


def _entry_applies(entry, figure_basename):
    """Honor per-figure constraints of an asset entry ('figures'/'apply_to')."""
    figs = entry.get("figures")
    if not figs:
        return True
    if isinstance(figs, str):
        figs = [figs]
    wanted = {os.path.basename(str(f)).lower() for f in figs}
    return figure_basename.lower() in wanted


def process_figure(path, style, term_map, asset_ops, role_colors):
    tree = load_svg(path)
    root = tree.getroot()
    before = fingerprint(root)
    ops = {
        "terms": 0, "font": 0, "stroke": 0, "palette": 0,
        "object_styles": 0, "role_colors": 0, "assets": {},
    }
    figure_basename = os.path.basename(path)
    applied_asset_ops = [op for op in asset_ops if _entry_applies(op[0], figure_basename)]
    # figure-local color mapping: frequency rank inside THIS figure decides
    # the slot in the series palette, so parallel roles line up across figures
    mapping = build_mapping(collect_usage([root]), style)
    ops["terms"] = apply_terms(root, term_map)
    ops["font"] = apply_font(root, style["font_family"])
    ops["stroke"] = apply_stroke(root, style["stroke_width"], style["dasharray"],
                                 style["object_styles"], style["stroke_color"])
    ops["palette"] = apply_palette(root, mapping)
    ops["object_styles"] = apply_object_styles(root, style["object_styles"])
    ops["role_colors"] = apply_role_colors(root, role_colors)
    for entry, asset_root in applied_asset_ops:
        n = substitute_asset(root, entry, asset_root, mapping)
        ops["assets"][entry["asset"]] = n
    # second pass: unify style attributes of the inserted asset content too
    # (font, stroke width, palette, per-object rules) -- idempotent for the
    # rest of the tree
    ops["font"] += apply_font(root, style["font_family"])
    ops["stroke"] += apply_stroke(root, style["stroke_width"], style["dasharray"],
                                  style["object_styles"], style["stroke_color"])
    ops["palette"] += apply_palette(root, mapping)
    ops["object_styles"] += apply_object_styles(root, style["object_styles"])
    ops["role_colors"] += apply_role_colors(root, role_colors)
    after = fingerprint(root)
    return tree, before, after, ops


def main():
    ap = argparse.ArgumentParser(description="Series figure style unification")
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--style", default=None)
    ap.add_argument("--assets-map", default=None)
    ap.add_argument("--terms", default=None)
    ap.add_argument("--figures", default=None, help="comma separated basenames or paths, in order")
    ap.add_argument("--reference", default=None)
    ap.add_argument("--names", default=None, help="comma separated output basenames, same order as figures")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    inp = os.path.abspath(args.input_dir)
    out = os.path.abspath(args.output_dir)
    os.makedirs(out, exist_ok=True)
    work = args.work_dir or out
    os.makedirs(work, exist_ok=True)

    disc = discover(inp)
    style_path = args.style or disc["style_path"]
    assets_map_path = args.assets_map or disc["assets_map_path"]
    terms_path = args.terms or disc["terms_path"]

    # case.json may carry figures / style / object specs / the contract itself
    case_obj = {}
    if disc["case_path"]:
        try:
            case_obj = read_json(disc["case_path"])
        except Exception:
            case_obj = {}
    case_id = case_obj.get("case_id") or case_obj.get("id")

    style_obj = {}
    if style_path and os.path.isfile(style_path):
        try:
            style_obj = read_json(style_path)
        except Exception as e:
            style_obj = {"__error__": str(e)}
    if not isinstance(style_obj, dict) or not style_obj:
        sr = case_obj.get("style_requirements") or case_obj.get("style")
        if isinstance(sr, dict):
            style_obj = sr
    style = extract_style(style_obj)

    assets_map_obj = {}
    if assets_map_path and os.path.isfile(assets_map_path):
        try:
            assets_map_obj = read_json(assets_map_path)
        except Exception as e:
            assets_map_obj = {"__error__": str(e)}
    if not assets_map_obj:
        spec = case_obj.get("objects_spec") or case_obj.get("objects") or case_obj.get("assets_map")
        if isinstance(spec, dict):
            assets_map_obj = spec
    entries = asset_entries(assets_map_obj)

    term_map = {}
    if terms_path and os.path.isfile(terms_path):
        term_map = read_csv_dict(terms_path)

    # resolve asset svgs (exact basename first, then fuzzy substring match)
    asset_files = {}
    svg_bases = {os.path.basename(f).lower(): f for f in disc["svgs"]}
    for e in entries:
        a = e["asset"]
        if a.lower().endswith(".svg"):
            b = os.path.basename(a).lower()
            if b in svg_bases:
                asset_files[a] = svg_bases[b]
            else:
                stem = os.path.splitext(b)[0]
                cands = [p for base, p in svg_bases.items()
                         if stem in base or base in stem]
                if len(cands) == 1:
                    asset_files[a] = cands[0]

    asset_roots = {}
    for e in entries:
        a = e["asset"]
        if a in asset_files:
            try:
                asset_roots[a] = load_svg(asset_files[a]).getroot()
            except Exception:
                asset_roots[a] = None

    # figure list
    figure_paths = []
    case_figure_names = []
    if case_obj.get("figures"):
        for item in case_obj["figures"]:
            if isinstance(item, str):
                case_figure_names.append(item)
            elif isinstance(item, dict):
                nm = item.get("path") or item.get("name") or item.get("id")
                if nm:
                    case_figure_names.append(nm)
    if args.figures:
        for name in args.figures.split(","):
            name = name.strip()
            if not name:
                continue
            if os.path.isabs(name) and os.path.isfile(name):
                figure_paths.append(name)
            else:
                cand = [f for f in disc["svgs"] if os.path.basename(f).lower() == os.path.basename(name).lower()]
                if cand:
                    figure_paths.append(cand[0])
    elif case_figure_names:
        for name in case_figure_names:
            cand = [f for f in disc["svgs"] if os.path.basename(f).lower() == os.path.basename(str(name)).lower()]
            if cand:
                figure_paths.append(cand[0])
    if not figure_paths:
        asset_bases = set(os.path.basename(p).lower() for p in asset_files.values())
        figure_paths = sorted(
            [f for f in disc["svgs"] if os.path.basename(f).lower() not in asset_bases],
            key=lambda p: os.path.basename(p).lower(),
        )

    if not figure_paths:
        msg = "no figure SVGs found under %s" % inp
        print(json.dumps({"ok": False, "error": msg}))
        sys.exit(2)

    # reference figure for style derivation
    ref_path = None
    if args.reference:
        cand = [f for f in figure_paths if os.path.basename(f).lower() == args.reference.lower()]
        if cand:
            ref_path = cand[0]
    if ref_path is None:
        ref_path = figure_paths[0]

    # derive style from reference when style.json is absent/incomplete
    derived = {}
    if not style["palette"] or not style["font_family"] or style["stroke_width"] is None:
        try:
            ref_tree = load_svg(ref_path)
            ref_root = ref_tree.getroot()
            if not style["palette"]:
                usage = collect_usage([ref_root])
                ranked_semantic = [c for c, _ in usage.most_common(12)
                                   if not is_dark_neutral(c) and not is_light_bg(c)]
                derived["palette"] = ranked_semantic[:8]
                style["palette"] = derived["palette"]
            if not style["font_family"]:
                fams = []
                for el in ref_root.iter():
                    if localname(el.tag) in ("text", "tspan"):
                        f = el.get("font-family")
                        if f:
                            fams.append(f)
                if fams:
                    from collections import Counter
                    fam = Counter(fams).most_common(1)[0][0]
                    style["font_family"] = fam
                    derived["font_family"] = fam
            if not style["text_color"]:
                # unify the text ink across the series to the reference's ink
                from collections import Counter
                inks = Counter()
                for el in ref_root.iter():
                    for attr in ("fill", "stroke"):
                        c = norm_color(el.get(attr))
                        if c and is_dark_neutral(c):
                            inks[c] += 1
                if inks:
                    style["text_color"] = inks.most_common(1)[0][0]
                    derived["text_color"] = style["text_color"]
            if style["stroke_width"] is None:
                widths = []
                for el in ref_root.iter():
                    if localname(el.tag) in SHAPE_TAGS and el.get("stroke-width"):
                        try:
                            widths.append(float(str(el.get("stroke-width")).replace("px", "")))
                        except ValueError:
                            pass
                if widths:
                    from collections import Counter
                    w = float(Counter(widths).most_common(1)[0][0])
                    style["stroke_width"] = int(w) if abs(w - round(w)) < 1e-9 else w
                    derived["stroke_width"] = style["stroke_width"]
        except Exception as e:
            derived["__error__"] = str(e)

    # preload all figure roots: needed for cross-figure role->color alignment
    all_roots = []
    ref_index = 0
    for i, p in enumerate(figure_paths):
        if p == ref_path:
            ref_index = i
        try:
            all_roots.append(load_svg(p).getroot())
        except Exception:
            all_roots.append(None)
    role_colors = derive_role_colors([r for r in all_roots if r is not None], ref_index)
    # canonical role colors are source colors; map them through the reference
    # figure's palette mapping so role colors land on series palette colors
    ref_root_obj = all_roots[ref_index]
    ref_mapping = build_mapping(collect_usage([ref_root_obj]), style) if ref_root_obj is not None else {}
    if ref_mapping:
        role_colors = {tok: ref_mapping.get(c, c) for tok, c in role_colors.items()}

    names = None
    if args.names:
        names = [n.strip() for n in args.names.split(",") if n.strip()]

    results = []
    failures = []
    for i, path in enumerate(figure_paths):
        base = os.path.basename(path)
        out_name = names[i] if names and i < len(names) else base
        try:
            tree, before, after, ops = process_figure(
                path, style, term_map,
                [(e, asset_roots[e["asset"]]) for e in entries if e["asset"] in asset_roots and asset_roots[e["asset"]] is not None],
                role_colors,
            )
            out_path = os.path.join(out, out_name)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(serialize_svg(tree))
            results.append({
                "input": base,
                "output": out_name,
                "path": out_path,
                "ops": ops,
                "before": before,
                "after": after,
                "status": "ok",
            })
        except Exception as e:
            failures.append({"input": base, "error": str(e)})
            results.append({"input": base, "status": "failed", "error": str(e)})

    # style_config.json (reusable)
    ref_mapping = {}
    try:
        ref_mapping = build_mapping(collect_usage([load_svg(ref_path).getroot()]), style)
    except Exception:
        pass
    style_config = {
        "schema_version": "series-style-config/1",
        "case_id": case_id,
        "fonts": {"family": style["font_family"]},
        "palette": style["palette"],
        "text_color": style["text_color"],
        "stroke": {"width": style["stroke_width"], "dasharray": style["dasharray"],
                   "color": style["stroke_color"]},
        "object_styles": style["object_styles"],
        "color_map": ref_mapping,
        "role_colors": role_colors,
        "markers": style["markers"],
        "background": style["background"],
        "derived_from_reference": derived,
        "source_files": {"style": os.path.basename(style_path) if style_path else None,
                         "reference_figure": os.path.basename(ref_path)},
        "applied_figures": [r["output"] for r in results if r["status"] == "ok"],
    }
    with open(os.path.join(out, "style_config.json"), "w", encoding="utf-8") as f:
        json.dump(style_config, f, ensure_ascii=False, indent=2)

    asset_mapping = {
        "schema_version": "series-asset-mapping/1",
        "case_id": case_id,
        "mapping": [
            {"object": e["object"], "asset": e["asset"],
             "applied_counts": {r["input"]: r["ops"]["assets"].get(e["asset"], 0)
                                for r in results if r["status"] == "ok"}
             } for e in entries
        ],
        "source_file": os.path.basename(assets_map_path) if assets_map_path else None,
    }
    with open(os.path.join(out, "asset_mapping.json"), "w", encoding="utf-8") as f:
        json.dump(asset_mapping, f, ensure_ascii=False, indent=2)

    term_mapping = {"schema_version": "series-term-mapping/1", "case_id": case_id,
                    "mapping": term_map,
                    "source_file": os.path.basename(terms_path) if terms_path else None}
    with open(os.path.join(out, "term_mapping.json"), "w", encoding="utf-8") as f:
        json.dump(term_mapping, f, ensure_ascii=False, indent=2)

    # change_log.json: per-figure records of what was changed and with what rule
    change_log = {
        "schema_version": "series-change-log/1",
        "case_id": case_id,
        "changes": [
            {"figure": r["input"], "output": r["output"], "operations": r["ops"],
             "element_counts_before": r["before"]["element_counts"],
             "element_counts_after": r["after"]["element_counts"],
             "status": r["status"], "error": r.get("error")}
            for r in results
        ],
    }
    with open(os.path.join(out, "change_log.json"), "w", encoding="utf-8") as f:
        json.dump(change_log, f, ensure_ascii=False, indent=2)

    # content_model.json: the preserved-content inventory per figure
    content_model = {
        "schema_version": "series-content-model/1",
        "case_id": case_id,
        "figures": [
            {"figure": r["input"], "element_counts": r["before"]["element_counts"],
             "texts": r["before"]["texts"], "status": r["status"]}
            for r in results
        ],
    }
    with open(os.path.join(out, "content_model.json"), "w", encoding="utf-8") as f:
        json.dump(content_model, f, ensure_ascii=False, indent=2)

    summary = {
        "ok": len(failures) == 0,
        "case_id": case_id,
        "figures": results,
        "failures": failures,
        "style": {"palette": style["palette"], "font_family": style["font_family"],
                  "stroke_width": style["stroke_width"], "text_color": style["text_color"],
                  "stroke_color": style["stroke_color"],
                  "object_styles": style["object_styles"]},
        "assets": [{"object": e["object"], "asset": e["asset"],
                    "resolved": e["asset"] in asset_files} for e in entries],
        "terms_applied": len(term_map),
        "outputs": sorted(os.listdir(out)),
    }
    with open(os.path.join(work, "unify_run.log"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        for r in results:
            print("%s -> %s [%s]" % (r["input"], r["output"], r["status"]))
        if failures:
            for fl in failures:
                print("FAILED %s: %s" % (fl["input"], fl["error"]))
    sys.exit(0 if len(failures) == 0 else 3)


if __name__ == "__main__":
    main()
