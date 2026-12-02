#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
MANIFEST="$REPO_ROOT/manifest.json"
SKILLS_ROOT="$REPO_ROOT/skills"

MAX_SAFE_SKILLS=10

TARGET_DIR=""
TARGET_SPECIFIED=false
DIR_SPECIFIED=false
MODE="symlink"
INSTALL_ALL=false
DRY_RUN=false
FORCE=false
LIST_SKILLS=false
LIST_PRESETS=false
LIST_CATEGORIES=false
SHOW_STATUS=false
PROMPT_ONLY=false
SEARCH_QUERY=""
INFO_SKILL=""
TIER_FILTER=""
CATEGORIES=()
SKILLS=()
PRESETS=()
UNINSTALL_SKILLS=()

usage() {
  cat <<'EOF'
Usage: ./scripts/install.sh [OPTIONS]

Install or manage curated agent skills from this repository in your AI agent's skills directory.
Keep your active skills folder lean (<= 10 total active skills) to avoid context bloat and trigger collisions.

Target (choose one for install / uninstall / status):
  --target antigravity    Use ~/.gemini/config/skills
  --target claude         Use ~/.claude/skills
  --target codex          Use ~/.codex/skills
  --target cursor         Use ~/.cursor/skills
  --target gemini         Use ~/.gemini/skills
  --dir <path>            Use a custom directory

Selection (choose one or more for install):
  --skill <name>          Install a specific skill by name (repeatable; recommended)
  --preset <id>           Install a lean 4-6 skill starter pack (repeatable; recommended)
  --category <id>         Install all skills in a category (repeatable; requires --force if total >10)
  --all                   Install all skills that contain SKILL.md (requires --force; not recommended)

Management:
  --status                List installed skills in target dir, origin, overlaps, and total count
  --list-installed        Alias for --status
  --uninstall <name>      Remove an installed skill from target dir (repeatable; requires --force for non-symlinks)

Discovery & Inspection:
  --list-presets          Print available lean starter presets and exit
  --list-categories       Print available categories and exit
  --list-skills           Print installable skill names (optional filters: --category, --tier, --prompt-only)
  --search <query>        Search skills (optional filters: --tier, --category, --prompt-only)
  --tier <tier>           Filter --search / --list-skills by tier: official, curated, community, local
  --prompt-only           Filter --search / --list-skills to prompt-only skills (no executable scripts)
  --info <name>           Inspect a skill's source, size, freshness, scripts, overlaps, and SKILL.md preview

Options:
  --copy                  Copy skill folders instead of symlinking (default: symlink)
  --force                 Allow >10 total active skills, overwriting custom folders, or removing non-symlinks
  --dry-run               Show what would change without modifying disk
  -h, --help              Show this help message
EOF
}

require_arg() {
  if [[ -z "${2:-}" || "${2:-}" == --* ]]; then
    echo "Error: option '$1' requires a value." >&2
    exit 1
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      require_arg "$1" "${2:-}"
      TARGET_SPECIFIED=true
      case "${2:-}" in
        antigravity) TARGET_DIR="$HOME/.gemini/config/skills" ;;
        claude)      TARGET_DIR="$HOME/.claude/skills" ;;
        codex)       TARGET_DIR="$HOME/.codex/skills" ;;
        cursor)      TARGET_DIR="$HOME/.cursor/skills" ;;
        gemini)      TARGET_DIR="$HOME/.gemini/skills" ;;
        *)
          echo "Error: unknown target '${2:-}'. Use antigravity, claude, codex, cursor, or gemini." >&2
          exit 1
          ;;
      esac
      shift 2
      ;;
    --dir)
      require_arg "$1" "${2:-}"
      DIR_SPECIFIED=true
      TARGET_DIR="${2:-}"
      shift 2
      ;;
    --all)
      INSTALL_ALL=true
      shift
      ;;
    --force)
      FORCE=true
      shift
      ;;
    --skill)
      require_arg "$1" "${2:-}"
      SKILLS+=("${2:-}")
      shift 2
      ;;
    --preset)
      require_arg "$1" "${2:-}"
      PRESETS+=("${2:-}")
      shift 2
      ;;
    --uninstall|--remove)
      require_arg "$1" "${2:-}"
      UNINSTALL_SKILLS+=("${2:-}")
      shift 2
      ;;
    --status|--list-installed)
      SHOW_STATUS=true
      shift
      ;;
    --category)
      require_arg "$1" "${2:-}"
      CATEGORIES+=("${2:-}")
      shift 2
      ;;
    --tier)
      require_arg "$1" "${2:-}"
      TIER_FILTER="${2:-}"
      shift 2
      ;;
    --prompt-only)
      PROMPT_ONLY=true
      shift
      ;;
    --list-presets)
      LIST_PRESETS=true
      shift
      ;;
    --list-categories)
      LIST_CATEGORIES=true
      shift
      ;;
    --list-skills)
      LIST_SKILLS=true
      shift
      ;;
    --search)
      require_arg "$1" "${2:-}"
      SEARCH_QUERY="${2:-}"
      shift 2
      ;;
    --info)
      require_arg "$1" "${2:-}"
      INFO_SKILL="${2:-}"
      shift 2
      ;;
    --copy)
      MODE="copy"
      shift
      ;;
    --dry-run)
      DRY_RUN=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown argument '$1'" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# Reject conflicting destination and action flags before executing any action
if $TARGET_SPECIFIED && $DIR_SPECIFIED; then
  echo "Error: conflicting destination flags: specify either --target or --dir, not both." >&2
  exit 1
fi

ACTION_MODES=()
$LIST_PRESETS && ACTION_MODES+=("--list-presets")
$LIST_CATEGORIES && ACTION_MODES+=("--list-categories")
$LIST_SKILLS && ACTION_MODES+=("--list-skills")
[[ -n "$SEARCH_QUERY" ]] && ACTION_MODES+=("--search")
[[ -n "$INFO_SKILL" ]] && ACTION_MODES+=("--info")
$SHOW_STATUS && ACTION_MODES+=("--status")
[[ ${#UNINSTALL_SKILLS[@]} -gt 0 ]] && ACTION_MODES+=("--uninstall")
if $INSTALL_ALL || [[ ${#SKILLS[@]} -gt 0 ]] || [[ ${#PRESETS[@]} -gt 0 ]]; then
  ACTION_MODES+=("install (--skill/--preset/--all)")
fi
if [[ ${#ACTION_MODES[@]} -gt 1 ]]; then
  echo "Error: conflicting actions specified: ${ACTION_MODES[*]}. Choose one action at a time." >&2
  exit 1
fi
if [[ ${#CATEGORIES[@]} -gt 0 ]]; then
  if $LIST_PRESETS || $LIST_CATEGORIES || [[ -n "$INFO_SKILL" ]] || $SHOW_STATUS || [[ ${#UNINSTALL_SKILLS[@]} -gt 0 ]]; then
    echo "Error: conflicting actions specified: --category cannot be combined with ${ACTION_MODES[*]}. Use --category only for install, --search, or --list-skills." >&2
    exit 1
  fi
fi

if $LIST_CATEGORIES; then
  python3 - "$MANIFEST" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
counts = {k: 0 for k in m["categories"]}
for loc in m.get("local_skills", []):
    if loc.get("has_skill_md", True):
        counts[loc["category"]] = counts.get(loc["category"], 0) + 1
for src in m.get("sources", []):
    for entry in src["skills"]:
        counts[entry["category"]] = counts.get(entry["category"], 0) + 1
for k, v in m["categories"].items():
    print(f"{k:20s} ({counts.get(k, 0):3d}) - {v}")
PY
  exit 0
fi

if $LIST_PRESETS; then
  python3 - "$MANIFEST" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
for pid, pdata in m.get("presets", {}).items():
    skills = pdata.get("skills", [])
    print(f"{pid:16s} ({len(skills)} skills) - {pdata.get('title', '')}")
    print(f"                 {pdata.get('description', '')}")
    print(f"                 skills: {', '.join(skills)}")
PY
  exit 0
fi

if [[ -n "$SEARCH_QUERY" ]]; then
  SEARCH_ARGS=("$MANIFEST" "$SKILLS_ROOT" "$SEARCH_QUERY" "$TIER_FILTER" "$PROMPT_ONLY")
  if [[ ${#CATEGORIES[@]} -gt 0 ]]; then
    SEARCH_ARGS+=("${CATEGORIES[@]}")
  fi
  python3 - "${SEARCH_ARGS[@]}" <<'PY'
import json, os, re, sys
from pathlib import Path

manifest = json.load(open(sys.argv[1]))
skills_root = Path(sys.argv[2])
raw_q = sys.argv[3]
q = raw_q.lower()
tier_filter = sys.argv[4].lower()
prompt_only = sys.argv[5] == "true"
cat_filter = set(sys.argv[6:])

valid_tiers = {"", "official", "curated", "community", "local"}
if tier_filter not in valid_tiers:
    print(f"ERROR: invalid tier '{tier_filter}'. Use official, curated, community, or local.", file=sys.stderr)
    sys.exit(2)

valid_cats = set(manifest["categories"].keys())
invalid_cats = cat_filter - valid_cats
if invalid_cats:
    print(f"ERROR: invalid categories: {', '.join(sorted(invalid_cats))}", file=sys.stderr)
    sys.exit(2)

EXEC_EXTS = {".sh", ".bash", ".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".rb", ".pl"}

def is_exec_file(sdir: Path, f: Path) -> bool:
    rel = f.relative_to(sdir).parts
    if (rel and rel[0] == "scripts") or f.suffix.lower() in EXEC_EXTS:
        return True
    try:
        with f.open("rb") as fh:
            if fh.read(2) == b"#!":
                return True
    except OSError:
        pass
    return os.access(f, os.X_OK)

def count_scripts(sdir: Path) -> int:
    if not sdir.is_dir():
        return 0
    c = 0
    for f in sdir.rglob("*"):
        if not f.is_file() or f.is_symlink():
            continue
        if is_exec_file(sdir, f):
            c += 1
    return c

def read_desc(skill_md: Path) -> str:
    if not skill_md.is_file():
        return ""
    txt = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---", txt, re.DOTALL)
    if not m:
        return ""
    lines = m.group(1).splitlines()
    desc = ""
    for i, line in enumerate(lines):
        dm = re.match(r"^description:\s*(.*)$", line)
        if not dm:
            continue
        val = dm.group(1).strip()
        if val in ("|", ">", "|-", ">-", "|+", ">+"):
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                elif nxt.strip() == "":
                    block.append("")
                else:
                    break
            desc = " ".join(x for x in block if x)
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
            desc = " ".join(block).strip('"').strip("'")
        break
    return re.sub(r"\s+", " ", desc).strip()

items = []
for loc in manifest.get("local_skills", []):
    if not loc.get("has_skill_md", True):
        continue
    items.append((loc["dest"], loc["category"], "local", "local"))
for src in manifest.get("sources", []):
    repo = src["repo"]
    stype = src.get("source_type", "community")
    for entry in src["skills"]:
        items.append((entry["dest"], entry["category"], stype, repo))

tier_order = {"local": 0, "official": 1, "curated": 2, "community": 3}
tokens = [t for t in re.split(r"\s+", q.strip()) if t]
wb_name_re = re.compile(rf"(?:^|[-_]){re.escape(q)}(?:$|[-_])")
wb_text_re = re.compile(rf"\b{re.escape(q)}\b")

matches = []
for name, cat, tier, repo in items:
    if tier_filter and tier != tier_filter:
        continue
    if cat_filter and cat not in cat_filter:
        continue
    sdir = skills_root / name
    sc = count_scripts(sdir)
    if prompt_only and sc > 0:
        continue
    desc = read_desc(sdir / "SKILL.md")
    name_l = name.lower()
    other_l = f"{cat} {tier} {repo} {desc}".lower()
    combined_l = f"{name_l} {other_l}"

    if name_l == q:
        rank = 0
    elif wb_name_re.search(name_l):
        rank = 1
    elif q in name_l:
        rank = 2
    elif len(tokens) > 1 and all(tok in name_l for tok in tokens):
        rank = 2
    elif wb_text_re.search(other_l):
        rank = 3
    elif q in other_l:
        rank = 4
    elif len(tokens) > 1 and all(tok in combined_l for tok in tokens):
        rank = 5
    else:
        continue

    matches.append((rank, tier_order.get(tier, 9), name, cat, tier, repo, sc, desc))

matches.sort(key=lambda x: (x[0], x[1], x[2]))
if not matches:
    print(f"No skills matched '{raw_q}'.")
    sys.exit(0)

print(f"Found {len(matches)} matching skill(s) (ranked by relevance, then tier):")
for _, _, name, cat, tier, repo, sc, desc in matches[:60]:
    script_tag = f"scripts:{sc}" if sc else "prompt-only"
    short = desc[:92] + ("..." if len(desc) > 92 else "")
    print(f"  {name:38s} [{tier:9s}] [{script_tag:11s}] [{cat}]")
    if short:
        print(f"      {short}  ({repo})")
if len(matches) > 60:
    print(f"  ... ({len(matches) - 60} more; narrow your query or add --tier / --category / --prompt-only)")
PY
  exit 0
fi

if [[ -n "$INFO_SKILL" ]]; then
  python3 - "$MANIFEST" "$SKILLS_ROOT" "$INFO_SKILL" <<'PY'
import datetime as dt, json, os, re, sys
from pathlib import Path

manifest = json.load(open(sys.argv[1]))
skills_root = Path(sys.argv[2])
target = sys.argv[3]

EXEC_EXTS = {".sh", ".bash", ".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".rb", ".pl"}
REMOTE_PIPE_RE = re.compile(r"(?:curl|wget)\s+[^\n|]*\|\s*(?:ba|z)?sh\b")

found = None
for loc in manifest.get("local_skills", []):
    if loc["dest"] == target:
        found = {
            "name": target,
            "category": loc["category"],
            "tier": "local",
            "repo": "local (beginwithu/agent-skills)",
            "license": loc.get("license", "MIT"),
            "commit": "-",
            "commit_date": "-",
            "synced_at": "-",
            "direct_install": False,
        }
        break

if found is None:
    for src in manifest.get("sources", []):
        for entry in src["skills"]:
            if entry["dest"] == target:
                found = {
                    "name": target,
                    "category": entry["category"],
                    "tier": src.get("source_type", "community"),
                    "repo": src["repo"],
                    "src": entry["src"],
                    "license": src.get("license", "UNKNOWN"),
                    "commit": src.get("commit", ""),
                    "commit_date": src.get("commit_date", ""),
                    "synced_at": src.get("synced_at", ""),
                    "direct_install": bool(src.get("direct_install", False)),
                }
                break
        if found:
            break

if found is None:
    print(f"ERROR: unknown skill '{target}'. Use --search <query> to find skill names.", file=sys.stderr)
    sys.exit(2)

sdir = skills_root / target
scripts = []
if sdir.is_dir():
    for f in sorted(sdir.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        rel = f.relative_to(sdir)
        is_exec = (rel.parts and rel.parts[0] == "scripts") or f.suffix.lower() in EXEC_EXTS
        if not is_exec:
            try:
                with f.open("rb") as fh:
                    is_exec = fh.read(2) == b"#!"
            except OSError:
                pass
            if not is_exec:
                is_exec = os.access(f, os.X_OK)
        if is_exec:
            scripts.append(rel.as_posix())

overlaps = []
for gname, members in manifest.get("overlap_groups", {}).items():
    if target in members:
        peers = [x for x in members if x != target]
        overlaps.append((gname, peers))

skill_md = sdir / "SKILL.md"
raw_bytes = skill_md.read_bytes() if skill_md.is_file() else b""
md_text = raw_bytes.decode("utf-8", errors="replace")
md_lines = md_text.splitlines()
kib = len(raw_bytes) / 1024.0
approx_tokens = len(raw_bytes) // 4

print(f"Skill:          {found['name']}")
print(f"Category:       {found['category']}")
print(f"Source tier:    {found['tier']}")
print(f"Upstream repo:  {found['repo']}")
if found.get("src"):
    print(f"Upstream path:  {found['src']}")
print(f"License:        {found['license']}")
size_note = " (large SKILL.md - higher context cost when triggered)" if (len(md_lines) > 500 or len(raw_bytes) > 20 * 1024) else ""
print(f"SKILL.md size:  {len(md_lines)} lines, {kib:.1f} KiB (~{approx_tokens} tokens){size_note}")
if found["commit"] and found["commit"] != "-":
    date_part = found["commit_date"] or f"synced {found['synced_at']}"
    print(f"Pinned commit:  {found['commit'][:10]} ({date_part})")
    ref_date_s = found["commit_date"] or found["synced_at"]
    try:
        ref_date = dt.date.fromisoformat(ref_date_s)
        age_days = (dt.datetime.now(dt.timezone.utc).date() - ref_date).days
        stale_limit = 30 if found["tier"] == "official" else 90
        if age_days > stale_limit:
            hint = f" (install directly with 'npx skills add {found['repo']}' for latest SDK changes)" if found["direct_install"] else " (check upstream for recent changes)"
            print(f"Freshness:      [stale] Pinned commit is {age_days} days old (>{stale_limit}d for {found['tier']}){hint}")
        elif age_days >= 0:
            print(f"Freshness:      {age_days} day(s) since pinned commit ({ref_date_s})")
    except Exception:
        pass
if found["direct_install"]:
    print(f"Direct install: npx skills add {found['repo']}  (recommended if you only need this vendor's latest SDK skills)")

if overlaps:
    for gname, peers in overlaps:
        print(f"Overlap group:  {gname} (pick one alongside: {', '.join(peers)})")

if REMOTE_PIPE_RE.search(md_text):
    print("Remote shell:   [advisory] SKILL.md mentions a 'curl/wget | sh' install command; review URLs before running.")

if scripts:
    print(f"Scripts:        {len(scripts)} executable file(s) - inspect before enabling:")
    for sc in scripts[:20]:
        print(f"                  - skills/{target}/{sc}")
    if len(scripts) > 20:
        print(f"                  ... (+{len(scripts) - 20} more)")
else:
    print("Scripts:        None (prompt-only SKILL.md)")

if skill_md.is_file():
    print(f"\n--- skills/{target}/SKILL.md (first 40 of {len(md_lines)} lines) ---")
    for ln in md_lines[:40]:
        print(ln)
    if len(md_lines) > 40:
        print(f"... ({len(md_lines) - 40} more lines; read skills/{target}/SKILL.md for full text)")
PY
  exit 0
fi

if $LIST_SKILLS; then
  LIST_ARGS=("$MANIFEST" "$SKILLS_ROOT" "$TIER_FILTER" "$PROMPT_ONLY")
  if [[ ${#CATEGORIES[@]} -gt 0 ]]; then
    LIST_ARGS+=("${CATEGORIES[@]}")
  fi
  python3 - "${LIST_ARGS[@]}" <<'PY'
import json, os, sys
from pathlib import Path

manifest = json.load(open(sys.argv[1]))
skills_root = Path(sys.argv[2])
tier_filter = sys.argv[3].lower()
prompt_only = sys.argv[4] == "true"
cats = set(sys.argv[5:])

valid_tiers = {"", "official", "curated", "community", "local"}
if tier_filter not in valid_tiers:
    print(f"ERROR: invalid tier '{tier_filter}'. Use official, curated, community, or local.", file=sys.stderr)
    sys.exit(2)

valid_cats = set(manifest["categories"].keys())
invalid = cats - valid_cats
if invalid:
    print(f"ERROR: invalid categories: {', '.join(sorted(invalid))}", file=sys.stderr)
    sys.exit(2)

EXEC_EXTS = {".sh", ".bash", ".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".rb", ".pl"}

def has_scripts(sdir: Path) -> bool:
    if not sdir.is_dir():
        return False
    for f in sdir.rglob("*"):
        if not f.is_file() or f.is_symlink():
            continue
        rel = f.relative_to(sdir).parts
        if (rel and rel[0] == "scripts") or f.suffix.lower() in EXEC_EXTS:
            return True
        try:
            with f.open("rb") as fh:
                if fh.read(2) == b"#!":
                    return True
        except OSError:
            pass
        if os.access(f, os.X_OK):
            return True
    return False

rows = []
for loc in manifest.get("local_skills", []):
    if not loc.get("has_skill_md", True):
        continue
    if tier_filter and tier_filter != "local":
        continue
    if cats and loc["category"] not in cats:
        continue
    if prompt_only and has_scripts(skills_root / loc["dest"]):
        continue
    rows.append((loc["dest"], loc["category"], "local"))

for src in manifest.get("sources", []):
    tier = src.get("source_type", "community")
    if tier_filter and tier != tier_filter:
        continue
    for entry in src["skills"]:
        if cats and entry["category"] not in cats:
            continue
        if prompt_only and has_scripts(skills_root / entry["dest"]):
            continue
        rows.append((entry["dest"], entry["category"], tier))

for name, cat, tier in sorted(set(rows)):
    print(f"{name:40s} [{tier:9s}] [{cat}]")
PY
  exit 0
fi

if [[ -z "$TARGET_DIR" ]]; then
  echo "Error: please specify --target <antigravity|claude|codex|cursor|gemini> or --dir <path>." >&2
  exit 1
fi

if $SHOW_STATUS; then
  python3 - "$MANIFEST" "$SKILLS_ROOT" "$TARGET_DIR" "$MAX_SAFE_SKILLS" <<'PY'
import datetime as dt, json, re, sys
from pathlib import Path

manifest = json.load(open(sys.argv[1]))
skills_root = Path(sys.argv[2]).resolve()
target_dir = Path(sys.argv[3])
max_safe = int(sys.argv[4])

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "build", "building", "by",
    "can", "code", "create", "creating", "do", "does", "for", "from", "guide",
    "help", "helps", "how", "in", "into", "is", "it", "its", "like", "make",
    "making", "need", "needs", "of", "on", "or", "patterns", "practices", "project",
    "projects", "should", "skill", "that", "the", "their", "this", "to", "use",
    "used", "user", "users", "using", "when", "with", "work", "working", "write",
    "writing", "your",
}

def read_desc_tokens(skill_md: Path) -> set[str]:
    if not skill_md.is_file():
        return set()
    txt = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---", txt, re.DOTALL)
    if not m:
        return set()
    lines = m.group(1).splitlines()
    desc = ""
    for i, line in enumerate(lines):
        dm = re.match(r"^description:\s*(.*)$", line)
        if not dm:
            continue
        val = dm.group(1).strip()
        if val in ("|", ">", "|-", ">-", "|+", ">+"):
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                elif nxt.strip() == "":
                    block.append("")
                else:
                    break
            desc = " ".join(x for x in block if x)
        elif val:
            desc = val.strip('"').strip("'")
        else:
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                else:
                    break
            desc = " ".join(block)
        break
    toks = [t.rstrip(".") for t in re.findall(r"[a-z0-9][a-z0-9.+#_-]{1,}", desc.lower())]
    return {t for t in toks if len(t) >= 3 and t not in STOPWORDS}

catalog_tier = {}
catalog_meta = {}
for loc in manifest.get("local_skills", []):
    catalog_tier[loc["dest"]] = "local"
for src in manifest.get("sources", []):
    t = src.get("source_type", "community")
    for entry in src["skills"]:
        catalog_tier[entry["dest"]] = t
        catalog_meta[entry["dest"]] = (t, src.get("commit_date") or src.get("synced_at") or "", src.get("repo", ""))

if not target_dir.is_dir():
    print(f"Target directory does not exist yet: {target_dir} (0 skills installed).")
    sys.exit(0)

installed = []
broken_links = []
for p in sorted(target_dir.iterdir(), key=lambda x: x.name):
    if not (p.is_dir() or p.is_symlink()):
        continue
    if p.is_symlink():
        is_dangling = not p.exists()
        try:
            resolved = p.resolve()
            resolved.relative_to(skills_root)
            origin = "broken" if is_dangling else "managed"
        except Exception:
            origin = "broken-ext" if is_dangling else "external"
        if is_dangling:
            broken_links.append(p.name)
    else:
        origin = "local/copy"
    tier = catalog_tier.get(p.name, "custom")
    installed.append((p.name, origin, tier))

print(f"Installed skills in {target_dir}: {len(installed)} (safe threshold: <= {max_safe})")
for name, origin, tier in installed:
    print(f"  {name:38s} [{origin:10s}] [{tier}]")

if broken_links:
    print(
        f"[warn] Dangling/broken symlink(s): {', '.join(broken_links)}. Clean up with --uninstall <name>.",
        file=sys.stderr,
    )

if len(installed) > max_safe:
    print(
        f"[warn] {len(installed)} active skills exceed the recommended <= {max_safe} threshold. Consider removing unused skills with --uninstall <name>.",
        file=sys.stderr,
    )

inst_set = {x[0] for x in installed}
manual_pairs = set()
for gname, members in manifest.get("overlap_groups", {}).items():
    active = [m for m in members if m in inst_set]
    if len(active) > 1:
        print(
            f"[warn] Overlap group '{gname}': {', '.join(active)} are all installed.",
            file=sys.stderr,
        )
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                manual_pairs.add(tuple(sorted((a, b))))

tok_by_skill = {}
for name, origin, _ in installed:
    if origin.startswith("broken"):
        continue
    toks = read_desc_tokens(target_dir / name / "SKILL.md")
    if toks:
        tok_by_skill[name] = toks

names_sorted = sorted(tok_by_skill.keys())
for i, a in enumerate(names_sorted):
    ta = tok_by_skill[a]
    if len(ta) < 4:
        continue
    for b in names_sorted[i + 1 :]:
        if (a, b) in manual_pairs:
            continue
        tb = tok_by_skill[b]
        if len(tb) < 4:
            continue
        inter = ta & tb
        if len(inter) >= 4:
            score = len(inter) / len(ta | tb)
            if score >= 0.35:
                shared = ", ".join(sorted(inter)[:5])
                print(
                    f"[warn] Similar trigger descriptions ({score:.2f}): {a} <-> {b} (shared: {shared}). Consider keeping only one active.",
                    file=sys.stderr,
                )

today = dt.datetime.now(dt.timezone.utc).date()
stale = []
for name, origin, _ in installed:
    if origin.startswith("broken") or name not in catalog_meta:
        continue
    tier, ref_date_s, _ = catalog_meta[name]
    try:
        age_days = (today - dt.date.fromisoformat(ref_date_s)).days
    except Exception:
        continue
    limit = 30 if tier == "official" else 90
    if age_days > limit:
        stale.append(f"{name} ({age_days}d)")
if stale:
    print(
        f"[note] Stale pinned skill(s): {', '.join(stale[:8])}. Run '--info <name>' or install directly from the vendor repo.",
        file=sys.stderr,
    )
PY
  exit 0
fi

if [[ ${#UNINSTALL_SKILLS[@]} -gt 0 ]]; then
  UNINSTALL_ARGS=("$SKILLS_ROOT" "$TARGET_DIR" "$FORCE" "$DRY_RUN")
  for u in "${UNINSTALL_SKILLS[@]}"; do
    UNINSTALL_ARGS+=("$u")
  done
  python3 - "${UNINSTALL_ARGS[@]}" <<'PY'
import shutil, sys
from pathlib import Path

skills_root = Path(sys.argv[1]).resolve()
target_dir = Path(sys.argv[2])
force = sys.argv[3] == "true"
dry_run = sys.argv[4] == "true"
targets = sys.argv[5:]

# Pre-flight check before mutating anything
to_remove = []
for name in targets:
    if "/" in name or "\\" in name or name in ("", ".", ".."):
        print(f"Error: invalid skill name '{name}'.", file=sys.stderr)
        sys.exit(2)
    dst = target_dir / name
    if not dst.exists() and not dst.is_symlink():
        print(f"[skip] {name} (not installed in {target_dir})", file=sys.stderr)
        continue
    is_managed = False
    if dst.is_symlink():
        try:
            dst.resolve().relative_to(skills_root)
            is_managed = True
        except Exception:
            is_managed = False
    if not is_managed and not force:
        kind = "external symlink" if dst.is_symlink() else "non-symlink directory/file"
        print(
            f"Error: refusing to remove {kind} '{dst}' without --force.",
            file=sys.stderr,
        )
        sys.exit(2)
    to_remove.append((name, dst))

removed = 0
for name, dst in to_remove:
    if dry_run:
        print(f"[dry-run] remove {dst}")
    else:
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.is_dir():
            shutil.rmtree(dst)
    removed += 1

if dry_run:
    print(f"Dry-run complete: {removed} skill(s) would be removed from {target_dir}.")
else:
    print(f"Removed {removed} skill(s) from {target_dir}.")
PY
  exit 0
fi

if ! $INSTALL_ALL && [[ ${#CATEGORIES[@]} -eq 0 ]] && [[ ${#SKILLS[@]} -eq 0 ]] && [[ ${#PRESETS[@]} -eq 0 ]]; then
  echo "Error: please specify --skill <name>, --preset <id>, --category <id>, --all, --status, or --uninstall <name>." >&2
  exit 1
fi

PY_ARGS=("$MANIFEST" "$INSTALL_ALL")
if [[ ${#CATEGORIES[@]} -gt 0 ]]; then
  for c in "${CATEGORIES[@]}"; do
    PY_ARGS+=("--category" "$c")
  done
fi
if [[ ${#SKILLS[@]} -gt 0 ]]; then
  for s in "${SKILLS[@]}"; do
    PY_ARGS+=("--skill" "$s")
  done
fi
if [[ ${#PRESETS[@]} -gt 0 ]]; then
  for p in "${PRESETS[@]}"; do
    PY_ARGS+=("--preset" "$p")
  done
fi

SELECTED_SKILLS=$(python3 - "${PY_ARGS[@]}" <<'PY'
import json, sys
manifest = json.load(open(sys.argv[1]))
install_all = sys.argv[2] == "true"

cats = set()
req_skills = set()
req_presets = set()
i = 3
while i < len(sys.argv):
    flag = sys.argv[i]
    val = sys.argv[i + 1]
    if flag == "--category":
        cats.add(val)
    elif flag == "--skill":
        req_skills.add(val)
    elif flag == "--preset":
        req_presets.add(val)
    i += 2

valid_cats = set(manifest["categories"].keys())
invalid_cats = cats - valid_cats
if invalid_cats:
    print(f"ERROR: invalid categories: {', '.join(sorted(invalid_cats))}", file=sys.stderr)
    sys.exit(2)

valid_presets = manifest.get("presets", {})
invalid_presets = req_presets - set(valid_presets.keys())
if invalid_presets:
    print(f"ERROR: unknown preset(s): {', '.join(sorted(invalid_presets))}", file=sys.stderr)
    print("Run './scripts/install.sh --list-presets' to see available presets.", file=sys.stderr)
    sys.exit(2)

available_skills = {}
for loc in manifest.get("local_skills", []):
    if not loc.get("has_skill_md", True):
        continue
    available_skills[loc["dest"]] = loc["category"]

for src in manifest.get("sources", []):
    for entry in src["skills"]:
        available_skills[entry["dest"]] = entry["category"]

invalid_skills = req_skills - set(available_skills.keys())
if invalid_skills:
    print(f"ERROR: unknown skill(s): {', '.join(sorted(invalid_skills))}", file=sys.stderr)
    print("Run './scripts/install.sh --search <query>' or '--list-skills' to find skill names.", file=sys.stderr)
    sys.exit(2)

preset_skills = set()
for pname in req_presets:
    preset_skills.update(valid_presets[pname].get("skills", []))

selected = []
for name, cat in available_skills.items():
    if install_all or cat in cats or name in req_skills or name in preset_skills:
        selected.append(name)

for n in sorted(set(selected)):
    print(n)
PY
)

# Pre-flight safety checks: cumulative threshold, non-managed overwrite protection, overlaps, and scripts
python3 - "$MANIFEST" "$SKILLS_ROOT" "$TARGET_DIR" "$SELECTED_SKILLS" "$MAX_SAFE_SKILLS" "$FORCE" <<'PY'
import json, os, re, sys
from pathlib import Path

manifest = json.load(open(sys.argv[1]))
skills_root = Path(sys.argv[2]).resolve()
target_dir = Path(sys.argv[3])
selected = [x for x in sys.argv[4].splitlines() if x.strip()]
max_safe = int(sys.argv[5])
force = sys.argv[6] == "true"

selected_set = set(selected)
existing = set()
if target_dir.is_dir():
    for p in target_dir.iterdir():
        if p.is_dir() or p.is_symlink():
            existing.add(p.name)

combined = selected_set | existing
if len(combined) > max_safe and not force:
    adding = len(selected_set - existing)
    print(
        f"Error: refusing to exceed {max_safe} active skills without --force "
        f"(existing: {len(existing)}, adding: {adding}, total active: {len(combined)}).",
        file=sys.stderr,
    )
    print("Loading too many skills bloats agent context and causes trigger collisions.", file=sys.stderr)
    print("Use --status / --uninstall to prune existing skills, --preset <id>, or re-run with --force.", file=sys.stderr)
    sys.exit(2)

# Check for non-managed existing destinations that would be overwritten
conflicts = []
for sk in selected:
    dst = target_dir / sk
    if not dst.exists() and not dst.is_symlink():
        continue
    if dst.is_symlink():
        try:
            dst.resolve().relative_to(skills_root)
            continue
        except Exception:
            conflicts.append((str(dst), "external symlink"))
    else:
        conflicts.append((str(dst), "existing directory/file"))

if conflicts and not force:
    print("Error: refusing to overwrite non-managed destination(s) without --force:", file=sys.stderr)
    for path_s, kind in conflicts[:10]:
        print(f"  - {path_s} ({kind})", file=sys.stderr)
    if len(conflicts) > 10:
        print(f"  ... (+{len(conflicts) - 10} more)", file=sys.stderr)
    print("Back up or rename your custom skill(s), or re-run with --force to replace them.", file=sys.stderr)
    sys.exit(2)

manual_pairs = set()
for gname, members in manifest.get("overlap_groups", {}).items():
    active = [m for m in members if m in combined]
    in_sel = [m for m in members if m in selected_set]
    if len(active) > 1 and in_sel:
        print(
            f"[warn] Overlap group '{gname}': {', '.join(active)} cover similar workflows; consider keeping only one active.",
            file=sys.stderr,
        )
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                manual_pairs.add(tuple(sorted((a, b))))

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "build", "building", "by",
    "can", "code", "create", "creating", "do", "does", "for", "from", "guide",
    "help", "helps", "how", "in", "into", "is", "it", "its", "like", "make",
    "making", "need", "needs", "of", "on", "or", "patterns", "practices", "project",
    "projects", "should", "skill", "that", "the", "their", "this", "to", "use",
    "used", "user", "users", "using", "when", "with", "work", "working", "write",
    "writing", "your",
}

def read_desc_tokens(skill_md: Path) -> set[str]:
    if not skill_md.is_file():
        return set()
    txt = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---", txt, re.DOTALL)
    if not m:
        return set()
    lines = m.group(1).splitlines()
    desc = ""
    for i, line in enumerate(lines):
        dm = re.match(r"^description:\s*(.*)$", line)
        if not dm:
            continue
        val = dm.group(1).strip()
        if val in ("|", ">", "|-", ">-", "|+", ">+"):
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                elif nxt.strip() == "":
                    block.append("")
                else:
                    break
            desc = " ".join(x for x in block if x)
        elif val:
            desc = val.strip('"').strip("'")
        else:
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                else:
                    break
            desc = " ".join(block)
        break
    toks = [t.rstrip(".") for t in re.findall(r"[a-z0-9][a-z0-9.+#_-]{1,}", desc.lower())]
    return {t for t in toks if len(t) >= 3 and t not in STOPWORDS}

if len(combined) <= 40:
    tok_by_skill = {}
    for sk in sorted(combined):
        md_path = (skills_root / sk / "SKILL.md") if sk in selected_set else (target_dir / sk / "SKILL.md")
        toks = read_desc_tokens(md_path)
        if toks:
            tok_by_skill[sk] = toks
    names_sorted = sorted(tok_by_skill.keys())
    for i, a in enumerate(names_sorted):
        ta = tok_by_skill[a]
        if len(ta) < 4:
            continue
        for b in names_sorted[i + 1 :]:
            if (a, b) in manual_pairs or (a not in selected_set and b not in selected_set):
                continue
            tb = tok_by_skill[b]
            if len(tb) < 4:
                continue
            inter = ta & tb
            if len(inter) >= 4:
                score = len(inter) / len(ta | tb)
                if score >= 0.35:
                    shared = ", ".join(sorted(inter)[:5])
                    print(
                        f"[warn] Similar trigger descriptions ({score:.2f}): {a} <-> {b} (shared: {shared}); consider keeping only one active.",
                        file=sys.stderr,
                    )

EXEC_EXTS = {".sh", ".bash", ".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".rb", ".pl"}
scripted = []
for sk in selected:
    sdir = skills_root / sk
    if not sdir.is_dir():
        continue
    cnt = 0
    for f in sdir.rglob("*"):
        if not f.is_file() or f.is_symlink():
            continue
        rel = f.relative_to(sdir).parts
        is_exec = (rel and rel[0] == "scripts") or f.suffix.lower() in EXEC_EXTS
        if not is_exec:
            try:
                with f.open("rb") as fh:
                    is_exec = fh.read(2) == b"#!"
            except OSError:
                pass
            if not is_exec:
                is_exec = os.access(f, os.X_OK)
        if is_exec:
            cnt += 1
    if cnt:
        scripted.append(f"{sk} ({cnt})")

if scripted:
    preview = ", ".join(scripted[:10])
    extra = f" (+{len(scripted) - 10} more)" if len(scripted) > 10 else ""
    print(
        f"[note] Skills with executable scripts: {preview}{extra}. Review with './scripts/install.sh --info <name>' before relying on them.",
        file=sys.stderr,
    )
PY

if [[ -z "$TARGET_DIR" || "$TARGET_DIR" == "/" ]]; then
  echo "Error: unsafe target directory '$TARGET_DIR'." >&2
  exit 1
fi

if ! $DRY_RUN; then
  mkdir -p "$TARGET_DIR"
fi

COUNT=0
while IFS= read -r skill; do
  [[ -z "$skill" ]] && continue
  if [[ "$skill" == "." || "$skill" == ".." || "$skill" == */* || "$skill" == *\\* ]]; then
    echo "Error: unsafe skill name '$skill'." >&2
    exit 1
  fi
  src_path="$SKILLS_ROOT/$skill"
  dst_path="$TARGET_DIR/$skill"

  if [[ ! -f "$src_path/SKILL.md" ]]; then
    echo "[skip] $skill (missing SKILL.md)" >&2
    continue
  fi

  if $DRY_RUN; then
    echo "[dry-run] $MODE $src_path -> $dst_path"
  else
    if [[ -L "$dst_path" ]]; then
      rm -f "$dst_path"
    elif [[ -e "$dst_path" ]]; then
      rm -rf "$dst_path"
    fi

    if [[ "$MODE" == "symlink" ]]; then
      ln -s "$src_path" "$dst_path"
    else
      cp -R "$src_path" "$dst_path"
    fi
  fi
  COUNT=$((COUNT + 1))
done <<< "$SELECTED_SKILLS"

if $DRY_RUN; then
  echo "Dry-run complete: $COUNT skills would be installed into $TARGET_DIR ($MODE)."
else
  echo "Installed $COUNT skills into $TARGET_DIR ($MODE)."
fi
