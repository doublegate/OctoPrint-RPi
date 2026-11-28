## Summary

<!-- What changes and why. Cite the ticket: T-<phase>.<sprint>-<nn> -->

## Checks run locally

- [ ] `ruff check` / `ruff format --check` (deploy: `--target-version py39`)
- [ ] `shellcheck` (see CONTRIBUTING) and `actionlint`
- [ ] `markdownlint-cli2` and `uvx zensical build --clean --strict`
- [ ] `python3 scripts/gen_traceability.py --check`
- [ ] `gitleaks detect --no-banner --redact --source .`
- [ ] Tested on a Raspberry Pi (say which model and OS), or not applicable

## Docs and changelog

- [ ] Docs updated in this change
- [ ] `CHANGELOG.md` entry under `[Unreleased]` (if user-visible)

<!-- Security fixes do not belong in a public pull request: see SECURITY.md. -->
