# ADR 0002: Coordinated disclosure of the audit's security findings

**Status:** accepted · **Date:** 2026-11-28

## Context

A multi-viewpoint audit of the ankerctl fork found security weaknesses. The fork inherited them
from `Django1982/ankermake-m5-protocol`, so upstream users are affected too. Both repositories are
public: any public commit, pull request or automated review comment that fixes a weakness also
reveals it. Upstream has GitHub private vulnerability reporting enabled and asks for ordinary bugs
as issues with pull requests.

## Decision

1. **Hold the detailed audit** (all viewpoints, the adversarial review, the evidence) outside the
   public repository until v1.12.0 ships. Publish a summary: scope, method, severity counts and a
   neutral one-line description per finding ("name the kind of problem, never how to exploit it").
2. **Fix security issues on a private track**: a GitHub temporary private fork created from a
   draft security advisory, or unpushed local branches, reviewed locally, never through a public
   pull request.
3. **Report to upstream first**, through private vulnerability reports with the fixes attached;
   ordinary bugs go to upstream as issues with pull requests.
4. **Release in coordination**: merge the private fixes, publish advisories in both repositories
   and the full audit when upstream has a fix or the disclosure deadline passes: **30 days after the report** (maintainer decision, 2026-11-28; shorter than the common 90 because the fixes are delivered with the report).

## Consequences

- The public roadmap and traceability table describe security work only in general terms.
- Security-relevant findings scheduled for later releases had their security part pulled forward
  into v1.12.0, so publishing the audit there exposes nothing unfixed.
- Security fixes do not get the public `agy` pull-request reviewer; they are reviewed locally.
- `SECURITY.md` tracks the disclosure status.
