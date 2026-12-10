---
name: execute-my-plan
description: "Read an existing implementation plan and execute it step by step with verification, sensibly scoped Git commits matching the user's commit message style, and a concise progress status report (including remaining steps) after every completed step and commit. Use when asked to execute, implement, or work through a previously written plan file."
---

# Execute My Plan

Execute a previously created implementation plan systematically, step by step, verifying each step before committing in the user's own commit style and reporting progress after every step and commit.

## 1\. Plan Discovery & Pre-Flight Gate

Before editing any file or starting Step 1:

1. **Locate and read the full plan:**
   - If the user named a plan file or path, read it completely.
   - Otherwise, first look for plan files in `.agents/.tmp/plans/` under the repository root, including Git-ignored files. If that directory has no candidates, search the rest of the workspace for plan files (e.g., `*-plan.md`, `plan.md`, `docs/*plan*.md`), including legacy plans in `.agents/.tmp/`. If multiple candidates exist or none are found, ask the user which plan to execute through the available user-input tool instead of guessing.
2. **Extract the execution structure:**
   - List all ordered phases/steps, their dependencies, target repositories/modules, estimated effort/size or duration (if present in the plan), verification commands, acceptance criteria, and any post-completion rules (such as deleting the plan file when finished).
   - Assign a concrete step count (`Total`) and record all steps in a tracked checklist (using the session checklist when available) so progress and remaining counts stay exact.
3. **Resolve blockers and plan decisions upfront:**
   - Check for open questions, unresolved product/architecture decisions (including explicit choices the plan leaves open, even when it recommends a default), missing prerequisites (tools, runtimes, credentials), or unrelated uncommitted changes in affected repositories.
   - Ask all blocking clarifications and unresolved decisions in one focused prompt through the available user-input tool before starting Step 1, presenting the plan's recommended option as the default where applicable.
   - Treat choices the user or plan has settled as resolved. If the user explicitly asked for unattended execution (e.g., "work autonomously until HH:MM"), do not block on non-critical questions: document open questions clearly in the plan file and execute only unblocked steps.
4. **Detect the user's Git commit style:**
   - Inspect recent commits in each affected repository (`git log -n 15 --format="%an | %s%n%b---"`), prioritizing the current user's commits.
   - Match their conventions faithfully: language, casing (e.g., lowercase imperative vs. sentence case), prefix style (plain imperative vs. conventional commits), typical subject length, and body/trailer usage.
   - Never include Copilot mentions, tool attributions, or Copilot co-author trailers (such as `Co-authored-by: Copilot ...`) in Git commit messages. Do not add any other unsolicited trailers unless the user or repository convention explicitly requires them.

## 2\. Step-by-Step Execution Loop

Execute steps in dependency order. For each step `N` of `Total`:

1. **Start the step:** Mark step `N` in progress and briefly announce `Step N/Total: <step title>` — including the step's estimated size/effort (e.g., `XXS`–`XXL`) or duration from the plan when present (for example, `Step N/Total: <step title> (est. M)`).

2. **Implement cleanly and completely:**

   - Read the actual target code and relevant repository instructions before editing.
   - Complete the step across all coupled surfaces it touches (source, schemas/migrations, configs, contracts, tests, directly related docs).
   - Stay strictly scoped to the step — do not refactor unrelated code or pull in future steps prematurely.
3. **Verify before committing:**

   - Run the smallest targeted validation covering the step (unit/integration tests, lint, type-check, build, or live check as specified by the plan).
   - Never commit failing, unverified, or partially broken work. If verification fails, diagnose and fix the root cause without weakening tests or hiding errors.
   - Distinguish pre-existing failures from regressions caused by the step; report pre-existing failures transparently with evidence.
4. **Commit with clean scope:**

   - Review `git status` and `git diff --stat` to ensure only files belonging to step `N` are staged. Never stage unrelated user edits, scratch files, build artifacts, or secrets.
   - Create one cohesive commit per logical step (or per affected repository in a multi-repo workspace when a step spans multiple repos). If a step naturally splits into two distinct logical slices (e.g., schema/backend \+ frontend), split cleanly rather than lumping unrelated changes together.
   - Write the commit message strictly in the detected user style, with **no** Copilot mentions or Copilot co-author trailers.
   - Do **not** push to remote during execution unless the user or plan explicitly asks to push.
5. **Emit the mandatory post-step status update:** Immediately after completing and committing step `N`, output a concise status update in this format:

   ```markdown

   **Step N/Total done** — <one-line summary of what was implemented>

   - **Commit:** `<repo>` `<short-sha>` `<commit subject>` *(omit `<repo>` in single-repo workspaces; write `none (verification-only)` if no files changed)*

   - **Verified:** `<commands run and concise result>`

   - **Remaining:** `<Total - N>` step(s) left *(next: Step N+1 — <title>)*

   ```

   If step `N` is the final step (`Remaining: 0`), proceed directly to Section 4\.

## 3\. Handling Plan Drift & Deviations

Plans sometimes contain outdated file paths, line numbers, or assumptions that differ from current code:

- **Minor factual drift** (renamed symbol, moved file, slightly different test command): verify against the actual codebase, adapt cleanly, and mention the adjustment in that step's status update.
- **Material scope, behavior, or architecture conflict** (e.g., a planned change breaks a contract, requires an unexpected schema migration, or contradicts a standard/dependency constraint): pause before editing, explain the verified finding concisely with a recommendation, and confirm direction through the available user-input tool.
- **Blocked step:** If a step cannot be completed (missing external service, permission, or unresolved user decision), mark it blocked with the concrete reason, skip only truly independent steps if safe, and surface the blocker clearly.

## 4\. Final Verification, Cleanup & Handoff

Once all steps are complete:

1. **Final verification:** Run any end-to-end, cross-module, or full-suite verification specified at the end of the plan.
2. **Stale-docs sweep (when applicable):** If the plan added, removed, or renamed routes, services, ports, profiles, tasks, generated files, or contracts, run a quick `*.md` grep across affected and sibling repositories for stale references (flow cards, runbooks, service docs, instructions) and run any existing documentation guardrail tests. Update stale operational docs cleanly; for accepted ADRs, fix minor naming drift if safe or flag superseded architectural decisions rather than silently rewriting history.
3. **Plan cleanup:** Follow any explicit post-completion instruction in the plan (for example, deleting the plan file once all steps are done, or marking it complete). If the plan does not specify what to do with the plan file and the user has not already stated a preference, ask the user through the available user-input tool after all steps are complete whether the plan file should be deleted or kept (in unattended mode, keep it and mention it in the final summary). Never delete the plan file without an explicit instruction in the plan or user confirmation.
4. **Final summary:** Provide a concise closing summary containing:
   - Complete list of commits created (grouped by repository if multi-repo), noting whether they are local (unpushed) or pushed
   - Final verification summary and any explicitly unverified items or pre-existing issues
   - Confirmation of plan cleanup (e.g., plan file deleted) and any remaining manual follow-up for the user.
