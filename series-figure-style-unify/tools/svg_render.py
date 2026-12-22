#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
svg_render.py -- render processed SVGs to PNG previews using the best renderer
available in the runtime. Tries, in order:

  1. python cairosvg module
  2. rsvg-convert executable
  3. inkscape executable
  4. ImageMagick (magick / convert)
  5. svglib + reportlab (pip-installed on demand if network allows)
  6. pip install cairosvg once, then retry (1)

If none works, reports renderer:null and instructs the caller (see SKILL.md)
to rasterize with the platform image tool using the SVG as reference.

Usage:
  python3 svg_render.py --output-dir /app/output [--scale 2] [--min-width 1600] [--json]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def svg_size(path):
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        w = root.get("width")
        h = root.get("height")
        vb = root.get("viewBox")
        if vb:
            parts = vb.replace(",", " ").split()
            if len(parts) == 4:
                return float(parts[2]), float(parts[3])
        if w and h:
            def num(v):
                v = v.replace("px", "").replace("pt", "")
                return float(v)
            return num(w), num(h)
    except Exception:
        pass
    return 800.0, 600.0


def try_cairosvg(svg, png, width, height):
    try:
        import cairosvg  # noqa
        cairosvg.svg2png(url=svg, write_to=png, output_width=width,
                         output_height=height, background_color="white")
        return True
    except Exception:
        return False


def run_cmd(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


def try_rsvg(svg, png, width, height):
    exe = shutil.which("rsvg-convert")
    if not exe:
        return False
    return run_cmd([exe, "-w", str(width), "-h", str(height), "-b", "white",
                    "-o", png, svg])


def try_inkscape(svg, png, width, height):
    exe = shutil.which("inkscape")
    if not exe:
        return False
    return run_cmd([exe, "--export-type=png", "--export-background=white",
                    "--export-width=%d" % width, "--export-height=%d" % height,
                    "--export-filename=%s" % png, svg], timeout=300)


def try_imagemagick(svg, png, width, height):
    exe = shutil.which("magick") or shutil.which("convert")
    if not exe:
        return False
    density = max(96, int(width / (svg_size(svg)[0]) * 72))
    return run_cmd([exe, "-background", "white", "-density", str(density),
                    svg, "-resize", "%dx%d" % (width, height), png], timeout=300)


def try_svglib(svg, png):
    try:
        from svglib.svglib import svg2rlg  # noqa
        from reportlab.graphics import renderPM  # noqa
        drawing = svg2rlg(svg)
        renderPM.drawToFile(drawing, png, fmt="PNG", bg=0xFFFFFF)
        return True
    except Exception:
        return False


def try_raster_fallback(svg, png, width, height):
    """Pure-stdlib rasteriser: always available, guaranteed last resort."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, here)
        import raster_fallback as rf  # noqa
        scale = max(width / max(svg_size(svg)[0], 1e-6), 1.0)
        rf.render(svg, png, scale=scale, min_width=width, max_side=2800)
        return True
    except Exception:
        return False


def pip_install(pkg):
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", pkg],
                           capture_output=True, timeout=240)
        return r.returncode == 0
    except Exception:
        return False


def render_one(svg, png, scale, min_width):
    w, h = svg_size(svg)
    width = max(int(round(w * scale)), min_width)
    height = max(int(round(h * scale * width / max(w, 1e-6))), 1)
    methods = [
        ("cairosvg", lambda: try_cairosvg(svg, png, width, height)),
        ("rsvg-convert", lambda: try_rsvg(svg, png, width, height)),
        ("inkscape", lambda: try_inkscape(svg, png, width, height)),
        ("imagemagick", lambda: try_imagemagick(svg, png, width, height)),
        ("svglib", lambda: try_svglib(svg, png)),
        ("raster_fallback", lambda: try_raster_fallback(svg, png, width, height)),
    ]
    for name, fn in methods:
        try:
            if fn() and os.path.isfile(png) and os.path.getsize(png) > 0:
                return name
        except Exception:
            continue
    # last resort: try to install cairosvg once
    if pip_install("cairosvg"):
        try:
            if try_cairosvg(svg, png, width, height) and os.path.getsize(png) > 0:
                return "cairosvg(pip)"
        except Exception:
            pass
    if pip_install("svglib reportlab"):
        try:
            if try_svglib(svg, png) and os.path.getsize(png) > 0:
                return "svglib(pip)"
        except Exception:
            pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--min-width", type=int, default=1600)
    ap.add_argument("--pairs", default=None,
                    help='JSON {"png_name": "svg_name"} render named pairs '
                         'into exact contract filenames')
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    out = os.path.abspath(args.output_dir)
    report = {"rendered": {}, "failed": [], "renderer": None}

    if args.pairs:
        pairs = {}
        try:
            pairs = json.loads(args.pairs)
        except Exception:
            pass
        for png, svg in pairs.items():
            src = os.path.join(out, svg)
            dst = os.path.join(out, png)
            if not os.path.isfile(src):
                src = os.path.join(out, os.path.basename(svg))
            d = os.path.dirname(dst)
            if d and not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            if not os.path.isfile(src):
                report["failed"].append("%s (missing %s)" % (png, svg))
                continue
            method = render_one(src, dst, args.scale, args.min_width)
            if method:
                report["rendered"][png] = {"png": png, "renderer": method}
                report["renderer"] = method
            else:
                report["failed"].append(png)
    else:
        svgs = sorted([f for f in os.listdir(out) if f.lower().endswith(".svg")])
        for svg in svgs:
            png = os.path.splitext(svg)[0] + ".png"
            method = render_one(os.path.join(out, svg), os.path.join(out, png),
                                args.scale, args.min_width)
            if method:
                report["rendered"][svg] = {"png": png, "renderer": method}
                report["renderer"] = method
            else:
                report["failed"].append(svg)

    with open(os.path.join(out, "render_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for svg, info in report["rendered"].items():
            print("%s -> %s [%s]" % (svg, info["png"], info["renderer"]))
        for svg in report["failed"]:
            print("NO RENDERER for %s" % svg)
    sys.exit(0 if not report["failed"] else 1)


if __name__ == "__main__":
    main()
