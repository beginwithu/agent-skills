# Agent Skills Collection

[![Web Catalog](https://img.shields.io/badge/Web_Catalog-Browse_&_Search-4f46e5?style=for-the-badge&labelColor=21262d&logo=googlechrome&logoColor=white)](https://beginwithu.github.io/agent-skills/) [![Skills](https://img.shields.io/badge/Skills-1148-30363d?style=for-the-badge&labelColor=21262d&logo=markdown&logoColor=a5b4fc)](./CATALOG.md) [![Sources](https://img.shields.io/badge/Sources-37-30363d?style=for-the-badge&labelColor=21262d&logo=git&logoColor=38bdf8)](./SOURCES.md) [![License](https://img.shields.io/badge/License-MIT_%2F_Apache--2.0-30363d?style=for-the-badge&labelColor=21262d&logo=opensourceinitiative&logoColor=34d399)](./LICENSE) [![Stars](https://img.shields.io/github/stars/beginwithu/agent-skills?style=for-the-badge&label=Stars&labelColor=21262d&color=30363d&logo=github&logoColor=fbbf24)](https://github.com/beginwithu/agent-skills/stargazers)

1148 installable open-source `SKILL.md` skills collected from 37 MIT and Apache-2.0 repositories, plus 1 local one. Every skill passes automated static security and license checks, carries an `official`, `curated`, or `community` source tier, and installs individually or through 4 to 6 skill starter presets to keep agent context lean.

Works with Antigravity, Claude Code, OpenAI Codex, Cursor, Gemini CLI, and other agents that follow the [Agent Skills](https://agentskills.io) format. Browse and filter every skill in the [interactive web catalog](https://beginwithu.github.io/agent-skills/) or in [CATALOG.md](./CATALOG.md).

![Terminal demo showing search, inspect, and lean preset installation](./assets/terminal-demo.svg)

## How this catalog is organized

- Every third-party skill is MIT or Apache-2.0, keeps its original `LICENSE` file (checked automatically during sync and CI), and is pinned to an upstream commit SHA and sync date in [manifest.json](./manifest.json) and [SOURCES.md](./SOURCES.md).
- Sources are grouped into three tiers: `official` (vendor repos such as Microsoft, Cloudflare, Stripe, Supabase, Sentry, Docker, and Anthropic), `curated` (focused author collections), and `community` (large multi-domain repos), plus `local`.
- [CATALOG.md](./CATALOG.md) and the [web catalog](https://beginwithu.github.io/agent-skills/) list every skill with its tier, `SKILL.md` size (lines and KiB), and whether it is `prompt` only or bundles executable `scripts (N)`.
- Start with a 4 to 6 skill preset or pick individual skills. Having more than 10 active skills (including already installed ones) or overwriting non-symlink directories requires `--force` in `./scripts/install.sh`.

## Start here: lean presets

Loading dozens of overlapping skills into `~/.claude/skills` (or another agent folder) bloats context and makes descriptions compete for trigger priority. Start with one small preset below, or pick a few individual skills in the [web catalog](https://beginwithu.github.io/agent-skills/).

In Claude Code, run `/plugin marketplace add beginwithu/agent-skills` once, then install a preset without cloning this repository. On other agents, install individual skills with `npx skills add beginwithu/agent-skills --skill <name>` or use `./scripts/install.sh` after cloning.

| Preset | Skills | Covers | Claude Code (no clone) | Local (`install.sh`) |
| :--- | :---: | :--- | :--- | :--- |
| `preset-core-swe` | 6 | Spec writing, TDD, root-cause debugging, code review, pre-merge verification, and git worktrees. | `/plugin install preset-core-swe@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset core-swe` |
| `preset-frontend-web` | 6 | React patterns, React performance, Core Web Vitals, TypeScript tooling, code simplification, and web app testing. | `/plugin install preset-frontend-web@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset frontend-web` |
| `preset-backend-data` | 6 | API design, Postgres best practices, migrations, error handling, Docker builds, and security review. | `/plugin install preset-backend-data@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset backend-data` |
| `preset-linux-ops` | 6 | Linux sysctl tuning, troubleshooting, security analysis, server hardening, Compose patterns, and observability. | `/plugin install preset-linux-ops@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset linux-ops` |
| `preset-writing-meta` | 4 | Prose humanizer, AGENTS.md authoring, skill authoring, and doc co-authoring. | `/plugin install preset-writing-meta@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset writing-meta` |

## Example workflow: what a preset changes

With `preset-core-swe` active (6 skills, no overlapping duplicates), asking an agent to fix a flaky bug or add a new endpoint follows an explicit loop instead of jumping straight to guesses:

1. `spec-driven-development` frames the scope and edge cases before editing code.
2. `test-driven-development` writes a failing reproduction test first.
3. `systematic-debugging` traces the root cause before applying a fix.
4. `code-review-and-quality` and `verification-before-completion` run fresh checks and verify output before reporting done.

## How to choose skills

- Pick `official` skills first for vendor SDKs and cloud platforms (Cloudflare, Stripe, Supabase, Prisma, Sentry, Docker, Microsoft Azure).
- Pick `curated` skills for general engineering workflows (debugging, planning, React performance, API design).
- Filter by `--prompt-only` (or the Prompt only filter on the web catalog) when you want Markdown instructions with zero executable scripts.
- Avoid enabling multiple skills from the same overlap group. Running `./scripts/install.sh --info <name>` shows overlap warnings, estimated token size, and bundled scripts before you install.

## Quick install

### Option 1: Universal Skills CLI (`npx skills`, no clone)

Install one skill at a time without cloning the full repository, or open the interactive picker to browse:

```bash
# Install a single skill (recommended)
npx skills add beginwithu/agent-skills --skill systematic-debugging

# Or browse interactively
npx skills add beginwithu/agent-skills
```

### Option 2: Local installer (`install.sh`)

Clone the repo, search or inspect skills first, then symlink (default) or copy only what you use. Supported targets: `claude`, `antigravity`, `codex`, `cursor`, `gemini`, or `--dir <path>`. Requires Bash (native on Linux and macOS; use WSL or Git Bash on Windows, or use `npx skills` above).

```bash
git clone https://github.com/beginwithu/agent-skills.git
cd agent-skills

# Search with optional --tier, --category, or --prompt-only filters, then inspect before installing
./scripts/install.sh --search postgres --tier official
./scripts/install.sh --info webapp-testing

# Install a lean 4-6 skill starter preset
./scripts/install.sh --list-presets
./scripts/install.sh --target claude --preset core-swe

# Install individual skills into Claude Code, Antigravity, Codex, Cursor, or Gemini CLI
./scripts/install.sh --target claude --skill spec-driven-development --skill systematic-debugging
./scripts/install.sh --target cursor --skill react-patterns --skill web-perf
./scripts/install.sh --target gemini --skill api-and-interface-design --skill supabase-postgres-best-practices

# Check installed skills (including copied-skill drift and local edits) or remove one later
./scripts/install.sh --target claude --status
./scripts/install.sh --target claude --uninstall systematic-debugging

# Copy into a project-local skills directory instead of symlinking (records provenance and file digests in .agent-skills-lock.json)
./scripts/install.sh --dir /path/to/project/.agents/skills --copy --skill web-perf

# Refresh clean --copy installs after git pull (keeps locally edited copies and prints proposed diffs)
./scripts/install.sh --dir /path/to/project/.agents/skills --update

# Exceeding 10 total active skills or overwriting custom folders requires --force
./scripts/install.sh --target claude --category server-maintenance --force
```

### Option 3: Plugin marketplaces (Claude Code, Cursor, and Codex)

This repository publishes native plugin marketplaces for all three clients:

- Claude Code (`.claude-plugin/marketplace.json`): includes all 5 lean `preset-*` packs plus 12 full category plugins. Install one lean preset first instead of loading a full category.
- Cursor (`.cursor-plugin/marketplace.json`): publishes the 5 lean `preset-*` packs under `plugins/` for Team and custom GitHub marketplaces.
- OpenAI Codex (`.agents/plugins/marketplace.json`): publishes the same 5 lean `preset-*` packs under `plugins/`.

```bash
# Claude Code
/plugin marketplace add beginwithu/agent-skills
/plugin install preset-core-swe@beginwithu-agent-skills

# OpenAI Codex
codex plugin marketplace add beginwithu/agent-skills
```

In Cursor, add `https://github.com/beginwithu/agent-skills` as a GitHub plugin marketplace source to install any of the 5 `preset-*` plugins, or use `npx skills add beginwithu/agent-skills --skill <name>` for single skills.

## Official vendor repos

Vendored skills in this repository update through scheduled per-tier sync pull requests (twice a week for official vendor repos, weekly for curated and community repos). If you only need skills for one fast-moving SDK or cloud platform, installing directly from the vendor repository keeps you closer to upstream changes.

| Vendor repository | Skills here | Last synced | Direct install |
| :--- | :---: | :--- | :--- |
| [`microsoft/skills`](https://github.com/microsoft/skills) | 116 | `2026-12-01` | `npx skills add microsoft/skills` |
| [`cloudflare/skills`](https://github.com/cloudflare/skills) | 24 | `2026-12-02` | `npx skills add cloudflare/skills` |
| [`expo/skills`](https://github.com/expo/skills) | 23 | `2026-12-03` | `npx skills add expo/skills` |
| [`huggingface/skills`](https://github.com/huggingface/skills) | 19 | `2026-12-02` | `npx skills add huggingface/skills` |
| [`dbt-labs/dbt-agent-skills`](https://github.com/dbt-labs/dbt-agent-skills) | 16 | `2026-12-01` | `npx skills add dbt-labs/dbt-agent-skills` |
| [`google-labs-code/stitch-skills`](https://github.com/google-labs-code/stitch-skills) | 16 | `2026-12-05` | `npx skills add google-labs-code/stitch-skills` |
| [`getsentry/skills`](https://github.com/getsentry/skills) | 15 | `2026-12-01` | `npx skills add getsentry/skills` |
| [`redis/agent-skills`](https://github.com/redis/agent-skills) | 14 | `2026-12-01` | `npx skills add redis/agent-skills` |
| [`ClickHouse/agent-skills`](https://github.com/ClickHouse/agent-skills) | 11 | `2026-12-01` | `npx skills add ClickHouse/agent-skills` |
| [`docker/skills`](https://github.com/docker/skills) | 11 | `2026-12-07` | `npx skills add docker/skills` |
| [`stripe/ai`](https://github.com/stripe/ai) | 11 | `2026-12-04` | `npx skills add stripe/ai` |
| [`anthropics/skills`](https://github.com/anthropics/skills) | 10 | `2026-12-04` | `npx skills add anthropics/skills` |
| [`prisma/skills`](https://github.com/prisma/skills) | 9 | `2026-12-03` | `npx skills add prisma/skills` |
| [`neondatabase/agent-skills`](https://github.com/neondatabase/agent-skills) | 7 | `2026-12-04` | `npx skills add neondatabase/agent-skills` |
| [`browser-use/browser-use`](https://github.com/browser-use/browser-use) | 6 | `2026-12-06` | `npx skills add browser-use/browser-use` |
| [`google-gemini/gemini-skills`](https://github.com/google-gemini/gemini-skills) | 4 | `2026-12-07` | `npx skills add google-gemini/gemini-skills` |
| [`planetscale/database-skills`](https://github.com/planetscale/database-skills) | 4 | `2026-12-01` | `npx skills add planetscale/database-skills` |
| [`supabase/agent-skills`](https://github.com/supabase/agent-skills) | 2 | `2026-12-01` | `npx skills add supabase/agent-skills` |
| [`sveltejs/ai-tools`](https://github.com/sveltejs/ai-tools) | 2 | `2026-12-01` | `npx skills add sveltejs/ai-tools` |

## Security checks and manual review

`scripts/validate-skills.py` runs static checks on every commit and sync PR: strict PyYAML frontmatter parsing, recursive `LICENSE` and package-metadata checks against `manifest.json`, symlink rejection, local link checks, and a 5 MiB file size cap. For security, it detects executable scripts by folder, extension, shebang, or `+x` bit, inspects Python AST (dynamic `eval`/`exec`, `getattr`, `os.system`/`popen`/`exec*`/`spawn*`, `pty.spawn`, `asyncio.create_subprocess_shell`, unsafe `subprocess` calls, unsafe deserialization via `pickle`/`marshal`/`joblib`/`dill`/`shelve`/`torch.load`/`numpy.load`/`yaml.load`, and `SyntaxError` under `scripts/`), checks JS/TS/PowerShell/Ruby/Perl/shell patterns, and scans `SKILL.md`, scripts, markdown, and text data files for hidden Unicode and prompt-injection strings.

Static checks catch common risky patterns, though they cannot guarantee a skill is safe. Read `SKILL.md` and any bundled `scripts/` before enabling a skill from an unfamiliar source, or run `./scripts/install.sh --info <name>` to inspect size, freshness, scripts, and remote install commands first. See [SECURITY.md](./SECURITY.md) to report a compromised upstream skill, license mismatch, or scanner bypass.

## Catalog overview

Browse the full per-skill tables (with tier, size, and script counts) in the [web catalog](https://beginwithu.github.io/agent-skills/) or in [CATALOG.md](./CATALOG.md):

| Category | ID | Skills |
| :--- | :--- | :---: |
| [Senior Software Engineering & Architecture](./CATALOG.md#senior-software-engineering--architecture) | `senior-swe` | 99 |
| [Programming Languages, Web & Mobile Frameworks](./CATALOG.md#programming-languages-web--mobile-frameworks) | `programming` | 109 |
| [Databases, Analytics & Data Engineering](./CATALOG.md#databases-analytics--data-engineering) | `databases-data` | 75 |
| [AI, LLM Engineering, ML & Agent Intelligence](./CATALOG.md#ai-llm-engineering-ml--agent-intelligence) | `ai-ml-agents` | 74 |
| [Data Science, Scientific Computing & Research](./CATALOG.md#data-science-scientific-computing--research) | `data-science` | 57 |
| [Linux World, Terminal, Containers & DevOps](./CATALOG.md#linux-world-terminal-containers--devops) | `linux-devops` | 125 |
| [Server Maintenance, Hardening & Sysadmin](./CATALOG.md#server-maintenance-hardening--sysadmin) | `server-maintenance` | 41 |
| [Cloud, Platform Engineering, Networking & SRE](./CATALOG.md#cloud-platform-engineering-networking--sre) | `cloud-sre` | 194 |
| [Video Generation, Animation, Audio & 3D](./CATALOG.md#video-generation-animation-audio--3d) | `video` | 22 |
| [Image Generation, Visual Design, UI/UX & Docs](./CATALOG.md#image-generation-visual-design-uiux--docs) | `image-design` | 66 |
| [Security, Compliance, Testing & Meta-Skills](./CATALOG.md#security-compliance-testing--meta-skills) | `security-meta` | 104 |
| [Product, Marketing, SEO, Growth & Business](./CATALOG.md#product-marketing-seo-growth--business) | `product-marketing` | 182 |

## Upstream updates and validation

Every third-party skill is tracked in [manifest.json](./manifest.json) with its upstream repo, path, tier, pinned commit SHA, and sync date.

Sync upstream skills with git sparse checkout (verifies root and nested `LICENSE` files, normalizes frontmatter YAML, updates pinned SHAs only when commits change, and isolates per-repo errors):

```bash
python3 scripts/sync-skills.py
# Sync one tier (official, curated, or community):
python3 scripts/sync-skills.py --tier official
# Sync one upstream repository:
python3 scripts/sync-skills.py --repo obra/superpowers
# Regenerate docs and remove folders dropped from manifest.json:
python3 scripts/sync-skills.py --docs-only --prune
```

Run the validator, static site builder, and automated test suite locally:

```bash
python3 scripts/build-site-data.py
python3 scripts/validate-skills.py
python3 -m unittest discover -s tests -v
```

The workflow in [`.github/workflows/sync-upstream.yml`](./.github/workflows/sync-upstream.yml) runs on a staggered per-tier schedule (`official` on Monday and Thursday, `curated` on Tuesday, `community` on Wednesday, plus manual dispatch) to open separate pull requests without parallel merge conflicts. Each PR includes upstream compare links, `has-script-changes` or `prompt-only-sync` labels, per-script diff stats, and any repositories that failed to sync.

## Contributing

Want to add a useful MIT or Apache-2.0 skill?
- Quickest path: open a [skill request issue](https://github.com/beginwithu/agent-skills/issues/new?template=request-skill.yml) with the upstream repository URL and license.
- Direct PR path: add the upstream repository (`source_type`, `license`, `skills`) to [manifest.json](./manifest.json), run `python3 scripts/sync-skills.py`, `python3 scripts/validate-skills.py`, and `python3 -m unittest discover -s tests -v`, then open a pull request.

See [SOURCES.md](./SOURCES.md) for pinned commit SHAs, sync dates, and per-skill license attribution.
