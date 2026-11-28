#!/usr/bin/env bash
# fetch-ref-docs.sh -- clone the upstream reference material this project develops against into
# ref-docs/external/ (git-ignored: third-party content under its own licenses, re-fetchable).
#
# Usage (from the repository root):
#   scripts/fetch-ref-docs.sh            # clone missing sources, refresh existing ones
#   scripts/fetch-ref-docs.sh --list     # print the source list and exit
#
# Every clone is shallow (--depth 1) and blob-filtered; large repositories use a sparse checkout
# of only the paths listed. ref-docs/external/SOURCES.md records the commit fetched for each.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/ref-docs/external"

# name | repository URL | branch ("-" = default) | sparse paths ("-" = whole repository) | why
SOURCES=(
  "ankerctl-upstream-django1982|https://github.com/Django1982/ankermake-m5-protocol.git|-|-|Upstream of the fork: compare fixes, file issues and advisories against it"
  "ankerctl-original-ankermgmt|https://github.com/Ankermgmt/ankermake-m5-protocol.git|-|-|Original project: protocol specification, libflagship history, the wifi-signal branch lives here"
  "ankerctl-bigminer|https://github.com/bigminer/ankermake-m5-protocol.git|-|documentation examples offline|Local-broker stack, printer findings, PPPP capture decoder (phases 3, 8, 19)"
  "octoprint|https://github.com/OctoPrint/OctoPrint.git|-|docs/api docs/bundledplugins docs/configuration|OctoPrint REST API reference for the compatibility layer (phase 9)"
  "moonraker|https://github.com/Arksine/moonraker.git|-|docs|Moonraker web API and JSON-RPC reference (phase 22)"
  "orcaslicer-octoprint-client|https://github.com/SoftFever/OrcaSlicer.git|-|src/slic3r/Utils|How OrcaSlicer talks to OctoPrint hosts (OctoPrint.cpp, PrintHost)"
  "caddy-website|https://github.com/caddyserver/website.git|-|src/docs/markdown|Caddyfile directives, basic_auth, log filters, reverse_proxy, request matchers"
  "raspberrypi-documentation|https://github.com/raspberrypi/documentation.git|-|documentation/asciidoc/computers/config_txt documentation/asciidoc/computers/configuration documentation/asciidoc/computers/os documentation/asciidoc/computers/raspberry-pi|Pi 3B hardware, cmdline.txt/config.txt, OS upgrades (bookworm to trixie)"
  "mosquitto|https://github.com/eclipse-mosquitto/mosquitto.git|-|man|mosquitto.conf reference for the local broker (phase 8)"
  "zensical-docs|https://github.com/zensical/docs.git|-|-|Documentation-site generator used for this repository's GitHub Pages site"
  "antigravity-pr-review-template|file://$HOME/Code/Local_Only-Projects/antigravity-pr-review|-|/README.md /agy-review.md.example|Local template of the agy PR reviewer installed here (setup, security model)"
)

if [[ "${1:-}" == "--list" ]]; then
  printf '%s\n' "${SOURCES[@]}" | awk -F'|' '{printf "%-34s %s\n", $1, $2}'
  exit 0
fi

mkdir -p "$DEST"
index="$DEST/SOURCES.md"
{
  echo "# External reference sources"
  echo
  echo "Fetched by \`scripts/fetch-ref-docs.sh\` on $(date -u +%Y-%m-%d). Git-ignored: third-party"
  echo "content under each project's own license. Re-run the script to refresh."
  echo
  echo "| Name | Repository | Commit | Paths | Why |"
  echo "|---|---|---|---|---|"
} > "$index.tmp"

status=0
for entry in "${SOURCES[@]}"; do
  IFS='|' read -r name url branch paths why <<< "$entry"
  dir="$DEST/$name"
  echo "== $name"
  if [[ "$url" == file://* && ! -d "${url#file://}" ]]; then
    echo "   skipped: local path not present on this machine"
    continue
  fi
  if [[ ! -d "$dir/.git" ]]; then
    args=(clone --quiet --depth 1 --filter=blob:none)
    [[ "$paths" != "-" ]] && args+=(--sparse)
    [[ "$branch" != "-" ]] && args+=(--branch "$branch")
    if ! git "${args[@]}" "$url" "$dir"; then
      echo "   FAILED to clone $url" >&2; status=1; continue
    fi
    if [[ "$paths" != "-" ]]; then
      # shellcheck disable=SC2086  # paths is a space-separated list by design
      git -C "$dir" sparse-checkout set --no-cone $paths
    fi
  else
    git -C "$dir" pull --quiet --depth 1 --rebase=false --ff-only || { echo "   refresh failed" >&2; status=1; }
  fi
  sha="$(git -C "$dir" rev-parse --short HEAD 2>/dev/null || echo '?')"
  shown_url="${url/#file:\/\/$HOME/~}"
  shown_paths="$paths"; [[ "$paths" == "-" ]] && shown_paths="whole repository"
  echo "| $name | $shown_url | \`$sha\` | $shown_paths | $why |" >> "$index.tmp"
  echo "   $sha  ($(du -sh "$dir" | cut -f1))"
done
mv "$index.tmp" "$index"
echo "index: ${index#"$ROOT"/}"
exit "$status"
