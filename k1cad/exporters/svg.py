"""SVG writer.

Every domain produces an SVG preview, because an agent writing geometry blind
is exactly how a part comes out mirrored. The SVG is the cheap, dependency-free
way for a human to look at what the agent just built.
"""

from __future__ import annotations

import html


class SvgCanvas:
    """CAD coordinates (Y up, millimetres) to SVG pixels (Y down)."""

    def __init__(self, xmin, ymin, xmax, ymax, margin=8.0, scale=4.0, background=None):
        self.xmin = float(xmin)
        self.ymin = float(ymin)
        self.xmax = float(xmax)
        self.ymax = float(ymax)
        self.margin = float(margin)
        self.scale = float(scale)
        self.background = background
        self.parts = []
        self.width = (self.xmax - self.xmin + 2 * self.margin) * self.scale
        self.height = (self.ymax - self.ymin + 2 * self.margin) * self.scale

    def pt(self, x, y):
        px = (float(x) - self.xmin + self.margin) * self.scale
        py = (self.ymax - float(y) + self.margin) * self.scale
        return round(px, 3), round(py, 3)

    def raw_pt(self, px, py):
        return round(float(px), 3), round(float(py), 3)

    # -- primitives --------------------------------------------------------
    def line(self, a, b, color="#111111", width=0.35, dash=None):
        p1 = self.pt(*a)
        p2 = self.pt(*b)
        extra = ' stroke-dasharray="%s"' % dash if dash else ""
        self.parts.append(
            '<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%s"%s/>'
            % (p1[0], p1[1], p2[0], p2[1], color, width, extra)
        )

    def polyline(self, points, color="#111111", width=0.35, closed=False, fill="none"):
        pts = " ".join("%s,%s" % self.pt(x, y) for (x, y) in points)
        tag = "polygon" if closed else "polyline"
        self.parts.append(
            '<%s points="%s" fill="%s" stroke="%s" stroke-width="%s"/>'
            % (tag, pts, fill, color, width)
        )

    def circle(self, c, r, color="#111111", width=0.35, fill="none"):
        p = self.pt(*c)
        rr = float(r) * self.scale
        self.parts.append(
            '<circle cx="%s" cy="%s" r="%s" fill="%s" stroke="%s" stroke-width="%s"/>'
            % (p[0], p[1], round(rr, 3), fill, color, width)
        )

    def arc(self, c, r, start, end, color="#111111", width=0.35):
        import math
        s = math.radians(float(start))
        e = math.radians(float(end))
        x0 = c[0] + r * math.cos(s)
        y0 = c[1] + r * math.sin(s)
        x1 = c[0] + r * math.cos(e)
        y1 = c[1] + r * math.sin(e)
        p0 = self.pt(x0, y0)
        p1 = self.pt(x1, y1)
        sweep = 360.0 - ((float(end) - float(start)) % 360.0)
        span = (float(end) - float(start)) % 360.0 or 360.0
        large = 1 if span > 180 else 0
        rr = float(r) * self.scale
        self.parts.append(
            '<path d="M %s %s A %s %s 0 %i 0 %s %s" fill="none" stroke="%s" stroke-width="%s"/>'
            % (p0[0], p0[1], round(rr, 3), round(rr, 3), large, p1[0], p1[1], color, width)
        )

    def rect(self, c, w, h, color="#111111", width=0.35, fill="none"):
        # c is the lower-left corner in CAD space, SVG grows downwards
        p = self.pt(c[0], c[1] + float(h))
        pw = float(w) * self.scale
        ph = float(h) * self.scale
        self.parts.append(
            '<rect x="%s" y="%s" width="%s" height="%s" fill="%s" stroke="%s" stroke-width="%s"/>'
            % (p[0], p[1], round(pw, 3), round(ph, 3), fill, color, width)
        )

    def text(self, at, s, height=2.5, color="#111111", rotation=0, anchor="start"):
        p = self.pt(*at)
        size = max(1.0, float(height) * self.scale * 1.15)
        transform = ""
        if rotation:
            transform = ' transform="rotate(%s %s %s)"' % (-float(rotation), p[0], p[1])
        self.parts.append(
            '<text x="%s" y="%s" font-family="Consolas, Menlo, monospace" font-size="%s"'
            ' fill="%s" text-anchor="%s"%s>%s</text>'
            % (p[0], p[1], round(size, 3), color, anchor, transform, html.escape(str(s)))
        )

    def raw(self, markup):
        self.parts.append(markup)

    def render(self):
        bg = ""
        if self.background:
            bg = '<rect x="0" y="0" width="%s" height="%s" fill="%s"/>' % (
                round(self.width, 3), round(self.height, 3), self.background)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" '
            'viewBox="0 0 %s %s">\n%s\n%s\n</svg>\n'
            % (round(self.width, 3), round(self.height, 3),
               round(self.width, 3), round(self.height, 3), bg, "\n".join(self.parts))
        )

    def save(self, path):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.render())
        return path
