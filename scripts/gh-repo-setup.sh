#!/usr/bin/env bash
# gh-repo-setup.sh -- apply OctoPrint-RPi's GitHub repository settings with the gh CLI.
#
# Run by the maintainer, after the repository exists and the first commit is on main:
#   scripts/gh-repo-setup.sh            # apply
#   scripts/gh-repo-setup.sh --dry-run  # print the gh commands only
#
# It sets the description, homepage, topics and features; enables GitHub Pages from Actions,
# private vulnerability reporting, Dependabot alerts and security updates, secret scanning and
# push protection; requires approval for workflow runs from all outside contributors (the agy
# reviewer runs on a self-hosted runner); and uploads nothing else. Idempotent: safe to re-run.
set -euo pipefail

REPO="${REPO:-doublegate/OctoPrint-RPi}"
DESCRIPTION="Plug-and-play AnkerMake M5 host on a Raspberry Pi: ankerctl behind Caddy and Tailscale, one-command hardened provisioning for Raspberry Pi OS trixie, an encrypted SD-card state transplant, runbooks, and a roadmap to cloud independence, OctoPrint integration and desktop apps."
HOMEPAGE="https://doublegate.github.io/OctoPrint-RPi/"
# GitHub allows at most 20 topics per repository, and this list is at 20: replace one, do not add.
TOPICS=(
  ankermake ankermake-m5 ankerctl 3d-printing 3d-printer raspberry-pi raspberry-pi-3
  octoprint octoprint-plugin caddy tailscale systemd self-hosted homelab mqtt
  cloud-independence zensical documentation provisioning raspberry-pi-os
)

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

run() {
  if (( DRY_RUN )); then
    printf '+'; printf ' %q' "$@"; printf '\n'
  else
    "$@"
  fi
}

command -v gh >/dev/null || { echo "gh CLI not found" >&2; exit 2; }
if (( ! DRY_RUN )); then
  gh auth status >/dev/null 2>&1 || { echo "run 'gh auth login' first" >&2; exit 2; }
  gh repo view "$REPO" >/dev/null || { echo "repository $REPO not found" >&2; exit 2; }
fi

echo "== description, homepage, features"
run gh repo edit "$REPO" \
  --description "$DESCRIPTION" \
  --homepage "$HOMEPAGE" \
  --enable-issues --enable-wiki=false --enable-projects=false --enable-discussions=false \
  --delete-branch-on-merge --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge

echo "== topics"
topic_args=()
for t in "${TOPICS[@]}"; do topic_args+=(--add-topic "$t"); done
run gh repo edit "$REPO" "${topic_args[@]}"

echo "== GitHub Pages (built by .github/workflows/docs.yml)"
if (( DRY_RUN )) || ! gh api "repos/$REPO/pages" >/dev/null 2>&1; then
  run gh api -X POST "repos/$REPO/pages" -f build_type=workflow
else
  run gh api -X PUT "repos/$REPO/pages" -f build_type=workflow
fi

echo "== security features"
run gh api -X PUT "repos/$REPO/private-vulnerability-reporting"
run gh api -X PUT "repos/$REPO/vulnerability-alerts"
run gh api -X PUT "repos/$REPO/automated-security-fixes"
run gh api -X PATCH "repos/$REPO" --input - <<'JSON'
{"security_and_analysis": {"secret_scanning": {"status": "enabled"},
                           "secret_scanning_push_protection": {"status": "enabled"}}}
JSON

echo "== Actions: approval for all outside contributors' workflow runs"
run gh api -X PUT "repos/$REPO/actions/permissions/fork-pr-contributor-approval" \
  -f approval_policy=all_external_contributors

echo "done. Branch protection for main is left to the maintainer (required checks: CI, Docs)."
