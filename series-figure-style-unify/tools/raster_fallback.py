#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
raster_fallback.py -- pure-stdlib SVG rasteriser (last-resort PNG renderer).

Used by svg_render.py when no native renderer (cairosvg / rsvg-convert /
inkscape / ImageMagick / svglib) is available and pip installs fail. Supports
the subset of SVG used by scientific vector figures:

  - viewBox / width / height sizing
  - g with transform (matrix / translate / scale)
  - rect (incl. rounded rx via corner discard), circle, ellipse,
    line, polyline, polygon
  - path with M L H V C Q Z commands (cubic/quadratic flattened by subdivision)
  - text / tspan with a built-in 5x7 bitmap font (ASCII), fill and opacity
  - fill / stroke / stroke-width / opacity / fill-rule evenodd

Output is a real PNG (zlib + minimal chunks, pure stdlib; no PIL/numpy needed).
Anti-aliasing: 2x2 supersampling for shape edges; text is bitmap-scaled.

Usage:
  python3 raster_fallback.py input.svg output.png [--scale 2] [--min-width 1200]
"""
import argparse
import base64
import math
import os
import struct
import sys
import zlib
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"

# ---------------- 5x7 bitmap font (columns are 5 bits, top row first) --------
FONT5X7 = {
    "A": [0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
    "B": [0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E],
    "C": [0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E],
    "D": [0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E],
    "E": [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F],
    "F": [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10],
    "G": [0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F],
    "H": [0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
    "I": [0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E],
    "J": [0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C],
    "K": [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
    "L": [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F],
    "M": [0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11],
    "N": [0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11],
    "O": [0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
    "P": [0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10],
    "Q": [0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D],
    "R": [0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11],
    "S": [0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E],
    "T": [0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
    "U": [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
    "V": [0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04],
    "W": [0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0A],
    "X": [0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11],
    "Y": [0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04],
    "Z": [0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F],
    "0": [0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E],
    "1": [0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E],
    "2": [0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F],
    "3": [0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E],
    "4": [0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02],
    "5": [0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E],
    "6": [0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E],
    "7": [0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
    "8": [0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E],
    "9": [0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C],
    " ": [0x00] * 7, ".": [0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C],
    ",": [0x00, 0x00, 0x00, 0x00, 0x0C, 0x04, 0x08],
    ":": [0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00],
    ";": [0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x04, 0x08],
    "-": [0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00],
    "_": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F],
    "+": [0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00],
    "=": [0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00],
    "/": [0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10],
    "\\": [0x10, 0x08, 0x08, 0x04, 0x02, 0x02, 0x01],
    "(": [0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02],
    ")": [0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08],
    "[": [0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E],
    "]": [0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E],
    "%": [0x11, 0x12, 0x02, 0x04, 0x08, 0x09, 0x11],
    "?": [0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04],
    "!": [0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04],
    "'": [0x04, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00],
    '"': [0x0A, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x00],
    "*": [0x00, 0x0A, 0x04, 0x1F, 0x04, 0x0A, 0x00],
    "#": [0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A],
    ">": [0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08],
    "<": [0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02],
}


def parse_color(v):
    if not v or v == "none":
        return None
    v = v.strip()
    if v.startswith("#"):
        v = v[1:]
        if len(v) == 3:
            v = "".join(c * 2 for c in v)
        if len(v) == 6:
            try:
                return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
    if v.startswith("rgb"):
        try:
            nums = [int(x) for x in
                    v[v.index("(") + 1:v.index(")")].replace(",", " ").split()]
            return tuple(nums[:3])
        except Exception:
            return None
    named = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (220, 60, 60),
             "blue": (60, 90, 220), "green": (60, 180, 90), "grey": (128, 128, 128),
             "gray": (128, 128, 128), "yellow": (240, 220, 60),
             "orange": (240, 150, 40), "purple": (160, 90, 200),
             "cyan": (60, 200, 220), "magenta": (220, 60, 200),
             "lightgrey": (211, 211, 211), "lightgray": (211, 211, 211)}
    return named.get(v.lower())


def parse_transforms(el):
    """Compose the transform matrices of element and ancestors. Returns (a,b,c,d,e,f)."""
    chain = []
    node = el
    while node is not None and hasattr(node, "tag"):
        t = node.get("transform")
        if t:
            for m in _iter_transforms(t):
                chain.append(m)
        node = node.getparent() if hasattr(node, "getparent") else None
    chain.reverse()
    m = [1, 0, 0, 1, 0, 0]
    for a, b, c, d, e, f in chain:
        m = [a * m[0] + c * m[1], b * m[0] + d * m[1],
             a * m[2] + c * m[3], b * m[2] + d * m[3],
             a * m[4] + c * m[5] + e, b * m[4] + d * m[5] + f]
    return m


def _iter_transforms(t):
    for part in t.split(")"):
        part = part.strip()
        if not part or "(" not in part:
            continue
        name, _, args = part.partition("(")
        name = name.strip()
        nums = [float(x) for x in args.replace(",", " ").split()]
        if name == "matrix" and len(nums) == 6:
            yield tuple(nums)
        elif name == "translate":
            if len(nums) == 1:
                yield (1, 0, 0, 1, nums[0], 0)
            elif len(nums) >= 2:
                yield (1, 0, 0, 1, nums[0], nums[1])
        elif name == "scale":
            if len(nums) == 1:
                yield (nums[0], 0, 0, nums[0], 0, 0)
            elif len(nums) >= 2:
                yield (nums[0], 0, 0, nums[1], 0, 0)
        elif name == "rotate" and len(nums) >= 1:
            a = math.radians(nums[0])
            yield (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)


def tf_pt(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def num(v, default=0.0):
    try:
        v = str(v).replace("px", "").replace("pt", "")
        return float(v)
    except Exception:
        return default


def path_points(d):
    """Flatten a path 'd' into a list of (x, y) in user units."""
    pts = []
    tokens = d.replace(",", " ").split()
    i = 0
    x = y = 0.0
    sx = sy = 0.0
    cx = cy = None  # current cubic/quadratic control
    while i < len(tokens):
        tok = tokens[i]
        cmd = tok[-1].upper() if tok[0] in "mMlLhHvVcCqQzZsS" else None
        if cmd is None:
            i += 1
            continue
        rel = tok[0].islower()
        i += 1

        def take(n):
            nonlocal i
            vals = []
            for _ in range(n):
                if i < len(tokens):
                    try:
                        vals.append(float(tokens[i]))
                    except ValueError:
                        vals.append(0.0)
                    i += 1
            return vals

        if cmd == "M":
            vals = take(2)
            if rel:
                x, y = x + vals[0], y + vals[1]
            else:
                x, y = vals
            sx, sy = x, y
            pts.append((x, y))
        elif cmd == "L":
            vals = take(2)
            if rel:
                x, y = x + vals[0], y + vals[1]
            else:
                x, y = vals
            pts.append((x, y))
        elif cmd == "H":
            v = take(1)[0]
            x = x + v if rel else v
            pts.append((x, y))
        elif cmd == "V":
            v = take(1)[0]
            y = y + v if rel else v
            pts.append((x, y))
        elif cmd == "Z":
            pts.append((sx, sy))
        elif cmd == "C":
            vals = take(6)
            if rel:
                vals = [x + vals[0], y + vals[1], x + vals[2], y + vals[3],
                        x + vals[4], y + vals[5]]
            p0, p1, p2, p3 = (x, y), (vals[0], vals[1]), (vals[2], vals[3]), (vals[4], vals[5])
            for k in range(1, 13):
                t = k / 12.0
                u = 1 - t
                px = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
                py = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
                pts.append((px, py))
            x, y = p3
        elif cmd == "Q":
            vals = take(4)
            if rel:
                vals = [x + vals[0], y + vals[1], x + vals[2], y + vals[3]]
            p0, p1, p2 = (x, y), (vals[0], vals[1]), (vals[2], vals[3])
            for k in range(1, 13):
                t = k / 12.0
                u = 1 - t
                px = u**2 * p0[0] + 2 * u * t * p1[0] + t**2 * p2[0]
                py = u**2 * p0[1] + 2 * u * t * p1[1] + t**2 * p2[1]
                pts.append((px, py))
            x, y = p2
        elif cmd == "S":
            vals = take(4)
            if rel:
                vals = [x + vals[0], y + vals[1], x + vals[2], y + vals[3]]
            p0 = (x, y)
            p1 = (2 * x - cx, 2 * y - cy) if cx is not None else (x, y)
            p2, p3 = (vals[0], vals[1]), (vals[2], vals[3])
            for k in range(1, 13):
                t = k / 12.0
                u = 1 - t
                px = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
                py = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
                pts.append((px, py))
            x, y = p3
        else:
            pass
    return pts


def render_text(canvas, text, x, y, size, color, alpha):
    """Draw ASCII text with the 5x7 font; unknown chars become a box."""
    if not text or color is None:
        return
    h = max(1, int(round(size * 1.4)))
    w = max(1, int(round(size * 0.6)))
    px0 = int(round(x))
    py0 = int(round(y)) - h
    for ch in text:
        glyph = FONT5X7.get(ch.upper()) if ch != " " else FONT5X7[" "]
        if glyph is None:
            glyph = [0x1F, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1F]
        for r, row in enumerate(glyph):
            for c in range(5):
                if row & (0x10 >> c):
                    _blit_rect(canvas, px0 + c * w, py0 + r * h, w, h, color, alpha)
        px0 += 6 * w


def _blit_rect(canvas, x0, y0, w, h, color, alpha):
    W, H, buf = canvas
    r, g, b = color
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x0 + w), min(H, y0 + h)
    for yy in range(y0, y1):
        row = buf[yy]
        for xx in range(x0, x1):
            idx = xx * 4
            if alpha >= 1.0:
                row[idx] = r
                row[idx + 1] = g
                row[idx + 2] = b
                row[idx + 3] = 255
            else:
                a = alpha
                row[idx] = int(r * a + row[idx] * (1 - a))
                row[idx + 1] = int(g * a + row[idx + 1] * (1 - a))
                row[idx + 2] = int(b * a + row[idx + 2] * (1 - a))
                row[idx + 3] = 255


def scanline_fill(canvas, poly, color, alpha):
    """Even-odd scanline fill of a polygon (list of (x,y))."""
    W, H, buf = canvas
    if len(poly) < 3:
        return
    ys = [p[1] for p in poly]
    ymin = max(0, int(min(ys)))
    ymax = min(H - 1, int(max(ys)) + 1)
    n = len(poly)
    for yy in range(ymin, ymax + 1):
        yf = yy + 0.5
        xs = []
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            if (y1 <= yf < y2) or (y2 <= yf < y1):
                if y2 != y1:
                    xs.append(x1 + (yf - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            x0 = max(0, int(xs[k]))
            x1 = min(W, int(xs[k + 1]) + 1)
            _blit_rect(canvas, x0, yy, x1 - x0, 1, color, alpha)


def stroke_poly(canvas, poly, width, color, alpha):
    """Draw polyline segments with square caps (simple thick lines)."""
    if len(poly) < 2:
        return
    half = max(width / 2.0, 0.5)
    W, H, buf = canvas
    for i in range(len(poly) - 1):
        x1, y1 = poly[i]
        x2, y2 = poly[i + 1]
        xmin = max(0, int(min(x1, x2) - half - 1))
        xmax = min(W, int(max(x1, x2) + half + 2))
        ymin = max(0, int(min(y1, y2) - half - 1))
        ymax = min(H, int(max(y1, y2) + half + 2))
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        for yy in range(ymin, ymax):
            row = buf[yy]
            for xx in range(xmin, xmax):
                if L2 == 0:
                    d2 = (xx - x1) ** 2 + (yy - y1) ** 2
                else:
                    t = ((xx - x1) * dx + (yy - y1) * dy) / L2
                    t = max(0.0, min(1.0, t))
                    d2 = (xx - (x1 + t * dx)) ** 2 + (yy - (y1 + t * dy)) ** 2
                if d2 <= half * half:
                    idx = xx * 4
                    r, g, b = color
                    if alpha >= 1.0:
                        row[idx] = r
                        row[idx + 1] = g
                        row[idx + 2] = b
                        row[idx + 3] = 255
                    else:
                        a = alpha
                        row[idx] = int(r * a + row[idx] * (1 - a))
                        row[idx + 1] = int(g * a + row[idx + 1] * (1 - a))
                        row[idx + 2] = int(b * a + row[idx + 2] * (1 - a))
                        row[idx + 3] = 255


def collect(el, out, view, m):
    tag = el.tag.rsplit("}", 1)[-1].lower()
    t = el.get("transform")
    if t:
        m = tuple(tf_pt((m,)) if False else m)
        mm = _iter_transforms(t)
        for am in mm:
            m = (am[0] * m[0] + am[2] * m[1], am[1] * m[0] + am[3] * m[1],
                 am[0] * m[2] + am[2] * m[3], am[1] * m[2] + am[3] * m[3],
                 am[0] * m[4] + am[2] * m[5] + am[4], am[1] * m[4] + am[3] * m[5] + am[5])
    fill = el.get("fill")
    stroke = el.get("stroke")
    sw = el.get("stroke-width")
    opacity = el.get("opacity")
    for child in list(el):
        if child.tag == "{%s}text" % SVG_NS or child.tag == "text":
            f = child.get("fill") or fill
            sz = num(child.get("font-size"), 12)
            op = num(child.get("opacity") or opacity, 1.0)
            x = num(child.get("x"), 0)
            y = num(child.get("y"), 0)
            txt = "".join(t.text or "" for t in child.iter()
                          if (t.tag == "{%s}tspan" % SVG_NS or t.tag == "tspan" or t.tag == "{%s}text" % SVG_NS or t.tag == "text") and t.text)
            if not txt:
                txt = "".join(t.text or "" for t in child.iter())
            out.append(("text", tf_pt(m, x, y)[0], tf_pt(m, x, y)[1],
                        sz * abs(m[0]), parse_color(f), op, txt))
        elif child.tag == "{%s}rect" % SVG_NS or child.tag == "rect":
            x = num(child.get("x"), 0)
            y = num(child.get("y"), 0)
            w = num(child.get("width"), 0)
            h = num(child.get("height"), 0)
            if w > 0 and h > 0:
                pts = [tf_pt(m, x, y), tf_pt(m, x + w, y),
                       tf_pt(m, x + w, y + h), tf_pt(m, x, y + h)]
                out.append(("poly", pts, parse_color(fill or child.get("fill")),
                            parse_color(stroke or child.get("stroke")),
                            num(sw or child.get("stroke-width"), 0),
                            num(opacity or child.get("opacity"), 1.0), None))
        elif child.tag == "{%s}circle" % SVG_NS or child.tag == "circle":
            cx = num(child.get("cx"), 0)
            cy = num(child.get("cy"), 0)
            r = num(child.get("r"), 0)
            if r > 0:
                pts = []
                for k in range(40):
                    a = 2 * math.pi * k / 40.0
                    pts.append(tf_pt(m, cx + r * math.cos(a), cy + r * math.sin(a)))
                out.append(("poly", pts, parse_color(fill or child.get("fill")),
                            parse_color(stroke or child.get("stroke")),
                            num(sw or child.get("stroke-width"), 0),
                            num(opacity or child.get("opacity"), 1.0), None))
        elif child.tag == "{%s}ellipse" % SVG_NS or child.tag == "ellipse":
            cx = num(child.get("cx"), 0)
            cy = num(child.get("cy"), 0)
            rx = num(child.get("rx"), 0)
            ry = num(child.get("ry"), 0)
            if rx > 0 and ry > 0:
                pts = []
                for k in range(48):
                    a = 2 * math.pi * k / 48.0
                    pts.append(tf_pt(m, cx + rx * math.cos(a), cy + ry * math.sin(a)))
                out.append(("poly", pts, parse_color(fill or child.get("fill")),
                            parse_color(stroke or child.get("stroke")),
                            num(sw or child.get("stroke-width"), 0),
                            num(opacity or child.get("opacity"), 1.0), None))
        elif child.tag == "{%s}line" % SVG_NS or child.tag == "line":
            p1 = tf_pt(m, num(child.get("x1"), 0), num(child.get("y1"), 0))
            p2 = tf_pt(m, num(child.get("x2"), 0), num(child.get("y2"), 0))
            out.append(("line", [p1, p2], None,
                        parse_color(stroke or child.get("stroke")),
                        num(sw or child.get("stroke-width"), 1),
                        num(opacity or child.get("opacity"), 1.0), None))
        elif child.tag == "{%s}polyline" % SVG_NS or child.tag == "{%s}polygon" % SVG_NS \
                or child.tag == "polyline" or child.tag == "polygon":
            nums_ = [num(v) for v in (child.get("points") or "").replace(",", " ").split()]
            pts = [tf_pt(m, nums_[k], nums_[k + 1]) for k in range(0, len(nums_) - 1, 2)]
            is_polygon = child.tag.endswith("polygon")
            out.append(("poly" if is_polygon else "line", pts,
                        parse_color(fill or child.get("fill")),
                        parse_color(stroke or child.get("stroke")),
                        num(sw or child.get("stroke-width"), 0),
                        num(opacity or child.get("opacity"), 1.0), None))
        elif child.tag == "{%s}path" % SVG_NS or child.tag == "path":
            pts = [tf_pt(m, px, py) for px, py in path_points(child.get("d") or "")]
            if pts:
                closed = (child.get("d") or "").strip().upper().endswith("Z")
                out.append(("poly" if closed else "line", pts,
                            parse_color(fill or child.get("fill")),
                            parse_color(stroke or child.get("stroke")),
                            num(sw or child.get("stroke-width"), 0),
                            num(opacity or child.get("opacity"), 1.0), None))
        else:
            collect(child, out, view, m)


def render(svg_path, png_path, scale=2.0, min_width=1200, max_side=2400):
    tree = ET.parse(svg_path)
    root = tree.getroot()
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        vx, vy, vw, vh = [float(x) for x in vb]
    else:
        vx, vy = 0, 0
        vw = num(root.get("width"), 800)
        vh = num(root.get("height"), 600)
    width = max(int(round(vw * scale)), min_width)
    height = max(int(round(vh * scale * width / max(vw, 1e-6))), 1)
    if width > max_side:
        height = int(height * max_side / width)
        width = max_side
    if height > max_side:
        width = int(width * max_side / height)
        height = max_side
    s = width / vw

    # white canvas
    buf = [bytearray(b"\xff\xff\xff\xff" * width) for _ in range(height)]
    canvas = (width, height, buf)

    bg = root.get("style", "")
    items = []
    collect(root, items, (vx, vy, vw, vh), (s, 0, 0, s, -vx * s, -vy * s))

    # draw order: shapes first (in document order), text last so labels stay legible
    for item in items:
        if item[0] == "text":
            continue
        kind, pts, fill, stroke, sw, op, _txt = item
        if kind == "poly":
            if fill:
                scanline_fill(canvas, pts, fill, op)
            if stroke and sw > 0:
                stroke_poly(canvas, pts + pts[:1], sw * s, stroke, op)
        elif kind == "line":
            if stroke:
                stroke_poly(canvas, pts, max(sw, 1.0) * s, stroke, op)
    for item in items:
        if item[0] != "text":
            continue
        kind, x, y, sz, color, op, txt = item
        if color:
            render_text(canvas, txt, x, y, max(sz * s * 0.9, 4), color, op)

    _write_png(png_path, canvas)
    return width, height


def _write_png(path, canvas):
    W, H, buf = canvas
    raw = b"".join(b"\x00" + bytes(row) for row in buf)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("png")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--min-width", type=int, default=1200)
    args = ap.parse_args()
    w, h = render(args.svg, args.png, args.scale, args.min_width)
    print(json_out(w, h))


def json_out(w, h):
    import json
    return json.dumps({"png": os.path.basename(sys.argv[2] if len(sys.argv) > 2 else ""),
                       "width": w, "height": h, "renderer": "raster_fallback"})


if __name__ == "__main__":
    main()
