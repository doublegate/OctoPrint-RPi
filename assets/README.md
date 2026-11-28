# Assets

Sources for every graphic in the README and on the documentation site. Generated outputs live
in `docs/assets/` (one copy, shared by both) and are rebuilt by `scripts/build-graphics.py`.

## Palette and type

| Role | Color | Use |
|---|---|---|
| Graphite ground | `#0E1419` | backgrounds, dark theme |
| Circuit-board green | `#1F9D63` (light-mode text `#136F45`) | primary, links, the chip |
| Hot-nozzle amber | `#FF8C1A` (light-mode text `#B45309`) | accent, the hot end, filament |
| Steel | `#C9D4DE` | metal parts, secondary text on dark |

Site fonts: Inter (text) and JetBrains Mono (code). Image text: Fira Sans.

## Provenance

| File | Made with | Notes |
|---|---|---|
| `logo/octoprint-rpi-mark.svg` | hand-written SVG | the mark: a hot end above a chip, joined by a filament drop. Transparent; every icon size is rendered from it |
| `source/banner-art.png` | Antigravity CLI (`agy`), image tool (Nano Banana 2), 2026-11-28 | 16:9 hero art; the banners and social preview crop it and add the title |
| `source/logo-art.png` | same | concept art for the mark; the SVG is the authoritative logo |
| `source/cloud-independence.png` | same | illustration for the cloud-independence spec |
| `source/desktop-control.png` | same | illustration for the desktop-apps spec |
| `source/prompts.txt` | | the exact prompt used for the four images |

The generated art contains no text, logos or brand marks: the boards and printers are generic.
OctoPrint, Raspberry Pi and AnkerMake logos are their owners' trademarks and are not used.

## Rebuild

```sh
python3 scripts/build-graphics.py          # icons, banners, social preview, illustrations, diagrams, charts
python3 scripts/build-graphics.py --check  # CI: every expected output exists
```

Requires Pillow, matplotlib, `rsvg-convert`, Graphviz and the Fira Sans font.
