---
name: technical-debt
description: "Read-only audit for accumulated, cross-cutting, and longitudinal technical debt that change-centric plan/execute/review pipelines systematically miss (expired migration shims, dead or orphaned artifacts, churn-coupled complexity hotspots, horizontal duplication and toolchain drift, dependency/build decay, test-suite drag, and aged suppressions or config drift). Prioritizes findings by ongoing interest rate and formats paydown batches ready for `/create-plan-for-review`."
---

# Technical Debt Audit

Work **read-only**. Do not modify source, configuration, or documentation files; leave the working tree clean.

This audit targets **accumulated, longitudinal, and horizontal technical debt** that survives even a disciplined `/create-plan-for-review` → `/execute-my-plan` → `/repository-code-review` workflow because each individual change was locally clean and narrowly scoped.

## 1\. Boundaries & Anti-Noise Principles

- **Do not duplicate sibling skills:**
  - Leave live correctness, authorization, security, and production-readiness defect reviews to `repository-code-review`. If a serious bug or security issue surfaces incidentally, record it briefly under *Incidental Risks* rather than turning this audit into a code review.
  - Use the rolling-upgrade review workflow for pre-rollout mixed-version compatibility when it is available. Here, check the *aftermath*: expired Expand-phase shims that were never Contracted.
- **Prioritize by interest rate, not aesthetics:** Technical debt matters when it pays ongoing interest — slowing down changes, causing repeated coordinated edits, creating drift across copies, degrading build/test feedback loops, or misleading engineers and agents.
- **Respect stable code:** Never recommend refactoring low-churn, working code merely because it is long, older, or unfashionable. Explicitly place such areas under *Explicitly Tolerate* so future audits do not waste effort on busywork.
- **Separate code classes:** Distinguish authored production code, tests, generated code, and vendored/third-party code in every measurement.

## 2\. Scope & Longitudinal Baseline

Before judging any code, establish real scope and objective signals:

1. **Define scope & exclusions:** Confirm whether the audit covers a single repo, selected modules, or a multi-repo workspace. Respect workspace instructions (active vs. archive/legacy/POC directories, generated/vendored paths). Record the inspected revision (`HEAD` SHA or dirty working-tree state) for each repository.
2. **Collect cheap, bounded telemetry first:**
   - **Git churn & temporal coupling:** Inspect recent commit history (e.g. last 90–180 days or \~200 commits, excluding bulk formatting/lockfile commits) to identify high-churn files and file pairs that repeatedly change together across commits.
   - **Size × churn intersection:** Cross-reference large files/classes with high-churn files to locate active growth hotspots ("boiling frog" erosion).
   - **Horizontal manifests:** Inspect build files, lockfiles, runtime/toolchain pins, Dockerfiles, and CI workflows across modules/repos for version skew and duplicated build logic.
   - **Debt markers & skipped verification:** Scan for aged `TODO`/`FIXME`/`HACK`/`XXX`, compiler/linter/typecheck suppressions, growing allowlists/ratchet exemptions, and disabled/skipped tests (using `git blame` or `git log -S` age where helpful).
   - If git history is shallow or unavailable, state that explicitly and rely on structural and cross-module signals.

## 3\. Audit Lenses (The 7 Pipeline Blind Spots)

Apply only the lenses relevant to the target repository or workspace:

### A. Expired Transition Shims & Unfinished Migrations (Contract-Phase Leftovers)

Look for backward-compatibility paths that were justified during an earlier rollout and never removed:

- Dual-read/dual-write branches, fallback parsers, legacy schema/API adapters, obsolete workflow-version branches, old feature-flag branches stuck at 100% or 0%, and local/provisioner upgrade shims for already-retired backing services.
- **Verification rule:** Never claim a shim is safe to delete solely from source code if live state might still depend on it. State the exact runtime/production check required first (e.g., confirming zero remaining rows/messages/open workflows using the legacy version).

### B. Dead, Orphaned & Unreachable Artifacts

Look for remnants left behind when features or refactors moved from A to B:

- Unreferenced classes, functions, endpoints, DTO fields, feature flags, config properties, and environment variables.
- Orphaned scripts, local-infra services/volumes/provisioners, CI jobs, API-collection entries, unused database objects, or abandoned module stubs.
- **Falsification rule:** Before flagging anything as dead, check reflection, dynamic registration and dependency wiring, framework naming conventions, config/YAML bindings, serialization/deserialization, CLI/task entry points, and sibling-repo callers. State the confidence level if dynamic invocation cannot be ruled out statically.

### C. Churn-Coupled Complexity & Temporal Coupling

Look for structural erosion caused by many individually clean, minimal PRs:

- Actively changing files/classes that have grown into multi-responsibility hubs, deep conditional trees, or parameter/boolean-flag soup.
- **Hidden temporal coupling:** Files in separate packages or repositories that repeatedly change in the same commits because they share an implicit rule, wire shape, or ordering assumption without a single source of truth or contract test.

### D. Horizontal Duplication & Cross-Module / Cross-Repo Drift

Compare sibling modules and repositories side by side:

- Independently maintained copies of policies, error mappers, auth/validation logic, HTTP/retry wrappers, metrics helpers, or test harnesses that have started to diverge subtly.
- Duplicated build scripts, linter configs, or container definitions where shared conventions and dependency constraints would prevent drift.
- **Nuance:** Distinguish accidental copy-paste drift from intentional decoupling across independent deployables or tenant/domain boundaries. Recommend consolidation only when the shared rule truly changes for the same reason.

### E. Dependency, Deprecation & Build-Hygiene Decay

Look for time-driven rot invisible in feature diffs:

- Skewed versions of shared dependencies, frameworks, plugins, base container images, or language toolchains across modules/repos.
- Outdated/EOL dependencies, unpinned floating image/action tags, unused declared dependencies, reliance on undeclared transitive dependencies, and accumulated compiler/build deprecation warnings.
- Growing exception lists (suppressed lint rules, architecture-test allowlists, ignored vulnerabilities) that only ever expand.

### F. Test-Suite & Verification Debt

Evaluate whether the verification suite itself is eroding:

- Disabled/ignored/skipped tests (runner skip flags, filters, quarantines, or commented-out assertions) and how long they have been inactive.
- Flaky timing patterns (fixed sleeps, wall-clock assumptions, unisolated ports/temp dirs).
- Feedback-loop drag: redundant heavy container/application context boots, bloated fixtures, excessive mocking that decouples tests from real contracts, or overlapping tests inflating CI time without adding signal.

### G. Aged Deferred Work & Silent Config / Doc Drift

Look for low-grade drift that falls outside any single PR's stale-docs check:

- Long-lived `TODO`/`FIXME`/`HACK`/workaround markers and linter/typecheck suppressions (inline lint directives, type suppressions, or scanner allowlists) with no tracking issue or expired rationale.
- Config keys or env vars defined in code but missing from deployment/docs templates — or still set in configs/provisioners/docs after code stopped reading them.
- Incremental divergence between current code reality and accepted ADRs or operational runbooks.

## 4\. Evidence & Verification Standards

- Ground every finding in exact `path:line` citations (and both sides of a boundary for duplication, drift, or temporal coupling).
- Include objective supporting evidence where applicable (e.g., commit count in window, file LOC, version matrix across repos, age of suppression/disabled test). Never invent metrics or claim live incidents.
- Group related symptoms under one root cause instead of listing 20 instances of the same drift.
- If a quick read-only command (e.g., dependency/deprecation check or git stats) was not run or failed, state the gap transparently.

## 5\. Deliver an Actionable Debt Report (`create-plan-for-review`\-Ready)

Structure the report into four prioritized buckets so the user can decide immediately what to pay down and what to ignore:

1. **Executive Summary (3–5 bullets):** Top systemic debt drivers, estimated payoff, and overall health signal.
2. **Bucket 1 — High-Interest Debt (Pay Down Soon):** Actively slowing down work, causing drift/repeated edits, or creating high cognitive/test drag.
3. **Bucket 2 — Safe Quick Wins (`XXS`–`S`):** Verified dead artifacts, orphaned configs/scripts, unused dependencies, or low-risk expired shims with high clarity-per-effort payoff.
4. **Bucket 3 — Strategic / Batch Refactors (`M`–`XL`):** Structural extractions, cross-repo toolchain/dependency alignment, or test-harness consolidations worth scheduling as dedicated refactors.
5. **Bucket 4 — Explicitly Tolerate (Do Not Touch Now):** Brief 1-line notes on inspected legacy/large areas with low churn where refactoring cost outweighs benefit.

For every item in Buckets 1–3, provide:

- **ID, Title & Lens (`A`–`G`)**
- **Evidence:** `path:line` (plus churn, age, or cross-repo skew data)
- **Ongoing Interest:** Concrete friction, drift risk, or feedback-loop cost
- **Paydown & Prerequisites:** Smallest clean removal/consolidation, plus any runtime/prod verification needed before deleting shims or dead paths
- **Estimated Effort (`XXS`–`XXL`)** (matching `create-plan-for-review` sizing) and **Batch Group** (if naturally combined with related items)

Close with:

- **Suggested `/create-plan-for-review` Batches:** 1–3 tightly scoped, ready-to-use candidate plan scopes (e.g., "Batch 1: Quick-win cleanup (`S`)" / "Batch 2: Align X across repos (`M`)").
- **Incidental Risks (if any):** Non-debt bugs, security, or rollout issues noticed in passing, explicitly flagged for `/repository-code-review`. If mixed-version rollout matters and `/rolling-upgrade-check` is available, use it for the rollout-specific handoff.
- **Audit Scope, Measurements & Gaps:** Exact repos/revisions inspected, git history window used, checks executed, and what remains unverified.
