# Security policy

This repository aggregates third-party `SKILL.md` skills from MIT and Apache-2.0 repositories. Because skills can contain prompt instructions and executable scripts, every commit and automated sync pull request runs static checks in `scripts/validate-skills.py`.

## What automated checks cover

- Strict YAML frontmatter parsing and directory-name validation.
- Recursive `LICENSE`, `package.json`, and `pyproject.toml` license checks against `manifest.json` (MIT and Apache-2.0 only).
- Symlink rejection and 5 MiB per-file size limits.
- Executable script detection by directory (`scripts/`), extension, shebang, or executable permission bit.
- Python AST checks for dynamic `eval`/`exec`, `getattr`, subscript dynamic lookups, `importlib` shell execution, `os.system`/`popen`/`exec*`/`spawn*`, `pty.spawn`, `asyncio.create_subprocess_shell`, unsafe `subprocess` calls, unsafe deserialization (`pickle`, `marshal`, `joblib`, `dill`, `shelve`, `torch.load`, `numpy.load`, `yaml.load`), and syntax errors under `scripts/`.
- Pattern checks for JS/TS, PowerShell, Ruby, Perl, and shell scripts.
- Hidden Unicode and prompt-injection checks across `SKILL.md`, scripts, markdown, and text data files.
- Automated sync pull requests label executable script modifications as `has-script-changes` for manual review.

## Limits of static scanning

Static checks catch common risky patterns, though they cannot prove a skill is safe. Always read `SKILL.md` and any bundled scripts before enabling a skill from an unfamiliar source, or filter for prompt-only skills (`./scripts/install.sh --search <term> --prompt-only`).

## Reporting a security issue

Please report any of the following as soon as you find them:

- Malicious or suspicious code inside a vendored skill or upstream sync PR.
- Prompt injection, hidden instructions, or credential exfiltration attempts in `SKILL.md` or supporting files.
- A bypass in `scripts/validate-skills.py`, `scripts/sync-skills.py`, or `scripts/install.sh`.
- A license mismatch or non-MIT/Apache-2.0 file bundled inside a skill directory.

### How to report

- For sensitive vulnerabilities or active malicious payloads, use [GitHub Private Vulnerability Reporting](https://github.com/beginwithu/agent-skills/security/advisories/new) on this repository.
- For non-sensitive license mismatches, broken links, or false positives in the scanner, open an issue with the [report a skill issue](https://github.com/beginwithu/agent-skills/issues/new?template=report-issue.yml) form.

Include the exact file path, line numbers, and a short explanation of the risk or reproduction steps.
