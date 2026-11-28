#!/usr/bin/env python3
"""Build every generated graphic for the README and the documentation site.

Run from the repository root:

    python3 scripts/build-graphics.py            # (re)build everything
    python3 scripts/build-graphics.py --check    # exit 1 if any output is missing

Sources (tracked):
    assets/logo/octoprint-rpi-mark.svg      hand-drawn mark (transparent)
    assets/source/*.png                     agy (Nano Banana 2) source art, see assets/README.md
    docs/diagrams/*.dot                     Graphviz sources
    to-dos/data/findings.tsv                finding list (severity per viewpoint)
    to-dos/traceability.md                  finding -> target release (generated)

Outputs (tracked, under docs/assets/ so the README and the site share one copy):
    branding/   icon ladder, favicons, banners, social preview
    illustrations/  web-sized illustrations
    diagrams/   SVG renders of the Graphviz sources
    charts/     SVG charts

Needs: Pillow, matplotlib, rsvg-convert, Graphviz `dot`, and the Fira Sans font (any Fira Sans
install; falls back to DejaVu Sans).
"""

from __future__ import annotations

import argparse
import collections
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets"
OUT = ROOT / "docs" / "assets"

GRAPHITE = "#0E1419"
GREEN = "#1F9D63"
GREEN_BRIGHT = "#2BC27E"
AMBER = "#FF8C1A"
STEEL = "#C9D4DE"
MUTED = "#8A98A8"

ICON_SIZES = (16, 32, 48, 64, 128, 180, 192, 256, 512, 1024)
BANNERS = ((900, 300), (1500, 500))
TITLE = "OctoPrint-RPi"
TAGLINE = "Run ankerctl on a Raspberry Pi: deploy, harden, extend"


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def font(size: int, bold: bool = False):
    """Fira Sans at the given pixel size (SemiBold for titles), via fontconfig."""
    from PIL import ImageFont

    pattern = "Fira Sans:style=SemiBold" if bold else "Fira Sans:style=Regular"
    path = subprocess.run(
        ["fc-match", "-f", "%{file}", pattern],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def build_icons() -> list[Path]:
    out = OUT / "branding"
    out.mkdir(parents=True, exist_ok=True)
    svg = SRC / "logo" / "octoprint-rpi-mark.svg"
    made = []
    for size in ICON_SIZES:
        target = out / f"octoprint-rpi-mark-{size}.png"
        run(
            [
                "rsvg-convert",
                "-w",
                str(size),
                "-h",
                str(size),
                str(svg),
                "-o",
                str(target),
            ]
        )
        made.append(target)
    shutil.copyfile(out / "octoprint-rpi-mark-32.png", out / "favicon-32.png")
    shutil.copyfile(out / "octoprint-rpi-mark-180.png", out / "apple-touch-icon.png")
    shutil.copyfile(svg, out / "octoprint-rpi-mark.svg")
    from PIL import Image

    Image.open(out / "octoprint-rpi-mark-256.png").save(
        out / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)]
    )
    return [
        *made,
        out / "favicon-32.png",
        out / "apple-touch-icon.png",
        out / "favicon.ico",
    ]


def crop_to(img, width: int, height: int, focus_x: float = 0.5):
    """Scale to cover width x height, then crop, keeping focus_x (0..1) horizontally."""
    scale = max(width / img.width, height / img.height)
    resized = img.resize((round(img.width * scale), round(img.height * scale)))
    left = round((resized.width - width) * focus_x)
    top = round((resized.height - height) / 2)
    return resized.crop((left, top, left + width, top + height))


def shade_left(canvas, fraction: float = 0.62):
    """Darken the left part of the art with a graphite gradient so the title stays legible."""
    from PIL import Image

    width, height = canvas.size
    span = round(width * fraction)
    # linear_gradient runs 0 (top) to 255 (bottom); rotated -90 it is opaque at the left edge
    # and fades to nothing at the right edge of the span, so there is no seam.
    alpha = Image.linear_gradient("L").rotate(-90, expand=True).resize((span, height))
    alpha = alpha.point(lambda v: int(v * 0.92))
    canvas.paste(Image.new("RGB", (span, height), GRAPHITE), (0, 0), alpha)
    return canvas


def draw_title(canvas, x: int, y: int, height: int) -> None:
    from PIL import Image, ImageDraw

    shade_left(canvas)
    draw = ImageDraw.Draw(canvas)
    mark = Image.open(OUT / "branding" / "octoprint-rpi-mark-256.png").convert("RGBA")
    mark_px = round(height * 0.34)
    mark = mark.resize((mark_px, mark_px))
    canvas.paste(mark, (x, y - mark_px - round(height * 0.04)), mark)
    title_font = font(round(height * 0.16), bold=True)
    draw.text((x, y), TITLE, font=title_font, fill="#FFFFFF")
    tag_font = font(round(height * 0.052))
    title_h = title_font.getbbox(TITLE)[3]
    draw.text(
        (x, y + title_h + round(height * 0.05)), TAGLINE, font=tag_font, fill=STEEL
    )
    bar_y = y + title_h + round(height * 0.03)
    draw.rectangle(
        (x, bar_y, x + round(height * 0.9), bar_y + max(2, height // 160)), fill=AMBER
    )


def build_banners() -> list[Path]:
    from PIL import Image

    art = Image.open(SRC / "source" / "banner-art.png").convert("RGB")
    made = []
    for width, height in BANNERS:
        canvas = crop_to(art, width, height, focus_x=1.0)
        draw_title(canvas, round(width * 0.045), round(height * 0.52), height)
        target = OUT / "branding" / f"banner-{width}x{height}.png"
        canvas.save(target, optimize=True)
        made.append(target)
    social = crop_to(art, 1280, 640, focus_x=1.0)
    draw_title(social, 70, 360, 640)
    target = OUT / "branding" / "social-preview-1280x640.png"
    social.save(target, optimize=True)
    made.append(target)
    return made


def build_illustrations() -> list[Path]:
    from PIL import Image

    out = OUT / "illustrations"
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for name in ("cloud-independence", "desktop-control"):
        img = Image.open(SRC / "source" / f"{name}.png").convert("RGB")
        img.thumbnail((1200, 1200))
        target = out / f"{name}.webp"
        img.save(target, quality=86, method=6)
        made.append(target)
    return made


def build_diagrams() -> list[Path]:
    out = OUT / "diagrams"
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for dot in sorted((ROOT / "docs" / "diagrams").glob("*.dot")):
        target = out / f"{dot.stem}.svg"
        run(["dot", "-Tsvg", str(dot), "-o", str(target)])
        made.append(target)
    return made


def _style_axes(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED)
    ax.yaxis.label.set_color(MUTED)
    ax.xaxis.label.set_color(MUTED)
    ax.title.set_color(MUTED)


def build_charts() -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.family"] = ["Fira Sans", "DejaVu Sans"]
    plt.rcParams["svg.fonttype"] = "none"
    out = OUT / "charts"
    out.mkdir(parents=True, exist_ok=True)
    rows = [
        line.rstrip("\n").split("\t")
        for line in (ROOT / "to-dos" / "data" / "findings.tsv")
        .read_text()
        .splitlines(True)
        if not line.startswith("#")
    ]
    made = []

    # 1. Findings per viewpoint, stacked by severity.
    viewpoints = ["ARCH", "BUG", "SEC", "PERF", "QUAL", "OPS"]
    labels = [
        "Architecture",
        "Correctness",
        "Security",
        "Performance",
        "Quality",
        "Operations",
    ]
    severities = ["Critical", "High", "Medium", "Low", "Info"]
    colors = ["#D7263D", AMBER, "#E8C547", GREEN, MUTED]
    counts = {v: collections.Counter() for v in viewpoints}
    for row in rows:
        prefix = row[0].split("-")[0]
        if prefix in counts:
            counts[prefix][row[2]] += 1
    fig, ax = plt.subplots(figsize=(8, 3.6))
    bottom = [0] * len(viewpoints)
    for severity, color in zip(severities, colors):
        values = [counts[v][severity] for v in viewpoints]
        ax.barh(labels, values, left=bottom, color=color, label=severity, height=0.62)
        bottom = [b + v for b, v in zip(bottom, values)]
    for y, total in enumerate(bottom):
        ax.text(total + 0.3, y, str(total), va="center", color=MUTED, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("Findings (after adversarial calibration)")
    ax.legend(
        ncol=5,
        frameon=False,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
        labelcolor=MUTED,
    )
    _style_axes(ax)
    fig.tight_layout()
    target = out / "findings-by-viewpoint.svg"
    fig.savefig(target, transparent=True)
    plt.close(fig)
    made.append(target)

    # 2. Findings per target release (the first release that closes each finding).
    release_of: dict[str, str] = {}
    for line in (ROOT / "to-dos" / "traceability.md").read_text().splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) > 6 and re.fullmatch(r"[A-Z]+-\d+", cells[1] or "") and cells[5]:
            release_of[cells[1]] = cells[5].split(",")[0].strip()
    order = sorted(
        set(release_of.values()),
        key=lambda r: [int(p) for p in r.lstrip("v").split(".")],
    )
    per_release = collections.Counter(release_of.values())
    fig, ax = plt.subplots(figsize=(9, 3.4))
    bar_colors = [AMBER if r.startswith("v1") else GREEN for r in order]
    ax.bar(order, [per_release[r] for r in order], color=bar_colors, width=0.66)
    for x, r in enumerate(order):
        ax.text(
            x,
            per_release[r] + 0.4,
            str(per_release[r]),
            ha="center",
            color=MUTED,
            fontsize=9,
        )
    ax.set_ylabel("Findings closed")
    ax.tick_params(axis="x", rotation=45)
    _style_axes(ax)
    fig.tight_layout()
    target = out / "findings-by-release.svg"
    fig.savefig(target, transparent=True)
    plt.close(fig)
    made.append(target)
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="only verify outputs exist"
    )
    args = parser.parse_args()
    expected = [
        *(OUT / "branding" / f"octoprint-rpi-mark-{s}.png" for s in ICON_SIZES),
        *(OUT / "branding" / f"banner-{w}x{h}.png" for w, h in BANNERS),
        OUT / "branding" / "social-preview-1280x640.png",
        OUT / "branding" / "favicon-32.png",
        OUT / "charts" / "findings-by-viewpoint.svg",
        OUT / "charts" / "findings-by-release.svg",
    ]
    if args.check:
        missing = [p for p in expected if not p.exists()]
        for p in missing:
            print("missing:", p.relative_to(ROOT), file=sys.stderr)
        return 1 if missing else 0
    made = [
        *build_icons(),
        *build_banners(),
        *build_illustrations(),
        *build_diagrams(),
        *build_charts(),
    ]
    for path in made:
        print(path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
