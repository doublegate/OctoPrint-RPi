# ADR 0009: Each fork release contains upstream's release of the same number

**Status:** accepted · **Date:** 2026-12-08 · **Extends:** [ADR 0005](0005-matched-version-numbers.md)

## Context

The ankerctl fork planned its releases as a train (v1.12.0 security, v1.13.0 cloud safety net,
v1.14.0 modernization, through v2.0.0), and this repository's roadmap, tickets, branch names
(`dev/v1.14`, `dev/v1.15`) and ADR 0005 all use those numbers.

Upstream (`Django1982/ankermake-m5-protocol`) then took the same numbers with different
content: its 1.12.0 (2026-12-07) carries the fork's public fixes and the security fixes, which
matches the fork's 1.12.0, but its 1.13.0 the same day adds an OctoPrint-compatible status API
and DNS-rebinding protection, while the fork's 1.13.0 is the cloud safety net. Two releases
called 1.13.0 with different contents would confuse anyone comparing them.

Options:

1. Renumber the fork to follow upstream (for example the cloud safety net as 1.14.0). Every
   later release, branch, ticket and document shifts, and the next upstream release would
   collide again.
2. Use a suffix or a separate scheme (`1.13.0-doublegate.1`). Unusual for users and tooling,
   and it breaks the matched pair of ADR 0005.
3. Keep the fork's numbers, and make each fork release a superset of upstream's release with
   the same number.

## Decision

Option 3. The fork keeps its release train. **Before tagging a version that upstream has also
released, the fork carries everything in upstream's release of that number** (cherry-picked with
`-x` and credited, or already present as the fork's own fix), and its release notes say so.
Where upstream publishes a number the fork has already used, the next fork release absorbs it.

## Consequences

- "ankerctl 1.13.0" from either repository means at least upstream's 1.13.0; the fork's adds its
  own work (here, backup, restore and setup without a cloud account).
- The release checklist gains a step: compare the upstream tag of the same number with the
  release branch (`git cherry`, then a review of each upstream-only commit) before tagging.
- The fork's README states the rule next to its release table.
- ADR 0005 still holds: this repository and the fork share version numbers.
