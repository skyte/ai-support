---
name: create-plan-for-review
description: "Create a concrete, production-ready implementation plan engineered to pass `/repository-code-review` with minimal findings and execute cleanly with `/execute-my-plan`. Verifies real code, contracts, framework defaults, and coupled surfaces before planning, resolves key trade-offs upfront, and red-teams the plan against the repository code review criteria."
---

# Create Plan for Review

Keep application code and project documentation read-only during planning. Produce a proportional, code-verified implementation plan that is immediately executable via `execute-my-plan` and designed to survive `repository-code-review` with minimal or zero material findings.

## 1\. Load Review Criteria (Single Source of Truth)

Before designing the plan:

1. Check the available skills for `repository-code-review`; if installed, load or read its instructions and treat its criteria as the binding design gate.
2. If that skill is unavailable, apply its core engineering lens directly:
   - **Correctness & architecture:** clear ownership, clean boundaries, no misplaced responsibilities or conflicting runtime/trust profiles in one deployable, no unnecessary abstractions.
   - **Security:** explicit actor, resource, action, trust boundary, and fail-closed authorization across all entry points.
   - **Safety:** failure, timeout, cancellation, concurrency, retry, and idempotency paths; explicit durability boundaries and safe recovery states.
   - **Production readiness:** supported runtimes and target platforms, reproducible builds, bounded resource use, configuration validation, and safe startup and shutdown. For hosted services, also check environment parity, ingress and identity assumptions, and mixed-version deployments.
   - **Evidence & tests:** verify framework defaults and contracts against real code, and plan tests that actually fail if the promised guarantee breaks.

Apply these dimensions **proportionally to the change's risk**. Never add defensive boilerplate, speculative abstractions, or ceremony to small localized changes just to satisfy a checklist.

## 2\. Ground-Truth Discovery (Before Designing)

Inspect the real codebase first; never plan from assumptions or memory:

1. **Recover context:** Read applicable workspace/repository instructions (`AGENTS.md`, `.github/copilot-instructions.md`, scoped `.github/instructions/*`), relevant architecture flow cards, ADRs, and contracts.
2. **Identify the runtime and build contract:** Read the relevant package manifests and lockfiles, runtime/compiler pins, entry points, build targets, and test commands. Verify the supported environments and consumers before choosing checks.
3. **Trace the real change surface:** Inspect every entry point, caller, sibling consumer, configuration, build and package workflow, applicable schemas or migrations, and test suite touched by the change. For services, include deployment overlays, provisioners, and infrastructure manifests when affected.
4. **Verify non-obvious behavior:** Check actual framework defaults, library semantics, timeout hierarchies, pool/concurrency limits, and wire/schema contracts in the pinned codebase rather than guessing.
5. **Surface pre-existing blockers:** If the requested change builds directly on an unviable pre-existing production shortcut or contradicting provisioner/config (e.g., documented topology contradicting provisioning scripts), flag it explicitly instead of silently normalizing it.

## 3\. Resolve Material Trade-Offs & Major Structural Changes Upfront

Do not bury unresolved design decisions or high-impact structural changes inside the finished plan where execution will later stall or major infrastructure slips past the user unnoticed:

- **Mandatory sign-off for agent-proposed major changes:** Whenever you propose a major infrastructure, topology, or structural change that the user did **not** explicitly request, you **must** actively pause and ask the user to confirm it through the available user-input tool before finalizing the plan. Never slip it silently into a step as an "implied consequence" of a review rule. This applies in particular to:
  - Introducing new infrastructure or backing services (e.g., Redis/Valkey, a new database, queue/broker, workflow engine, object store, or external identity/SaaS component).
  - Adding a new deployable/service/CronJob, changing ingress/egress/trust boundaries, or adding disk/volume state to a previously stateless service.
  - Major data-model/storage restructurings (e.g., Iceberg/DB partitioning or table rebuilds, Kafka topic repartitioning), new core frameworks/dependencies, or superseding an accepted ADR.
  - Breaking wire/API contracts or new fail-fast production secrets/config requiring coordinated rollout.
- **How to ask:** For every major proposed change or genuine architectural/behavioral trade-off, state clearly: (1) what is being introduced/changed, (2) its concrete operational/infrastructure/maintenance cost, (3) at least one lighter or alternative option with trade-offs, and (4) your recommendation.
- For low-risk, reversible implementation details within the existing architecture, follow established repository conventions and state consequential assumptions briefly in the plan.

## 4\. Red-Team Pass Against `repository-code-review`

Before writing the final plan, run one short adversarial self-review on the draft plan:

> *"Assuming this plan is implemented 1:1, what Critical, High, or Medium findings would `repository-code-review` raise on the resulting diff?"*

Check specifically for:

- **Missed coupled surfaces:** entry points and consumers, package metadata and artifacts, operational configuration, schemas, tests, and docs that would drift out of sync. For hosted services, also trace gateway routes, deployments, health checks, and alerts.
- **Hidden runtime assumptions:** event-loop blocking, buffering of large payloads, inconsistent timeouts, worker or child-process leaks, invalid startup configuration, or incompatible versions sharing a public contract.
- **Weak test plans:** tests that mock away the real boundary or failure mode. Replace them with focused cases that fail when the exact guarantee breaks (including edge, concurrency, timeout, or unauthorized paths where relevant).
- **Over-engineering:** remove any step, wrapper, or option that is not justified by concrete requirements or risk.

Fold localized fixes directly into the plan steps. If the red-team pass uncovers a fix that would introduce new infrastructure or a major structural change under Section 3, **do not add it silently** — confirm it with the user through the available user-input tool first.

## 5\. Plan Output Format (`execute-my-plan`\-Compatible)

By default, save the finished plan as Markdown at `.agents/.tmp/plans/<topic>-plan.md` under the repository root. Create the directory if needed and choose an unused filename. Keep it out of commits and give the user its exact path for `execute-my-plan`. Honor an explicit request for another location or a chat-only plan.

Structure the final plan so `execute-my-plan` can execute it step by step with zero ambiguity:

1. **Header:**
   - **Goal & scope:** concise statement of intended outcome and explicit non-goals.
   - **Estimated AI-agent effort:** overall T-shirt size on the scale `XXS`–`XXL` (`XXS` trivial single-file/config fix with fast check · `XS` localized 1-module change \+ unit tests · `S` small feature/fix across 1–2 modules · `M` multi-module change or moderate integration tests · `L` cross-repo/contract change or heavy integration or end-to-end verification · `XL` broad multi-repo or stateful refactor · `XXL` major architectural/multi-phase program), derived from the per-step sizes and accounting for build/test weight, repo fan-out, and likely verification loops.
   - **Infrastructure & major structural impact:** explicitly list any new backing services, deployables, topology/trust-boundary changes, breaking migrations/contracts, or superseded ADRs (with confirmation status) — or write `None`. Never let high-impact changes hide inside step details.
   - **Verified design decisions & constraints:** key decisions settled upfront and any verified invariants/ADRs the change must preserve or supersede.
   - **Commit rule:** *Never include Copilot mentions or Copilot co-author trailers in Git commit messages. Match the repository's existing commit style; create one cohesive commit per logical step (and per affected repository in multi-repo workspaces).*
   - **Plan cleanup rule:** for a saved plan, instruct `execute-my-plan` to delete this plan file after all steps are complete, final verification passes, and any required commits are made. Keep the file if execution is incomplete or verification fails, or if the user explicitly asks to keep it.
2. **Dependency-ordered steps (`Step 1` .. `Step N`):** For each step, specify:
   - **Objective, dependencies & estimated effort (`XXS`–`XXL`)** (only true prerequisites; T-shirt size reflecting code scope, repo fan-out, and build/test weight).
   - **Exact affected files** grouped by repository/module (source, config, migrations, provisioners, tests, and directly affected docs/flow cards/ADRs).
   - **Concrete changes** (precise behavior, invariants, error/timeout handling, and startup validation — no vague "harden X").
   - **Guarantee-proving tests:** exact test cases to add/update and what broken behavior each test would catch.
   - **Verification command(s):** smallest targeted test/lint/build command per affected module/repo.
   - **Suggested commit scope/subject** (concise, user-style, no Copilot mention or trailer).
3. **Final Verification & Review-Readiness Summary:**
   - End-to-end / cross-module verification commands (including doc/contract guardrail tests if present).
   - A compact **Review-Gate Check** (3–6 bullets max) summarizing how the plan addresses the material `repository-code-review` risks relevant to this change (and noting any accepted limitations or follow-up items explicitly).
