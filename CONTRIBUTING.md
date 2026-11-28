# Contributing

Thanks for helping. This repository holds the deployment tooling, documentation and roadmap for
running ankerctl on a Raspberry Pi; code changes to ankerctl itself go to the
[ankerctl fork](https://github.com/doublegate/ankermake-m5-protocol).

## Before you start

- Check the [roadmap](to-dos/README.md) and [traceability table](to-dos/traceability.md): most
  work already has a ticket (`T-<phase>.<sprint>-<nn>`). Cite it in your branch, commits and pull
  request.
- **Security problems are never fixed in a public pull request.** Report them privately
  ([SECURITY.md](SECURITY.md)); fixes are developed on a private track and released in
  coordination with upstream.

## Workflow

1. Branch from `main`: `<type>/<ticket>-<short-description>`, for example
   `docs/T-04.4-03-trixie-runbook`.
2. Use [Conventional Commits](https://www.conventionalcommits.org/): `feat`, `fix`, `docs`,
   `refactor`, `test`, `chore`, `perf`, `build`, `ci`.
3. Update the docs in the same change as the behavior they describe, and add a `CHANGELOG.md`
   entry under `[Unreleased]` for anything user-visible.
4. Open a pull request. CI and the Antigravity (`agy`) reviewer run on it; address real findings,
   and say so when you disagree with one, with evidence.

## Local checks

Run what CI runs before pushing:

```sh
ruff check deploy scripts tests && ruff format --check deploy scripts tests
uvx --with pytest pytest -q tests
shellcheck scripts/fetch-ref-docs.sh scripts/gh-repo-setup.sh
shellcheck -S error scripts/agy-review*.sh scripts/_agy*.sh   # vendored
actionlint
markdownlint-cli2 "**/*.md"
python3 scripts/gen_traceability.py --check
python3 scripts/build-graphics.py --check
uvx zensical build --clean --strict
gitleaks detect --no-banner --redact --source .
```

## Rules for this repository

- **No secrets, ever.** Configuration templates carry variable names only. Real site values
  (tailnet name, LAN addresses, usernames) go in a git-ignored `site.local.env`; public files use
  placeholders such as `<pi-host>.<tailnet>.ts.net`.
- **The repository is the source of truth for the Pi.** Change the provisioning script or a
  template, then re-run the task; never edit the host alone.
- **Measure on the Pi.** Performance and resource claims cite a measurement on a Raspberry Pi 3B
  (or say they are scaled from another machine).
- **Graphics are generated.** Edit the sources (`assets/`, `docs/diagrams/`, the data files) and
  run `scripts/build-graphics.py`; do not edit files in `docs/assets/` by hand.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
