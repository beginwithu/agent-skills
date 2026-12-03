#!/usr/bin/env python3
"""
Provenance and full-folder content digest helpers for `scripts/install.sh --copy`.

Stores a lockfile (`<target_dir>/.agent-skills-lock.json`) at the target skills
directory root so copied skill folders stay identical to their source trees
without injecting extra files inside individual skill directories.
"""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

LOCK_FILENAME = ".agent-skills-lock.json"
LOCK_SCHEMA_VERSION = 1
IGNORED_DIR_NAMES = {"__pycache__"}
IGNORED_FILE_NAMES = {".DS_Store"}


def lockfile_path(target_dir: Path) -> Path:
    return target_dir / LOCK_FILENAME


def hash_skill_tree(skill_dir: Path) -> tuple[dict[str, str], str]:
    """Return (relpath -> digest map, combined tree_sha256) for every file in skill_dir."""
    files: dict[str, str] = {}
    if not skill_dir.is_dir():
        return files, hashlib.sha256(b"").hexdigest()

    entries = sorted(skill_dir.rglob("*"), key=lambda p: p.relative_to(skill_dir).as_posix())
    for p in entries:
        rel = p.relative_to(skill_dir)
        if any(part in IGNORED_DIR_NAMES for part in rel.parts):
            continue
        if rel.name in IGNORED_FILE_NAMES:
            continue
        rel_key = rel.as_posix()
        if p.is_symlink():
            try:
                target = os.readlink(p)
            except OSError:
                target = "<unreadable>"
            files[rel_key] = f"symlink:{target}"
        elif p.is_file():
            h = hashlib.sha256()
            with p.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            files[rel_key] = h.hexdigest()

    canonical = "\n".join(f"{k}:{v}" for k, v in sorted(files.items())).encode("utf-8")
    tree_sha = hashlib.sha256(canonical).hexdigest()
    return files, tree_sha


def diff_file_maps(
    base_files: dict[str, str],
    current_files: dict[str, str],
) -> tuple[list[str], list[str], list[str]]:
    """Return (modified, added, removed) relative file path lists."""
    base_keys = set(base_files.keys())
    curr_keys = set(current_files.keys())
    modified = sorted(k for k in (base_keys & curr_keys) if base_files[k] != current_files[k])
    added = sorted(curr_keys - base_keys)
    removed = sorted(base_keys - curr_keys)
    return modified, added, removed


def load_lockfile(target_dir: Path) -> dict[str, Any]:
    path = lockfile_path(target_dir)
    if not path.is_file():
        return {"schema_version": LOCK_SCHEMA_VERSION, "skills": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("skills"), dict):
            return raw
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"[warn] Could not read {path}: {exc}. Treating lockfile as empty.",
            file=sys.stderr,
        )
    return {"schema_version": LOCK_SCHEMA_VERSION, "skills": {}}


def save_lockfile(target_dir: Path, data: dict[str, Any]) -> None:
    path = lockfile_path(target_dir)
    skills = data.get("skills", {})
    if not skills:
        if path.exists() or path.is_symlink():
            path.unlink()
        return

    target_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": LOCK_SCHEMA_VERSION,
        "skills": {k: skills[k] for k in sorted(skills.keys())},
    }
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".agent-skills-lock.", suffix=".tmp", dir=str(target_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_manifest_provenance(manifest: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Map skill name -> provenance metadata from manifest.json."""
    out: dict[str, dict[str, str]] = {}
    for loc in manifest.get("local_skills", []):
        out[loc["dest"]] = {
            "repo": "local",
            "tier": "local",
            "commit": "local",
            "commit_date": "",
            "synced_at": "",
        }
    for src in manifest.get("sources", []):
        repo = src.get("repo", "")
        tier = src.get("source_type", "community")
        commit = src.get("commit", "")
        commit_date = src.get("commit_date", "")
        synced_at = src.get("synced_at", "")
        for entry in src.get("skills", []):
            out[entry["dest"]] = {
                "repo": repo,
                "tier": tier,
                "commit": commit,
                "commit_date": commit_date,
                "synced_at": synced_at,
            }
    return out


def make_lock_entry(
    skill_dir: Path,
    provenance: dict[str, str],
    installed_at: str | None = None,
) -> dict[str, Any]:
    files, tree_sha = hash_skill_tree(skill_dir)
    ts = installed_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "repo": provenance.get("repo", ""),
        "commit": provenance.get("commit", ""),
        "commit_date": provenance.get("commit_date", ""),
        "synced_at": provenance.get("synced_at", ""),
        "installed_at": ts,
        "tree_sha256": tree_sha,
        "files": files,
    }


def inspect_copied_skill(
    skill_name: str,
    local_dir: Path,
    repo_dir: Path,
    lock_entry: dict[str, Any],
) -> dict[str, Any]:
    """Classify a lockfile-tracked copy as ok, outdated, edited, conflict, or removed-upstream."""
    recorded_files = lock_entry.get("files") or {}
    disk_files, disk_tree = hash_skill_tree(local_dir)
    local_mod, local_add, local_del = diff_file_maps(recorded_files, disk_files)
    is_edited = bool(local_mod or local_add or local_del)

    repo_exists = repo_dir.is_dir() and (repo_dir / "SKILL.md").is_file()
    if not repo_exists:
        return {
            "status": "copy:removed-upstream",
            "is_edited": is_edited,
            "is_outdated": False,
            "repo_exists": False,
            "local_changes": (local_mod, local_add, local_del),
            "repo_changes": ([], [], []),
            "disk_files": disk_files,
            "repo_files": {},
            "disk_tree": disk_tree,
            "repo_tree": "",
        }

    repo_files, repo_tree = hash_skill_tree(repo_dir)
    repo_mod, repo_add, repo_del = diff_file_maps(recorded_files, repo_files)
    is_outdated = bool(repo_mod or repo_add or repo_del)

    if is_edited and is_outdated:
        status = "copy:conflict"
    elif is_edited:
        status = "copy:edited"
    elif is_outdated:
        status = "copy:outdated"
    else:
        status = "copy:ok"

    return {
        "status": status,
        "is_edited": is_edited,
        "is_outdated": is_outdated,
        "repo_exists": True,
        "local_changes": (local_mod, local_add, local_del),
        "repo_changes": (repo_mod, repo_add, repo_del),
        "disk_files": disk_files,
        "repo_files": repo_files,
        "disk_tree": disk_tree,
        "repo_tree": repo_tree,
    }


def format_change_list(changes: tuple[list[str], list[str], list[str]], limit: int = 8) -> str:
    modified, added, removed = changes
    items: list[str] = []
    items.extend(f"M {p}" for p in modified)
    items.extend(f"A {p}" for p in added)
    items.extend(f"D {p}" for p in removed)
    if len(items) <= limit:
        return ", ".join(items)
    return ", ".join(items[:limit]) + f" (+{len(items) - limit} more)"


def _read_text_lines(path: Path) -> list[str] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw:
        return None
    try:
        return raw.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def build_proposed_diff(
    skill_name: str,
    local_dir: Path,
    repo_dir: Path,
    disk_files: dict[str, str],
    repo_files: dict[str, str],
    max_lines: int = 120,
) -> list[str]:
    """Produce a concise unified diff from local_dir -> repo_dir across all differing files."""
    all_keys = sorted(set(disk_files.keys()) | set(repo_files.keys()))
    lines: list[str] = []
    for rel in all_keys:
        if disk_files.get(rel) == repo_files.get(rel):
            continue
        lp = local_dir / rel
        rp = repo_dir / rel
        l_exists = rel in disk_files
        r_exists = rel in repo_files
        l_lines = _read_text_lines(lp) if l_exists else []
        r_lines = _read_text_lines(rp) if r_exists else []
        if l_lines is None or r_lines is None:
            lines.append(f"Binary or symlink differs: {skill_name}/{rel}")
            continue
        diff_iter = difflib.unified_diff(
            l_lines,
            r_lines,
            fromfile=f"local/{skill_name}/{rel}",
            tofile=f"repo/{skill_name}/{rel}",
            n=2,
        )
        for dline in diff_iter:
            lines.append(dline.rstrip("\n"))

    if len(lines) > max_lines:
        extra = len(lines) - max_lines
        return lines[:max_lines] + [f"... (+{extra} more diff lines omitted)"]
    return lines
