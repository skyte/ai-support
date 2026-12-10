---
name: create-agent-base
description: "Research, critically verify, and create high-signal artifacts optimized for AI-agent consumption (AGENTS.md, modular topic-specific Markdown knowledge bases, SKILL.md, executable scripts, or direct chat-only research/actions). Clarifies intent in the user's request language, actively gathers ground truth from live primary sources and local workspaces, flags LLM training-data traps and version drift, and structures output for context-efficient agent use."
---

# Create Agent Base

Produce accurate, critically verified, context-efficient output engineered specifically to be read or executed by AI agents — or perform a verified action/research task directly without writing files when that is what the user wants.

**Language rule:** Keep this skill's engineering rigor, but ask all clarifying questions (`ask_user`) and write conversational handoffs in the **same language as the user's request**.

## 1\. Clarification Gate (User's Request Language)

Before doing heavy research or writing files, inspect any relevant local workspace context briefly (existing `AGENTS.md`, docs, skills, repo structure) so you do not ask questions the workspace already answers.

Then resolve genuine ambiguities in **one focused `ask_user` prompt in the user's request language**, providing a concrete recommended default for each question. Skip any dimension the user's request already makes unambiguous:

1. **Output mode & persistence:** What exact deliverable is expected (`AGENTS.md`, modular `<topic>.md` knowledge base, single `<topic>.md`, `SKILL.md`, executable script/tool, or action-only / chat-only with no files written) and where should files be placed?
2. **Consuming agent & task boundary:** Which AI agent(s) or workflows will read/use this, what tasks must they succeed at, and what is explicitly out of scope?
3. **Version / freshness target:** Specific release, patch, API version, repo revision, or latest live state as of today — plus which subtopics matter most.
4. **Artifact language** *(only when the user prompted in a non-English language)*: whether the written artifact itself should be in English (often optimal for coding/technical agents) or the user's language.

If the user's prompt already specifies format, scope, and destination cleanly (e.g., `/create-agent-base write a Python script at scripts/fetch.py that ...`), proceed directly without unnecessary ceremony.

## 2\. Exhaustive Ground-Truth Research & Critical Verification

Do **everything possible** with the available tools to establish verified ground truth — actively search the web, fetch and read official pages/changelogs/patch notes, inspect upstream repositories and APIs, examine local files, and run verification checks. Never rely on stale training memory or superficial first-result summaries.

### Source Hierarchy (Prioritize Top-Down)

1. **Primary authoritative sources:** official documentation, release/patch notes, changelogs, upstream source code, official API specs/responses, and pinned local repository files.
2. **Curated secondary references:** actively maintained community wikis and canonical databases (explicitly distrust stale mirror wikis, outdated SEO gaming/tech blogs, and AI-generated content farms).
3. **Community reports & discussions:** useful for recent hotfixes, edge cases, or undocumented mechanics — cross-verify against primary sources and label explicitly as community-tested when not officially documented.

### Critical Scrutiny & Anti-Hallucination Rules

- **Verify against drift:** Actively check for recent patches, hotfix reversals, renamed/deprecated APIs, changed defaults, and mechanics altered since model training cutoffs.
- **Challenge flawed premises:** If live evidence contradicts an assumption in the user's request (e.g., a mechanic, flag, or feature was removed or reworked), surface it transparently with the source.
- **Fail closed on facts:** Never silently backfill gaps or uncertain details from training memory.
- **Pin freshness:** Always establish and record an explicit `As-of` date and concrete version, patch, or commit baseline.
- **Expose conflicts and gaps:** When authoritative sources disagree, lead with the highest-authority source and note the contradiction explicitly. When something cannot be verified (missing web access, undocumented behavior, paywall, unavailable runtime), state the gap explicitly under *Unverified / Known Gaps*.

## 3\. Agent-Optimized Design Principles

Write for an AI agent operating under a finite context window and strong prior weights — not as marketing prose for casual human browsing:

- **High signal-to-noise, zero fluff:** Every token costs context and dilutes attention. Prefer crisp invariants, structured lookup tables, canonical identifiers/enums/paths, exact formulas/commands, and explicit boundaries over narrative filler.
- **Progressive disclosure for broad topics (default):** When a topic is too large or multi-faceted for a single compact file, recommend and build a two-tier structure:
  - A lean **entry/router file** (e.g., `AGENTS.md` or `INDEX.md`) holding scope, `As-of`/version pin, hard invariants, LLM traps, and a concise routing table (`Read <file> when working on <task/topic>`).
  - Self-contained **modular `<topic>.md` files** so consuming agents load only the exact slice needed for their current task.
  - Keep small, localized topics in a single compact file — never fragment unnecessarily.
- **Explicit `LLM Traps / Do-Not-Assume` section:** For fast-moving, version-sensitive, or knowledge-intensive domains, include a dedicated section countering high-probability model misconceptions (`Wrong assumption -> Verified reality (since <version/patch>)`). Specifically target predecessor confusion (e.g., PoE1 vs. PoE2 mechanics, library v1 vs. v2), deprecated options/APIs, and recent breaking changes.
- **Provenance & refresh protocol:** Include `As-of` date, pinned version/patch, authoritative source URLs/paths, and (for living repositories or knowledge bases) a brief refresh rule telling future agents which primary sources to inspect before trusting or updating time-sensitive claims.

## 4\. Tailoring by Output Mode

Adapt structure strictly to the requested deliverable:

- **`AGENTS.md` / repository instructions:** Scope & non-goals, `As-of`/version pin, hard invariants, `LLM Traps / Do-Not-Assume`, progressive-disclosure routing table (if multi-file), and authoritative verification sources/commands.
- **Modular `<topic>.md` knowledge base:** Lean entry router plus consistently structured topic files with compact reference tables, exact terms/numbers, edge cases, and explicit version/source provenance.
- **`SKILL.md`:** Valid YAML frontmatter (`name`, `description` with clear trigger cues), tight operational steps, decision gates, verification rules, and an explicit output contract.
- **Executable scripts / agent tools (e.g., Python, shell, structured schemas):** Deterministic CLI interface, concise `--help` contract, machine-readable output (e.g., JSON/TSV) separated from diagnostics on `stderr`, explicit non-zero exit codes, minimal dependencies, and verified execution (syntax/lint/smoke test) when runnable.
- **Action-only / chat-only:** Execute the requested research, audit, or operation and return the verified, structured result directly in chat without writing files to disk.

## 5\. Pre-Delivery Check & Handoff

Before finishing, verify the output as if you were a fresh AI agent reading only the deliverable with zero prior conversation context:

1. **Evidence integrity:** Every factual claim is backed by verified sources from this session — no unverified memory fill.
2. **Freshness & gaps:** `As-of` date, version/patch pin, primary sources, contradictions, and unverified gaps are stated explicitly.
3. **Prior protection:** Key `LLM Traps / Do-Not-Assume` items are called out concisely where domain drift or predecessor confusion is likely.
4. **Context efficiency:** No filler prose; progressive disclosure is used when scope warrants it.
5. **Executable sanity:** Any created script, schema, or structured file (JSON/YAML/frontmatter) is syntax-checked or smoke-tested when execution is available.

Close with a concise handoff **in the user's request language** covering:

- What was created, updated, or performed (explicitly noting if no files were written)
- The verified `As-of` date, version/patch baseline, and key primary sources consulted
- Any unresolved source conflicts, unverified gaps, or areas that should be refreshed when the domain changes
