#!/usr/bin/env python3
"""
Reproducibly sync curated agent skills from upstream GitHub repositories
defined in manifest.json using git sparse checkout, verify upstream licenses,
normalize frontmatter YAML, isolate per-repo sync failures, prune removed
skills when requested, and regenerate README.md, CATALOG.md, SOURCES.md, and
.claude-plugin/marketplace.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import tomllib  # type: ignore
except ImportError:
    tomllib = None

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "manifest.json"
SKILLS_DIR = ROOT / "skills"

EXECUTABLE_EXTS = {
    ".sh",
    ".bash",
    ".py",
    ".js",
    ".ts",
    ".mjs",
    ".cjs",
    ".ps1",
    ".rb",
    ".pl",
}

LICENSE_PATTERNS: dict[str, re.Pattern[str]] = {
    "MIT": re.compile(
        r"MIT License|Permission is hereby granted,\s*free of charge",
        re.IGNORECASE | re.DOTALL,
    ),
    "Apache-2.0": re.compile(
        r"Apache License[\s,]*(?:Version\s+)?2\.0|https?://www\.apache\.org/licenses/LICENSE-2\.0",
        re.IGNORECASE | re.DOTALL,
    ),
}

COPYLEFT_LICENSE_RE = re.compile(
    r"GNU\s+(?:AFFERO\s+|LESSER\s+)?GENERAL\s+PUBLIC\s+LICENSE"
    r"|\b(?:A|L)?GPL(?:v\d|\s*-?\s*\d(?:\.\d)?)\b"
    r"|Creative Commons Attribution-(?:ShareAlike|NonCommercial|NoDerivatives)"
    r"|\bCC[- ]BY-(?:SA|NC|ND)\b"
    r"|Server Side Public License|\bSSPL\b"
    r"|Business Source License|\bBUSL\b",
    re.IGNORECASE,
)
DISALLOWED_LICENSE_RE = COPYLEFT_LICENSE_RE

NESTED_LICENSE_FILENAMES = {
    "license",
    "license.txt",
    "license.md",
    "copying",
    "copying.txt",
    "copying.md",
    "notice",
    "notice.txt",
    "notice.md",
}

FRONTMATTER_LICENSE_ALLOWLIST: dict[str, str] = {
    "cobrapy": "Upstream K-Dense-AI/claude-scientific-skills repo and skill LICENSE are MIT; frontmatter 'GPL-2.0 license' refers to the external Python cobra library",
}

VALID_TIERS = ("official", "curated", "community")
SAFE_DEST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

IGNORE_PATTERNS = shutil.ignore_patterns(
    ".git",
    ".gitignore",
    ".DS_Store",
    "__pycache__",
    "*.pyc",
    "node_modules",
    ".venv",
    "venv",
)


def run(cmd: list[str], cwd: Path | None = None) -> str:
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res.stdout.strip()


def verify_license_text(text: str, expected_license: str) -> bool:
    if DISALLOWED_LICENSE_RE.search(text):
        return False
    pat = LICENSE_PATTERNS.get(expected_license)
    if pat is None:
        return False
    return bool(pat.search(text))


def scan_nested_licenses(skill_dir: Path, dest_name: str) -> list[str]:
    """Check nested LICENSE/COPYING/NOTICE files, package metadata, and SKILL.md frontmatter for disallowed licenses."""
    issues: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if skill_md.is_file() and dest_name not in FRONTMATTER_LICENSE_ALLOWLIST:
        md_text = skill_md.read_text(encoding="utf-8", errors="replace")
        fm_m = re.match(r"^---\s*\n(.*?)\n---", md_text, re.DOTALL)
        if fm_m:
            lm = re.search(r"(?m)^license:\s*(.+?)\s*$", fm_m.group(1))
            if lm:
                fm_lic = lm.group(1).strip().strip('"').strip("'")
                if DISALLOWED_LICENSE_RE.search(fm_lic):
                    issues.append(
                        f"{dest_name}: SKILL.md frontmatter declares disallowed license '{fm_lic}'"
                    )

    for fpath in skill_dir.rglob("*"):
        if not fpath.is_file():
            continue
        rel = fpath.relative_to(skill_dir)
        if ".git" in rel.parts:
            continue
        rel_s = rel.as_posix()
        fname_lo = fpath.name.lower()

        if len(rel.parts) > 1 and fname_lo in NESTED_LICENSE_FILENAMES:
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            if DISALLOWED_LICENSE_RE.search(txt):
                issues.append(
                    f"{dest_name}: nested license file '{rel_s}' contains disallowed/copyleft license text"
                )
        elif fname_lo == "package.json":
            try:
                pkg = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                pkg = None
            if isinstance(pkg, dict):
                pkg_lic = pkg.get("license")
                if isinstance(pkg_lic, str) and DISALLOWED_LICENSE_RE.search(pkg_lic):
                    issues.append(
                        f"{dest_name}: {rel_s} declares disallowed license '{pkg_lic}'"
                    )
        elif fname_lo == "pyproject.toml":
            raw = fpath.read_text(encoding="utf-8", errors="replace")
            pyproj_lic = ""
            if tomllib is not None:
                try:
                    parsed = tomllib.loads(raw)
                    proj_lic = parsed.get("project", {}).get("license")
                    if isinstance(proj_lic, str):
                        pyproj_lic = proj_lic
                    elif isinstance(proj_lic, dict):
                        pyproj_lic = str(proj_lic.get("text", ""))
                except Exception:
                    pyproj_lic = ""
            else:
                lm = re.search(r'(?m)^license\s*=\s*["\']([^"\']+)["\']', raw)
                if lm:
                    pyproj_lic = lm.group(1)
            if pyproj_lic and DISALLOWED_LICENSE_RE.search(pyproj_lic):
                issues.append(
                    f"{dest_name}: {rel_s} declares disallowed license '{pyproj_lic}'"
                )
    return issues


def filter_sources(
    sources: list[dict],
    repos: list[str] | None = None,
    tiers: list[str] | None = None,
) -> list[dict]:
    """Filter manifest sources by optional repo names and/or source_type tiers."""
    repo_set = set(repos) if repos else None
    tier_set = {t.lower() for t in tiers} if tiers else None
    result: list[dict] = []
    for src in sources:
        if repo_set and src.get("repo") not in repo_set:
            continue
        if tier_set and src.get("source_type", "community").lower() not in tier_set:
            continue
        result.append(src)
    return result


def get_remote_head_sha(repo: str, branch: str) -> str:
    url = f"https://github.com/{repo}.git"
    out = run(["git", "ls-remote", url, f"refs/heads/{branch}"])
    if not out:
        return ""
    return out.splitlines()[0].split()[0].strip()


def source_is_up_to_date(source: dict, remote_sha: str, skills_dir: Path) -> bool:
    pinned = source.get("commit", "")
    if not remote_sha or not pinned or remote_sha != pinned:
        return False
    for entry in source.get("skills", []):
        dest_md = skills_dir / entry["dest"].strip("/") / "SKILL.md"
        if not dest_md.is_file():
            return False
    return True


def has_shebang(fpath: Path) -> bool:
    try:
        with fpath.open("rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


def count_skill_scripts(skill_dir: Path) -> int:
    if not skill_dir.is_dir():
        return 0
    count = 0
    for fpath in skill_dir.rglob("*"):
        if not fpath.is_file() or fpath.is_symlink():
            continue
        rel_parts = fpath.relative_to(skill_dir).parts
        if (
            (rel_parts and rel_parts[0] == "scripts")
            or (fpath.suffix.lower() in EXECUTABLE_EXTS)
            or has_shebang(fpath)
            or os.access(fpath, os.X_OK)
        ):
            count += 1
    return count


def validate_manifest_entry_paths(
    dest_name: str, src_rel: str, repo_root: Path, repo_label: str = ""
) -> Path:
    """Validate manifest dest/src against path traversal and return resolved src_dir."""
    if (
        not dest_name
        or not SAFE_DEST_RE.match(dest_name)
        or ".." in dest_name
        or "/" in dest_name
        or "\\" in dest_name
    ):
        raise RuntimeError(
            f"Unsafe manifest dest name '{dest_name}' in {repo_label or repo_root}"
        )
    if src_rel in ("", "."):
        return repo_root
    if src_rel.startswith("/") or "\\" in src_rel or ".." in Path(src_rel).parts:
        raise RuntimeError(
            f"Unsafe manifest src path '{src_rel}' in {repo_label or repo_root}"
        )
    root_resolved = repo_root.resolve()
    src_dir = (repo_root / src_rel).resolve()
    try:
        src_dir.relative_to(root_resolved)
    except ValueError as exc:
        raise RuntimeError(
            f"Manifest src path '{src_rel}' escapes cloned repository root in {repo_label or repo_root}"
        ) from exc
    return src_dir


def check_no_symlinks(src_dir: Path, label: str = "") -> None:
    """Reject any symlink inside an upstream skill directory before copying."""
    root_resolved = src_dir.resolve()
    for p in src_dir.rglob("*"):
        rel_parts = p.relative_to(src_dir).parts
        if ".git" in rel_parts:
            continue
        if p.is_symlink():
            rel = p.relative_to(src_dir).as_posix()
            raise RuntimeError(
                f"Refusing to sync symlink '{rel}' inside {label or src_dir}"
            )
        try:
            p.resolve().relative_to(root_resolved)
        except ValueError as exc:
            rel = p.relative_to(src_dir).as_posix()
            raise RuntimeError(
                f"Path '{rel}' escapes upstream skill root in {label or src_dir}"
            ) from exc


def replace_skill_dir_atomically(
    src_dir: Path,
    dest_dir: Path,
    dest_name: str,
    root_license: Path | None = None,
) -> None:
    """Stage copy + license + frontmatter normalization in a sibling temp dir, then swap safely."""
    parent = dest_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = parent / f".sync-tmp-{dest_name}"
    bak_dir = parent / f".sync-bak-{dest_name}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    if bak_dir.exists():
        shutil.rmtree(bak_dir)

    try:
        shutil.copytree(src_dir, tmp_dir, ignore=IGNORE_PATTERNS)
        if find_skill_license(tmp_dir) is None and root_license is not None:
            shutil.copy2(root_license, tmp_dir / "LICENSE")
        normalize_frontmatter_name(tmp_dir / "SKILL.md", dest_name)

        had_existing = dest_dir.exists()
        if had_existing:
            dest_dir.rename(bak_dir)
        try:
            tmp_dir.rename(dest_dir)
        except Exception:
            if had_existing and bak_dir.exists() and not dest_dir.exists():
                bak_dir.rename(dest_dir)
            raise
        if bak_dir.exists():
            shutil.rmtree(bak_dir)
    finally:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)


def skill_md_stats(skill_md: Path) -> tuple[int, int]:
    if not skill_md.is_file():
        return (0, 0)
    raw = skill_md.read_bytes()
    lines = len(raw.decode("utf-8", errors="replace").splitlines())
    return (lines, len(raw))


def format_size(lines: int, nbytes: int) -> str:
    kib = nbytes / 1024.0
    return f"{lines}L / {kib:.1f} KiB"


def parse_frontmatter(skill_md: Path) -> tuple[str, str]:
    """Extract (name, description) from YAML frontmatter without external deps."""
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return ("", "")
    fm = m.group(1)

    name = ""
    nm = re.search(r"(?m)^name:\s*(.+?)\s*$", fm)
    if nm:
        name = nm.group(1).strip().strip('"').strip("'")

    desc = ""
    lines = fm.splitlines()
    for i, line in enumerate(lines):
        dm = re.match(r"^description:\s*(.*)$", line)
        if not dm:
            continue
        val = dm.group(1).strip()
        if val in ("|", ">", "|-", ">-", "|+", ">+"):
            block: list[str] = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                elif nxt.strip() == "":
                    block.append("")
                else:
                    break
            desc = " ".join(x for x in block if x).strip()
        elif val:
            desc = val.strip('"').strip("'")
            if (val.startswith('"') and not val.endswith('"')) or (
                val.startswith("'") and not val.endswith("'")
            ):
                block = [val]
                for nxt in lines[i + 1 :]:
                    if re.match(r"^[ \t]+", nxt):
                        block.append(nxt.strip())
                    else:
                        break
                desc = " ".join(block).strip('"').strip("'")
        else:
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                else:
                    break
            desc = " ".join(block).strip().strip('"').strip("'")
        break

    desc = re.sub(r"\s+", " ", desc).strip()
    return (name, desc)


def normalize_frontmatter_name(skill_md: Path, expected_name: str) -> None:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^(---\s*\n)(.*?)(\n---)", text, re.DOTALL)
    if not m:
        return
    prefix, fm, suffix = m.group(1), m.group(2), m.group(3)
    rest = text[m.end() :]
    if re.search(r"(?m)^name:\s*.+$", fm):
        new_fm = re.sub(
            r"(?m)^name:\s*.+$",
            f"name: {expected_name}",
            fm,
            count=1,
        )
    else:
        new_fm = f"name: {expected_name}\n{fm}"

    # Quote any unquoted single-line YAML scalar containing ': ' or trailing ':'
    # to match validate-skills.py across all frontmatter keys.
    fixed_lines: list[str] = []
    for line in new_fm.splitlines():
        km = re.match(r"^([A-Za-z0-9_-]+):\s+(.+)$", line)
        if km:
            val = km.group(2).strip()
            if (
                val not in ("|", ">", "|-", ">-", "|+", ">+")
                and not val.startswith(('"', "'", "[", "{"))
                and (": " in val or val.endswith(":"))
            ):
                escaped = val.replace("\\", "\\\\").replace('"', '\\"')
                line = f'{km.group(1)}: "{escaped}"'
        fixed_lines.append(line)
    new_fm = "\n".join(fixed_lines)

    if new_fm != fm:
        skill_md.write_text(prefix + new_fm + suffix + rest, encoding="utf-8")


def find_root_license(repo_dir: Path) -> Path | None:
    for candidate in (
        "LICENSE",
        "LICENSE.md",
        "LICENSE.txt",
        "COPYING",
        "license",
        "license.txt",
    ):
        p = repo_dir / candidate
        if p.is_file():
            return p
    return None


def find_skill_license(skill_dir: Path) -> Path | None:
    for candidate in ("LICENSE", "LICENSE.txt", "LICENSE.md"):
        p = skill_dir / candidate
        if p.is_file():
            return p
    return None


def sync_source(
    source: dict, local_names: set[str], force_sync: bool = False
) -> tuple[str, str]:
    repo = source["repo"]
    branch = source.get("branch", "main")
    expected_license = source.get("license", "")
    skills = source["skills"]
    url = f"https://github.com/{repo}.git"

    if not force_sync:
        remote_sha = get_remote_head_sha(repo, branch)
        if source_is_up_to_date(source, remote_sha, SKILLS_DIR):
            print(f"[skip] {repo} ({branch}) already up to date @ {remote_sha[:10]}")
            return (remote_sha, source.get("commit_date", ""))

    with tempfile.TemporaryDirectory(prefix="skill-sync-") as tmp:
        tmp_path = Path(tmp) / "repo"
        print(
            f"[sync] Cloning {repo} ({branch}) via sparse checkout ({len(skills)} skills)..."
        )
        run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--no-checkout",
                "--branch",
                branch,
                url,
                str(tmp_path),
            ]
        )
        run(["git", "sparse-checkout", "init", "--no-cone"], cwd=tmp_path)

        sparse_rules = [
            "/LICENSE",
            "/LICENSE.txt",
            "/LICENSE.md",
            "/COPYING",
        ]
        for entry in skills:
            src_rel = entry["src"].strip("/")
            if src_rel in ("", "."):
                sparse_rules.append("/SKILL.md")
            else:
                sparse_rules.append(f"/{src_rel}/")

        sparse_file = tmp_path / ".git" / "info" / "sparse-checkout"
        sparse_file.write_text("\n".join(sparse_rules) + "\n", encoding="utf-8")
        run(["git", "checkout", branch], cwd=tmp_path)

        commit_sha = run(["git", "rev-parse", "HEAD"], cwd=tmp_path)
        commit_date = run(["git", "show", "-s", "--format=%cs", "HEAD"], cwd=tmp_path)
        root_license = find_root_license(tmp_path)

        # Verify upstream root license matches expected permissive license if present
        if root_license is not None:
            lic_text = root_license.read_text(encoding="utf-8", errors="replace")
            if not verify_license_text(lic_text, expected_license):
                raise RuntimeError(
                    f"Upstream root LICENSE in {repo}@{commit_sha[:10]} does not match declared license '{expected_license}'"
                )

        # Stage all skills and verify paths/licenses before mutating skills/
        staged_entries: list[tuple[Path, str]] = []
        for entry in skills:
            raw_dest = entry.get("dest", "")
            raw_src = entry.get("src", "")
            src_rel = raw_src.strip("/")
            dest_name = raw_dest.strip("/")
            if raw_dest != dest_name:
                raise RuntimeError(f"Unsafe manifest dest name '{raw_dest}' in {repo}")
            if dest_name in local_names:
                raise RuntimeError(
                    f"Refusing to overwrite local skill '{dest_name}' from {repo}"
                )
            src_dir = validate_manifest_entry_paths(
                dest_name, src_rel, tmp_path, repo_label=repo
            )
            if not src_dir.is_dir():
                raise RuntimeError(
                    f"Missing upstream skill path '{src_rel}' in {repo}@{commit_sha[:10]}"
                )
            if not (src_dir / "SKILL.md").is_file():
                raise RuntimeError(
                    f"Missing SKILL.md inside '{src_rel}' in {repo}@{commit_sha[:10]}"
                )
            check_no_symlinks(src_dir, label=f"{repo}:{src_rel}")
            skill_lic = find_skill_license(src_dir)
            if skill_lic is not None:
                slic_text = skill_lic.read_text(encoding="utf-8", errors="replace")
                if not verify_license_text(slic_text, expected_license):
                    raise RuntimeError(
                        f"Skill LICENSE in {repo}:{src_rel} does not match declared license '{expected_license}'"
                    )
            elif root_license is None:
                raise RuntimeError(
                    f"No LICENSE file found for {repo}:{src_rel}"
                )
            nested_issues = scan_nested_licenses(src_dir, dest_name)
            if nested_issues:
                raise RuntimeError(
                    f"Disallowed nested/declared license in {repo}:{src_rel}: {'; '.join(nested_issues)}"
                )
            staged_entries.append((src_dir, dest_name))

        for src_dir, dest_name in staged_entries:
            dest_dir = SKILLS_DIR / dest_name
            replace_skill_dir_atomically(src_dir, dest_dir, dest_name, root_license)

        print(f"       -> synced {len(skills)} skills @ {commit_sha[:10]} ({commit_date})")
        return (commit_sha, commit_date)


def prune_untracked_skills(expected_names: set[str]) -> list[str]:
    removed: list[str] = []
    if not SKILLS_DIR.is_dir():
        return removed
    for child in sorted(SKILLS_DIR.iterdir()):
        if child.is_dir() and child.name not in expected_names:
            shutil.rmtree(child)
            removed.append(child.name)
    return removed


def short_desc(text: str, limit: int = 120) -> str:
    text = text.replace("|", "\\|").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def category_anchor(title: str) -> str:
    return re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")


def generate_preset_plugins(
    manifest: dict,
    root: Path = ROOT,
    skills_dir: Path = SKILLS_DIR,
) -> tuple[int, int]:
    """Generate Cursor and Codex marketplaces plus per-preset plugin bundles under plugins/."""
    presets: dict[str, dict] = manifest.get("presets", {})
    skill_licenses: dict[str, str] = {}
    for loc in manifest.get("local_skills", []):
        skill_licenses[loc["dest"]] = loc.get("license", "MIT")
    for src in manifest.get("sources", []):
        lic = src.get("license", "MIT")
        for entry in src.get("skills", []):
            skill_licenses[entry["dest"]] = lic

    plugins_root = root / "plugins"
    plugins_root.mkdir(parents=True, exist_ok=True)

    cursor_entries: list[dict] = []
    codex_entries: list[dict] = []
    expected_plugin_dirs: set[str] = set()
    total_bundled_skills = 0

    for pid, pdata in presets.items():
        plugin_name = f"preset-{pid}"
        title = pdata.get("title", pid)
        desc = pdata.get("description", "")
        valid_skills = [
            sk
            for sk in pdata.get("skills", [])
            if (skills_dir / sk / "SKILL.md").is_file()
        ]
        if not valid_skills:
            continue

        expected_plugin_dirs.add(plugin_name)
        pdir = plugins_root / plugin_name
        pskills_dir = pdir / "skills"
        pskills_dir.mkdir(parents=True, exist_ok=True)

        # Remove stale skills inside this preset bundle and sync each skill cleanly
        expected_skill_names = set(valid_skills)
        for existing in list(pskills_dir.iterdir()):
            if existing.name not in expected_skill_names:
                if existing.is_dir() and not existing.is_symlink():
                    shutil.rmtree(existing)
                else:
                    existing.unlink()

        licenses_used: set[str] = set()
        for sk in valid_skills:
            licenses_used.add(skill_licenses.get(sk, "MIT"))
            src_sk = skills_dir / sk
            check_no_symlinks(src_sk, label=f"preset:{pid}:{sk}")
            dst_sk = pskills_dir / sk
            if dst_sk.exists() or dst_sk.is_symlink():
                if dst_sk.is_dir() and not dst_sk.is_symlink():
                    shutil.rmtree(dst_sk)
                else:
                    dst_sk.unlink()
            shutil.copytree(src_sk, dst_sk, symlinks=False, ignore=IGNORE_PATTERNS)
            total_bundled_skills += 1

        lic_expr = (
            next(iter(licenses_used))
            if len(licenses_used) == 1
            else " OR ".join(sorted(licenses_used))
        )
        keywords = ["agent-skills", "preset", pid] + valid_skills[:4]

        cursor_manifest = {
            "name": plugin_name,
            "displayName": title,
            "description": desc,
            "version": "1.0.0",
            "author": {"name": "beginwithu"},
            "homepage": "https://beginwithu.github.io/agent-skills/",
            "repository": "https://github.com/beginwithu/agent-skills",
            "license": lic_expr,
            "keywords": keywords,
            "skills": "./skills/",
        }
        cdir = pdir / ".cursor-plugin"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "plugin.json").write_text(
            json.dumps(cursor_manifest, indent=2) + "\n", encoding="utf-8"
        )

        codex_manifest = {
            "name": plugin_name,
            "version": "1.0.0",
            "description": desc,
            "author": {
                "name": "beginwithu",
                "url": "https://github.com/beginwithu",
            },
            "homepage": "https://beginwithu.github.io/agent-skills/",
            "repository": "https://github.com/beginwithu/agent-skills",
            "license": lic_expr,
            "keywords": keywords,
            "skills": "./skills/",
            "interface": {
                "displayName": title,
                "shortDescription": short_desc(desc, limit=90),
                "longDescription": desc,
                "developerName": "beginwithu",
                "category": "Developer Tools",
                "capabilities": ["Interactive", "Read", "Write"],
                "websiteURL": "https://beginwithu.github.io/agent-skills/",
                "brandColor": "#10B981",
                "screenshots": [],
            },
        }
        xdir = pdir / ".codex-plugin"
        xdir.mkdir(parents=True, exist_ok=True)
        (xdir / "plugin.json").write_text(
            json.dumps(codex_manifest, indent=2) + "\n", encoding="utf-8"
        )

        cursor_entries.append(
            {
                "name": plugin_name,
                "source": f"plugins/{plugin_name}",
                "description": f"{title}: {desc}",
            }
        )
        codex_entries.append(
            {
                "name": plugin_name,
                "source": {
                    "source": "local",
                    "path": f"./plugins/{plugin_name}",
                },
                "policy": {
                    "installation": "AVAILABLE",
                    "authentication": "ON_INSTALL",
                },
                "category": "Developer Tools",
            }
        )

    # Prune obsolete preset plugin directories
    for existing in list(plugins_root.iterdir()):
        if existing.name not in expected_plugin_dirs:
            if existing.is_dir() and not existing.is_symlink():
                shutil.rmtree(existing)
            else:
                existing.unlink()

    cursor_mp_dir = root / ".cursor-plugin"
    cursor_mp_dir.mkdir(parents=True, exist_ok=True)
    cursor_marketplace = {
        "name": "beginwithu-agent-skills",
        "owner": {"name": "beginwithu"},
        "metadata": {
            "description": f"{len(cursor_entries)} lean MIT/Apache-2.0 starter presets (4 to 6 skills each) from beginwithu/agent-skills.",
        },
        "plugins": cursor_entries,
    }
    (cursor_mp_dir / "marketplace.json").write_text(
        json.dumps(cursor_marketplace, indent=2) + "\n", encoding="utf-8"
    )

    codex_mp_dir = root / ".agents" / "plugins"
    codex_mp_dir.mkdir(parents=True, exist_ok=True)
    codex_marketplace = {
        "name": "beginwithu-agent-skills",
        "interface": {"displayName": "Agent Skills Presets"},
        "plugins": codex_entries,
    }
    (codex_mp_dir / "marketplace.json").write_text(
        json.dumps(codex_marketplace, indent=2) + "\n", encoding="utf-8"
    )

    return (len(cursor_entries), total_bundled_skills)


def generate_docs(manifest: dict) -> None:
    categories: dict[str, str] = manifest["categories"]
    presets: dict[str, dict] = manifest.get("presets", {})
    ref_guides: list[dict] = manifest.get("reference_guides", [])
    by_cat: dict[str, list[dict]] = {k: [] for k in categories}
    all_rows: list[dict] = []

    for loc in manifest.get("local_skills", []):
        dest = loc["dest"]
        sdir = SKILLS_DIR / dest
        skill_md = sdir / "SKILL.md"
        _, desc = parse_frontmatter(skill_md) if skill_md.is_file() else ("", "")
        lines, nbytes = skill_md_stats(skill_md)
        row = {
            "name": dest,
            "category": loc["category"],
            "description": desc,
            "link": f"./skills/{dest}/SKILL.md",
            "repo": "local",
            "tier": "local",
            "src": f"skills/{dest}",
            "commit": "-",
            "license": loc.get("license", "MIT"),
            "scripts": count_skill_scripts(sdir),
            "lines": lines,
            "bytes": nbytes,
        }
        by_cat[loc["category"]].append(row)
        all_rows.append(row)

    for src in manifest.get("sources", []):
        repo = src["repo"]
        commit = src.get("commit", "")
        lic = src.get("license", "UNKNOWN")
        tier = src.get("source_type", "community")
        for entry in src["skills"]:
            dest = entry["dest"]
            sdir = SKILLS_DIR / dest
            skill_md = sdir / "SKILL.md"
            _, desc = parse_frontmatter(skill_md) if skill_md.is_file() else ("", "")
            lines, nbytes = skill_md_stats(skill_md)
            row = {
                "name": dest,
                "category": entry["category"],
                "description": desc,
                "link": f"./skills/{dest}/SKILL.md",
                "repo": repo,
                "tier": tier,
                "src": entry["src"],
                "commit": commit[:10] if commit else "-",
                "license": lic,
                "scripts": count_skill_scripts(sdir),
                "lines": lines,
                "bytes": nbytes,
            }
            by_cat[entry["category"]].append(row)
            all_rows.append(row)

    total_skills = len(all_rows)
    local_count = len(manifest.get("local_skills", []))
    total_sources = len(manifest.get("sources", []))
    tier_order = {"official": 0, "curated": 1, "community": 2}
    sorted_sources = sorted(
        manifest.get("sources", []),
        key=lambda s: (
            tier_order.get(s.get("source_type", "community"), 9),
            -len(s["skills"]),
            s["repo"].lower(),
        ),
    )
    direct_vendor_sources = [
        s for s in sorted_sources if s.get("direct_install") and s.get("skills")
    ]

    # --- Write SOURCES.md ---
    sources_lines = [
        "# Upstream sources and license attribution",
        "",
        "All third-party skills in this repository come from MIT or Apache-2.0 repositories, with their original `LICENSE` files kept inside each skill directory and verified during sync.",
        "",
        "Each upstream repository is tagged `official` (first-party vendor repo), `curated` (focused author collection), or `community` (large multi-domain repo). If you only need fast-moving SDK skills from one vendor, use the direct install command listed below.",
        "",
        "## Upstream repositories",
        "",
        "| Repository | Tier | Branch | Pinned commit | Last synced | License | Skills | Direct install |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |",
    ]
    for src in sorted_sources:
        repo = src["repo"]
        tier = src.get("source_type", "community")
        branch = src.get("branch", "main")
        sha = src.get("commit", "")
        sha_short = (
            f"[`{sha[:10]}`](https://github.com/{repo}/tree/{sha})" if sha else "-"
        )
        date_val = src.get("commit_date") or src.get("synced_at") or "-"
        direct_cell = (
            f"`npx skills add {repo}`" if src.get("direct_install") else "-"
        )
        sources_lines.append(
            f"| [`{repo}`](https://github.com/{repo}) | `{tier}` | `{branch}` | {sha_short} | `{date_val}` | `{src['license']}` | {len(src['skills'])} | {direct_cell} |"
        )

    sources_lines += [
        "",
        "## Per-skill attribution",
        "",
        "| Skill | Category | Tier | Size | Scripts | Upstream source | Upstream path | Commit | License |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in sorted(all_rows, key=lambda r: r["name"]):
        if row["repo"] == "local":
            repo_cell = "Local (`beginwithu/agent-skills`)"
        else:
            repo_cell = f"[`{row['repo']}`](https://github.com/{row['repo']})"
        script_cell = f"`scripts ({row['scripts']})`" if row["scripts"] else "prompt"
        size_cell = format_size(row["lines"], row["bytes"])
        sources_lines.append(
            f"| [`{row['name']}`]({row['link']}) | `{row['category']}` | `{row['tier']}` | `{size_cell}` | {script_cell} | {repo_cell} | `{row['src']}` | `{row['commit']}` | `{row['license']}` |"
        )

    (ROOT / "SOURCES.md").write_text("\n".join(sources_lines) + "\n", encoding="utf-8")

    # --- Write CATALOG.md (full per-category tables) ---
    catalog_lines = [
        "# Full skill catalog",
        "",
        f"{total_skills} installable `SKILL.md` skills across {len(categories)} categories. See [README.md](./README.md) for quick install commands, lean presets, and direct vendor installs.",
        "",
        "## Categories",
        "",
        "| Category | ID | Skills |",
        "| :--- | :--- | :---: |",
    ]
    for cat_id, cat_title in categories.items():
        anchor = category_anchor(cat_title)
        catalog_lines.append(
            f"| [{cat_title}](#{anchor}) | `{cat_id}` | {len(by_cat[cat_id])} |"
        )

    for cat_id, cat_title in categories.items():
        rows = sorted(by_cat[cat_id], key=lambda r: r["name"])
        catalog_lines += [
            "",
            f"## {cat_title}",
            "",
            "| Skill | Description | Source | Tier | Size | Scripts | License |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in rows:
            src_label = (
                "local"
                if r["repo"] == "local"
                else f"[`{r['repo']}`](https://github.com/{r['repo']})"
            )
            script_label = f"`scripts ({r['scripts']})`" if r["scripts"] else "prompt"
            size_label = format_size(r["lines"], r["bytes"])
            catalog_lines.append(
                f"| [`{r['name']}`]({r['link']}) | {short_desc(r['description'])} | {src_label} | `{r['tier']}` | `{size_label}` | {script_label} | `{r['license']}` |"
            )

    (ROOT / "CATALOG.md").write_text("\n".join(catalog_lines) + "\n", encoding="utf-8")

    # --- Write compact README.md ---
    readme_lines = [
        "# Agent Skills Collection",
        "",
        f"[![Web Catalog](https://img.shields.io/badge/Web_Catalog-Browse_&_Search-4f46e5?style=for-the-badge&labelColor=21262d&logo=googlechrome&logoColor=white)](https://beginwithu.github.io/agent-skills/) "
        f"[![Skills](https://img.shields.io/badge/Skills-{total_skills}-30363d?style=for-the-badge&labelColor=21262d&logo=markdown&logoColor=a5b4fc)](./CATALOG.md) "
        f"[![Sources](https://img.shields.io/badge/Sources-{total_sources}-30363d?style=for-the-badge&labelColor=21262d&logo=git&logoColor=38bdf8)](./SOURCES.md) "
        "[![License](https://img.shields.io/badge/License-MIT_%2F_Apache--2.0-30363d?style=for-the-badge&labelColor=21262d&logo=opensourceinitiative&logoColor=34d399)](./LICENSE) "
        "[![Stars](https://img.shields.io/github/stars/beginwithu/agent-skills?style=for-the-badge&label=Stars&labelColor=21262d&color=30363d&logo=github&logoColor=fbbf24)](https://github.com/beginwithu/agent-skills/stargazers)",
        "",
        f"{total_skills} installable open-source `SKILL.md` skills collected from {total_sources} MIT and Apache-2.0 repositories, plus {local_count} local {'one' if local_count == 1 else 'ones'}. Every skill passes automated static security and license checks, carries an `official`, `curated`, or `community` source tier, and installs individually or through 4 to 6 skill starter presets to keep agent context lean.",
        "",
        "Works with Antigravity, Claude Code, OpenAI Codex, Cursor, Gemini CLI, and other agents that follow the [Agent Skills](https://agentskills.io) format. Browse and filter every skill in the [interactive web catalog](https://beginwithu.github.io/agent-skills/) or in [CATALOG.md](./CATALOG.md).",
        "",
        "![Terminal demo showing search, inspect, and lean preset installation](./assets/terminal-demo.svg)",
        "",
        "## How this catalog is organized",
        "",
        "- Every third-party skill is MIT or Apache-2.0, keeps its original `LICENSE` file (checked automatically during sync and CI), and is pinned to an upstream commit SHA and sync date in [manifest.json](./manifest.json) and [SOURCES.md](./SOURCES.md).",
        "- Sources are grouped into three tiers: `official` (vendor repos such as Microsoft, Cloudflare, Stripe, Supabase, Sentry, Docker, and Anthropic), `curated` (focused author collections), and `community` (large multi-domain repos), plus `local`.",
        "- [CATALOG.md](./CATALOG.md) and the [web catalog](https://beginwithu.github.io/agent-skills/) list every skill with its tier, `SKILL.md` size (lines and KiB), and whether it is `prompt` only or bundles executable `scripts (N)`.",
        "- Start with a 4 to 6 skill preset or pick individual skills. Having more than 10 active skills (including already installed ones) or overwriting non-symlink directories requires `--force` in `./scripts/install.sh`.",
        "",
        "## Start here: lean presets",
        "",
        "Loading dozens of overlapping skills into `~/.claude/skills` (or another agent folder) bloats context and makes descriptions compete for trigger priority. Start with one small preset below, or pick a few individual skills in the [web catalog](https://beginwithu.github.io/agent-skills/).",
        "",
        "In Claude Code, run `/plugin marketplace add beginwithu/agent-skills` once, then install a preset without cloning this repository. On other agents, install individual skills with `npx skills add beginwithu/agent-skills --skill <name>` or use `./scripts/install.sh` after cloning.",
        "",
        "| Preset | Skills | Covers | Claude Code (no clone) | Local (`install.sh`) |",
        "| :--- | :---: | :--- | :--- | :--- |",
    ]
    for pid, pdata in presets.items():
        pskills = pdata.get("skills", [])
        readme_lines.append(
            f"| `preset-{pid}` | {len(pskills)} | {pdata.get('description', '')} | `/plugin install preset-{pid}@beginwithu-agent-skills` | `./scripts/install.sh --target claude --preset {pid}` |"
        )

    readme_lines += [
        "",
        "## Example workflow: what a preset changes",
        "",
        "With `preset-core-swe` active (6 skills, no overlapping duplicates), asking an agent to fix a flaky bug or add a new endpoint follows an explicit loop instead of jumping straight to guesses:",
        "",
        "1. `spec-driven-development` frames the scope and edge cases before editing code.",
        "2. `test-driven-development` writes a failing reproduction test first.",
        "3. `systematic-debugging` traces the root cause before applying a fix.",
        "4. `code-review-and-quality` and `verification-before-completion` run fresh checks and verify output before reporting done.",
        "",
        "## How to choose skills",
        "",
        "- Pick `official` skills first for vendor SDKs and cloud platforms (Cloudflare, Stripe, Supabase, Prisma, Sentry, Docker, Microsoft Azure).",
        "- Pick `curated` skills for general engineering workflows (debugging, planning, React performance, API design).",
        "- Filter by `--prompt-only` (or the Prompt only filter on the web catalog) when you want Markdown instructions with zero executable scripts.",
        "- Avoid enabling multiple skills from the same overlap group. Running `./scripts/install.sh --info <name>` shows overlap warnings, estimated token size, and bundled scripts before you install.",
        "",
        "## Quick install",
        "",
        "### Option 1: Universal Skills CLI (`npx skills`, no clone)",
        "",
        "Install one skill at a time without cloning the full repository, or open the interactive picker to browse:",
        "",
        "```bash",
        "# Install a single skill (recommended)",
        "npx skills add beginwithu/agent-skills --skill systematic-debugging",
        "",
        "# Or browse interactively",
        "npx skills add beginwithu/agent-skills",
        "```",
        "",
        "### Option 2: Local installer (`install.sh`)",
        "",
        "Clone the repo, search or inspect skills first, then symlink (default) or copy only what you use. Supported targets: `claude`, `antigravity`, `codex`, `cursor`, `gemini`, or `--dir <path>`. Requires Bash (native on Linux and macOS; use WSL or Git Bash on Windows, or use `npx skills` above).",
        "",
        "```bash",
        "git clone https://github.com/beginwithu/agent-skills.git",
        "cd agent-skills",
        "",
        "# Search with optional --tier, --category, or --prompt-only filters, then inspect before installing",
        "./scripts/install.sh --search postgres --tier official",
        "./scripts/install.sh --info webapp-testing",
        "",
        "# Install a lean 4-6 skill starter preset",
        "./scripts/install.sh --list-presets",
        "./scripts/install.sh --target claude --preset core-swe",
        "",
        "# Install individual skills into Claude Code, Antigravity, Codex, Cursor, or Gemini CLI",
        "./scripts/install.sh --target claude --skill spec-driven-development --skill systematic-debugging",
        "./scripts/install.sh --target cursor --skill react-patterns --skill web-perf",
        "./scripts/install.sh --target gemini --skill api-and-interface-design --skill supabase-postgres-best-practices",
        "",
        "# Check installed skills (including copied-skill drift and local edits) or remove one later",
        "./scripts/install.sh --target claude --status",
        "./scripts/install.sh --target claude --uninstall systematic-debugging",
        "",
        "# Copy into a project-local skills directory instead of symlinking (records provenance and file digests in .agent-skills-lock.json)",
        "./scripts/install.sh --dir /path/to/project/.agents/skills --copy --skill web-perf",
        "",
        "# Refresh clean --copy installs after git pull (keeps locally edited copies and prints proposed diffs)",
        "./scripts/install.sh --dir /path/to/project/.agents/skills --update",
        "",
        "# Exceeding 10 total active skills or overwriting custom folders requires --force",
        "./scripts/install.sh --target claude --category server-maintenance --force",
        "```",
        "",
        "### Option 3: Plugin marketplaces (Claude Code, Cursor, and Codex)",
        "",
        "This repository publishes native plugin marketplaces for all three clients:",
        "",
        "- Claude Code (`.claude-plugin/marketplace.json`): includes all 5 lean `preset-*` packs plus 12 full category plugins. Install one lean preset first instead of loading a full category.",
        "- Cursor (`.cursor-plugin/marketplace.json`): publishes the 5 lean `preset-*` packs under `plugins/` for Team and custom GitHub marketplaces.",
        "- OpenAI Codex (`.agents/plugins/marketplace.json`): publishes the same 5 lean `preset-*` packs under `plugins/`.",
        "",
        "```bash",
        "# Claude Code",
        "/plugin marketplace add beginwithu/agent-skills",
        "/plugin install preset-core-swe@beginwithu-agent-skills",
        "",
        "# OpenAI Codex",
        "codex plugin marketplace add beginwithu/agent-skills",
        "```",
        "",
        "In Cursor, add `https://github.com/beginwithu/agent-skills` as a GitHub plugin marketplace source to install any of the 5 `preset-*` plugins, or use `npx skills add beginwithu/agent-skills --skill <name>` for single skills.",
        "",
        "## Official vendor repos",
        "",
        "Vendored skills in this repository update through scheduled per-tier sync pull requests (twice a week for official vendor repos, weekly for curated and community repos). If you only need skills for one fast-moving SDK or cloud platform, installing directly from the vendor repository keeps you closer to upstream changes.",
        "",
        "| Vendor repository | Skills here | Last synced | Direct install |",
        "| :--- | :---: | :--- | :--- |",
    ]
    for src in direct_vendor_sources:
        repo = src["repo"]
        date_val = src.get("commit_date") or src.get("synced_at") or "-"
        readme_lines.append(
            f"| [`{repo}`](https://github.com/{repo}) | {len(src['skills'])} | `{date_val}` | `npx skills add {repo}` |"
        )

    readme_lines += [
        "",
        "## Security checks and manual review",
        "",
        "`scripts/validate-skills.py` runs static checks on every commit and sync PR: strict PyYAML frontmatter parsing, recursive `LICENSE` and package-metadata checks against `manifest.json`, symlink rejection, local link checks, and a 5 MiB file size cap. For security, it detects executable scripts by folder, extension, shebang, or `+x` bit, inspects Python AST (dynamic `eval`/`exec`, `getattr`, `os.system`/`popen`/`exec*`/`spawn*`, `pty.spawn`, `asyncio.create_subprocess_shell`, unsafe `subprocess` calls, unsafe deserialization via `pickle`/`marshal`/`joblib`/`dill`/`shelve`/`torch.load`/`numpy.load`/`yaml.load`, and `SyntaxError` under `scripts/`), checks JS/TS/PowerShell/Ruby/Perl/shell patterns, and scans `SKILL.md`, scripts, markdown, and text data files for hidden Unicode and prompt-injection strings.",
        "",
        "Static checks catch common risky patterns, though they cannot guarantee a skill is safe. Read `SKILL.md` and any bundled `scripts/` before enabling a skill from an unfamiliar source, or run `./scripts/install.sh --info <name>` to inspect size, freshness, scripts, and remote install commands first. See [SECURITY.md](./SECURITY.md) to report a compromised upstream skill, license mismatch, or scanner bypass.",
        "",
        "## Catalog overview",
        "",
        "Browse the full per-skill tables (with tier, size, and script counts) in the [web catalog](https://beginwithu.github.io/agent-skills/) or in [CATALOG.md](./CATALOG.md):",
        "",
        "| Category | ID | Skills |",
        "| :--- | :--- | :---: |",
    ]
    for cat_id, cat_title in categories.items():
        anchor = category_anchor(cat_title)
        readme_lines.append(
            f"| [{cat_title}](./CATALOG.md#{anchor}) | `{cat_id}` | {len(by_cat[cat_id])} |"
        )

    if ref_guides:
        readme_lines += [
            "",
            "## Local reference guides",
            "",
            "Standalone reference notes stored outside `skills/` (not counted as installable `SKILL.md` skills):",
            "",
        ]
        for rg in ref_guides:
            readme_lines.append(
                f"- [`{rg['name']}`](./{rg['path']}/): {rg.get('description', '')}"
            )

    readme_lines += [
        "",
        "## Upstream updates and validation",
        "",
        "Every third-party skill is tracked in [manifest.json](./manifest.json) with its upstream repo, path, tier, pinned commit SHA, and sync date.",
        "",
        "Sync upstream skills with git sparse checkout (verifies root and nested `LICENSE` files, normalizes frontmatter YAML, updates pinned SHAs only when commits change, and isolates per-repo errors):",
        "",
        "```bash",
        "python3 scripts/sync-skills.py",
        "# Sync one tier (official, curated, or community):",
        "python3 scripts/sync-skills.py --tier official",
        "# Sync one upstream repository:",
        "python3 scripts/sync-skills.py --repo obra/superpowers",
        "# Regenerate docs and remove folders dropped from manifest.json:",
        "python3 scripts/sync-skills.py --docs-only --prune",
        "```",
        "",
        "Run the validator, static site builder, and automated test suite locally:",
        "",
        "```bash",
        "python3 scripts/build-site-data.py",
        "python3 scripts/validate-skills.py",
        "python3 -m unittest discover -s tests -v",
        "```",
        "",
        "The workflow in [`.github/workflows/sync-upstream.yml`](./.github/workflows/sync-upstream.yml) runs on a staggered per-tier schedule (`official` on Monday and Thursday, `curated` on Tuesday, `community` on Wednesday, plus manual dispatch) to open separate pull requests without parallel merge conflicts. Each PR includes upstream compare links, `has-script-changes` or `prompt-only-sync` labels, per-script diff stats, and any repositories that failed to sync.",
        "",
        "## Contributing",
        "",
        "Want to add a useful MIT or Apache-2.0 skill?",
        "- Quickest path: open a [skill request issue](https://github.com/beginwithu/agent-skills/issues/new?template=request-skill.yml) with the upstream repository URL and license.",
        "- Direct PR path: add the upstream repository (`source_type`, `license`, `skills`) to [manifest.json](./manifest.json), run `python3 scripts/sync-skills.py`, `python3 scripts/validate-skills.py`, and `python3 -m unittest discover -s tests -v`, then open a pull request.",
        "",
        "See [SOURCES.md](./SOURCES.md) for pinned commit SHAs, sync dates, and per-skill license attribution.",
    ]

    (ROOT / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")

    # --- Write .claude-plugin/marketplace.json (lean presets first, then categories) ---
    plugins = []
    for pid, pdata in presets.items():
        skill_paths = [
            f"./skills/{sk}"
            for sk in pdata.get("skills", [])
            if (SKILLS_DIR / sk / "SKILL.md").is_file()
        ]
        if not skill_paths:
            continue
        plugins.append(
            {
                "name": f"preset-{pid}",
                "description": f"[Preset] {pdata.get('title', pid)}: {pdata.get('description', '')}",
                "source": "./",
                "skills": skill_paths,
            }
        )

    cat_plugin_count = 0
    for cat_id, cat_title in categories.items():
        skill_paths = sorted(
            f"./skills/{r['name']}"
            for r in by_cat[cat_id]
            if (SKILLS_DIR / r["name"] / "SKILL.md").is_file()
        )
        if not skill_paths:
            continue
        cat_plugin_count += 1
        plugins.append(
            {
                "name": cat_id,
                "description": cat_title,
                "source": "./",
                "skills": skill_paths,
            }
        )

    marketplace = {
        "name": "beginwithu-agent-skills",
        "owner": {"name": "beginwithu"},
        "metadata": {
            "description": f"{total_skills} MIT/Apache-2.0 open-source Agent Skills with automated static checks, grouped into {len(presets)} lean presets and {cat_plugin_count} categories.",
            "pluginRoot": "./",
        },
        "plugins": plugins,
    }
    mp_dir = ROOT / ".claude-plugin"
    mp_dir.mkdir(parents=True, exist_ok=True)
    (mp_dir / "marketplace.json").write_text(
        json.dumps(marketplace, indent=2) + "\n", encoding="utf-8"
    )
    preset_bundle_count, bundled_skill_count = generate_preset_plugins(manifest)
    print(
        f"[docs] Generated README.md, CATALOG.md, SOURCES.md, Claude/Cursor/Codex marketplaces, "
        f"and {preset_bundle_count} preset plugin bundles ({bundled_skill_count} skills bundled; "
        f"{total_skills} total skills, {cat_plugin_count} category groups)."
    )


def apply_sync_result(src: dict, new_sha: str, commit_date: str, today_utc: str) -> bool:
    """Update pinned commit metadata only when upstream SHA actually changed."""
    old_sha = src.get("commit", "")
    changed = False
    if new_sha != old_sha:
        src["commit"] = new_sha
        src["commit_date"] = commit_date
        src["synced_at"] = today_utc
        changed = True
    else:
        if commit_date and not src.get("commit_date"):
            src["commit_date"] = commit_date
            changed = True
        if not src.get("synced_at"):
            src["synced_at"] = today_utc
            changed = True
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync curated skills from manifest.json"
    )
    parser.add_argument(
        "--docs-only",
        action="store_true",
        help="Skip git fetching and only regenerate README.md, CATALOG.md, SOURCES.md, and marketplace.json",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Delete directories in skills/ that are no longer listed in manifest.json",
    )
    parser.add_argument(
        "--repo",
        action="append",
        help="Only sync specific upstream repo(s), e.g. --repo obra/superpowers",
    )
    parser.add_argument(
        "--tier",
        action="append",
        choices=VALID_TIERS,
        help="Only sync upstream repo(s) in specific tier(s): official, curated, or community",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue syncing remaining repos if one fails and exit 0 when at least one repo succeeds",
    )
    parser.add_argument(
        "--failure-report",
        help="Optional JSON path to record failed upstream repositories",
    )
    parser.add_argument(
        "--force-sync",
        action="store_true",
        help="Re-clone and copy upstream skills even when remote HEAD matches pinned commit",
    )
    args = parser.parse_args(argv)

    original_text = MANIFEST_PATH.read_text(encoding="utf-8")
    manifest = json.loads(original_text)
    local_names = {x["dest"] for x in manifest.get("local_skills", [])}

    known_repos = {src["repo"] for src in manifest.get("sources", [])}
    if args.repo:
        unknown_repos = [r for r in args.repo if r not in known_repos]
        if unknown_repos:
            print(
                f"ERROR: unknown upstream repo(s) not listed in manifest.json: {', '.join(unknown_repos)}",
                file=sys.stderr,
            )
            return 2

    seen: set[str] = set(local_names)
    for src in manifest.get("sources", []):
        for entry in src["skills"]:
            d = entry["dest"]
            if d in seen:
                raise RuntimeError(
                    f"Duplicate destination skill name in manifest.json: {d}"
                )
            seen.add(d)

    SKILLS_DIR.mkdir(parents=True, exist_ok=True)

    failures: list[dict[str, str]] = []
    succeeded = 0
    manifest_changed = False

    if not args.docs_only:
        today_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        selected_sources = filter_sources(
            manifest.get("sources", []), repos=args.repo, tiers=args.tier
        )
        for src in selected_sources:
            repo = src["repo"]
            try:
                sha, commit_date = sync_source(
                    src, local_names, force_sync=args.force_sync
                )
                if apply_sync_result(src, sha, commit_date, today_utc):
                    manifest_changed = True
                succeeded += 1
            except Exception as exc:
                print(f"[error] Failed to sync {repo}: {exc}", file=sys.stderr)
                failures.append({"repo": repo, "error": str(exc)})

        if manifest_changed:
            MANIFEST_PATH.write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )

    if args.failure_report:
        Path(args.failure_report).write_text(
            json.dumps(failures, indent=2) + "\n", encoding="utf-8"
        )

    if args.prune:
        removed = prune_untracked_skills(seen)
        print(f"[prune] Removed {len(removed)} untracked skill directory(ies).")

    generate_docs(manifest)

    if failures:
        print(
            f"[summary] {succeeded} repo(s) synced, {len(failures)} repo(s) failed.",
            file=sys.stderr,
        )
        if not args.continue_on_error or succeeded == 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
