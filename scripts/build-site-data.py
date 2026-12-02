#!/usr/bin/env python3
"""
Build site/catalog.json for the static GitHub Pages skill catalog from
manifest.json and skills/*/SKILL.md using only the Python standard library.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "manifest.json"
SKILLS_DIR = ROOT / "skills"
DEFAULT_OUTPUT = ROOT / "site" / "catalog.json"
REPO_SLUG = "beginwithu/agent-skills"


def _load_sync_module():
    sync_path = ROOT / "scripts" / "sync-skills.py"
    spec = importlib.util.spec_from_file_location("sync_skills_helper", str(sync_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {sync_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_catalog_data(
    manifest: dict,
    skills_dir: Path = SKILLS_DIR,
    repo_slug: str = REPO_SLUG,
) -> dict:
    sync_mod = _load_sync_module()
    categories_map: dict[str, str] = manifest.get("categories", {})
    presets_map: dict[str, dict] = manifest.get("presets", {})

    cat_counts: dict[str, int] = {cid: 0 for cid in categories_map}
    tier_counts: dict[str, int] = {
        "official": 0,
        "curated": 0,
        "community": 0,
        "local": 0,
    }
    skills: list[dict] = []

    def _add_skill(
        dest: str,
        category: str,
        tier: str,
        repo: str,
        src_path: str,
        commit: str,
        last_synced: str,
        license_id: str,
    ) -> None:
        sdir = skills_dir / dest
        skill_md = sdir / "SKILL.md"
        _, desc = (
            sync_mod.parse_frontmatter(skill_md) if skill_md.is_file() else ("", "")
        )
        desc = desc.replace('\\"', '"')
        lines, nbytes = sync_mod.skill_md_stats(skill_md)
        scripts_count = sync_mod.count_skill_scripts(sdir)
        size_label = sync_mod.format_size(lines, nbytes)

        if category in cat_counts:
            cat_counts[category] += 1
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

        skills.append(
            {
                "name": dest,
                "category": category,
                "description": desc,
                "tier": tier,
                "repo": repo,
                "src": src_path,
                "commit": commit[:10] if commit and commit != "-" else "",
                "last_synced": last_synced,
                "license": license_id,
                "scripts": scripts_count,
                "lines": lines,
                "bytes": nbytes,
                "size_label": size_label,
                "github_url": f"https://github.com/{repo_slug}/blob/main/skills/{dest}/SKILL.md",
            }
        )

    for loc in manifest.get("local_skills", []):
        dest = loc["dest"]
        _add_skill(
            dest=dest,
            category=loc["category"],
            tier="local",
            repo="local",
            src_path=f"skills/{dest}",
            commit="",
            last_synced="",
            license_id=loc.get("license", "MIT"),
        )

    tier_order = {"official": 0, "curated": 1, "community": 2, "local": 3}
    sources = manifest.get("sources", [])
    for src in sources:
        repo = src["repo"]
        tier = src.get("source_type", "community")
        commit = src.get("commit", "")
        last_synced = src.get("commit_date") or src.get("synced_at") or ""
        lic = src.get("license", "MIT")
        for entry in src.get("skills", []):
            _add_skill(
                dest=entry["dest"],
                category=entry["category"],
                tier=tier,
                repo=repo,
                src_path=entry["src"],
                commit=commit,
                last_synced=last_synced,
                license_id=lic,
            )

    skills.sort(key=lambda r: (tier_order.get(r["tier"], 9), r["name"].lower()))

    categories = [
        {
            "id": cid,
            "title": title,
            "count": cat_counts.get(cid, 0),
        }
        for cid, title in categories_map.items()
    ]

    presets = []
    for pid, pdata in presets_map.items():
        presets.append(
            {
                "id": pid,
                "plugin_name": f"preset-{pid}",
                "title": pdata.get("title", pid),
                "description": pdata.get("description", ""),
                "skills": list(pdata.get("skills", [])),
            }
        )

    official_repos = []
    for src in sorted(
        sources,
        key=lambda s: (-len(s.get("skills", [])), s["repo"].lower()),
    ):
        if src.get("direct_install") and src.get("skills"):
            official_repos.append(
                {
                    "repo": src["repo"],
                    "count": len(src["skills"]),
                    "last_synced": src.get("commit_date") or src.get("synced_at") or "",
                    "license": src.get("license", "MIT"),
                    "direct_install": f"npx skills add {src['repo']}",
                }
            )

    with_scripts = sum(1 for s in skills if s["scripts"] > 0)
    prompt_only = len(skills) - with_scripts

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "repo": repo_slug,
        "stats": {
            "total_skills": len(skills),
            "total_sources": len(sources),
            "local_skills": len(manifest.get("local_skills", [])),
            "official_count": tier_counts.get("official", 0),
            "curated_count": tier_counts.get("curated", 0),
            "community_count": tier_counts.get("community", 0),
            "prompt_only_count": prompt_only,
            "with_scripts_count": with_scripts,
        },
        "categories": categories,
        "presets": presets,
        "official_repos": official_repos,
        "skills": skills,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build static catalog JSON for the GitHub Pages site."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=MANIFEST_PATH,
        help="Path to manifest.json",
    )
    parser.add_argument(
        "--skills-dir",
        type=Path,
        default=SKILLS_DIR,
        help="Path to skills/ directory",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output JSON file path (default: site/catalog.json)",
    )
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    data = build_catalog_data(manifest, skills_dir=args.skills_dir)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(
        f"[site] Wrote {args.output} "
        f"({data['stats']['total_skills']} skills, {len(data['presets'])} presets, "
        f"{len(data['official_repos'])} vendor repos)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
