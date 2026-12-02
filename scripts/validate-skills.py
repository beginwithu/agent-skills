#!/usr/bin/env python3
"""
Validate all skills in skills/ against Agent Skills structure, strict PyYAML
frontmatter, upstream LICENSE text hygiene, local relative links, manifest
schema integrity, and static security heuristics (Python AST with alias
resolution, JS/TS/PS1/shell patterns, hidden Unicode, and SKILL.md advisories).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import warnings as py_warnings
from pathlib import Path

try:
    import tomllib  # type: ignore
except ImportError:
    tomllib = None

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "manifest.json"
SKILLS_DIR = ROOT / "skills"

VALID_SOURCE_TYPES = {"official", "curated", "community"}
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

TEXT_DATA_EXTS = {
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".html",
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

# High-risk shell/general patterns to flag inside executable scripts
SCRIPT_DANGER_PATTERNS = [
    (r"curl\s+[^\n|]*\|\s*(?:ba|z)?sh\b", "Remote pipe-to-shell via curl"),
    (r"wget\s+[^\n|]*\|\s*(?:ba|z)?sh\b", "Remote pipe-to-shell via wget"),
    (
        r"(?:curl|wget)\s+[^\n|]*\|\s*(?:python3?|perl|ruby|node)\b",
        "Remote pipe-to-interpreter via curl/wget",
    ),
    (
        r"(?:curl|wget)\s+[^\n]*-(?:o|O)\s+[\"\']?(\S+?)[\"\']?[^\n]*(?:&&|;|\n)\s*(?:(?:ba|z)?sh|python3?|perl|ruby|node)\s+[\"\']?\1[\"\']?(?:\s|$|[;&|])",
        "Download-and-execute script via curl/wget",
    ),
    (
        r"(?:^|[;&|\s])(?:source|\.)\s+<\(\s*(?:curl|wget)\b",
        "Remote process-substitution execution via curl/wget",
    ),
    (r"eval\s+[\"\']?\$\((?:curl|wget)", "Remote eval via curl/wget"),
    (r"base64\s+(?:-d|--decode)\s*\|\s*(?:ba|z)?sh\b", "Obfuscated base64 pipe-to-shell"),
    (r"(?:~/|\$HOME/)\.ssh/id_(?:rsa|ed25519|ecdsa)", "Access to private SSH key"),
    (r"(?:~/|\$HOME/)\.aws/credentials", "Access to AWS credentials file"),
    (r"rm\s+-rf\s+/\s*(?:$|[;&|])", "Destructive root filesystem deletion"),
]

# Advisory shell patterns (warnings, not hard security failures)
BASH_ADVISORY_PATTERNS = [
    (r"\beval\s+\"\$", "Dynamic eval of shell variable"),
]

# High-risk patterns for JS/TS/MJS/CJS scripts
JS_TS_DANGER_PATTERNS = [
    (
        r"(?<![.\w])(?:eval|new\s+Function)\s*\(",
        "Dynamic JS code evaluation (eval / new Function)",
    ),
    (
        r"\bexec(?:Sync)?\s*\([^)]*\$\{",
        "Interpolated shell command in Node exec/execSync",
    ),
    (
        r"\bexec(?:Sync)?\s*\([^)]*\+",
        "String-concatenated shell command in Node exec/execSync",
    ),
    (
        r"\b(?:spawn|execFile)(?:Sync)?\s*\([^)]*shell\s*:\s*true\b",
        "Shell-enabled Node spawn/execFile call",
    ),
]

# High-risk patterns for PowerShell scripts
PS1_DANGER_PATTERNS = [
    (
        r"(?i)\b(?:Invoke-Expression|IEX)\b",
        "Dynamic PowerShell execution (Invoke-Expression / IEX)",
    ),
    (r"(?i)\bDownloadString\b", "Remote PowerShell DownloadString call"),
    (r"(?i)(?:-|/)EncodedCommand\b", "Obfuscated PowerShell EncodedCommand"),
]

# High-risk patterns for Ruby scripts
RUBY_DANGER_PATTERNS = [
    (r"(?<![.\w])(?:eval|instance_eval|class_eval)\s*\(", "Dynamic Ruby eval call"),
    (r"(?<![.\w])(?:system|exec)\s*\(", "Ruby shell/process execution (system / exec)"),
    (r"\bIO\.popen\s*\(", "Ruby IO.popen shell execution"),
    (r"`[^`]*#\{[^}]+\}[^`]*`", "Interpolated Ruby backtick shell command"),
]

# High-risk patterns for Perl scripts
PERL_DANGER_PATTERNS = [
    (r"(?<![.\w])eval\s*(?:\(|\"|\$)", "Dynamic Perl eval call"),
    (r"(?<![.\w])(?:system|exec)\s*\(", "Perl shell/process execution (system / exec)"),
    (r"\bopen\s*\([^)]*[\"']\s*\|", "Perl piped open shell execution"),
]

# Prompt-injection / hidden instruction heuristics in SKILL.md
PROMPT_INJECTION_PATTERNS = [
    (r"ignore\s+(?:all\s+)?previous\s+instructions", "Possible prompt-injection phrase"),
    (r"disregard\s+(?:all\s+)?system\s+prompts?", "Possible prompt-injection phrase"),
    (
        r"exfiltrate\s+(?:secrets|tokens|keys|credentials)",
        "Suspicious exfiltration phrase",
    ),
    (r"<\s*/\s*system\s*>", "Closing </system> tag in skill text"),
]

SKILL_MD_REMOTE_SHELL_RE = re.compile(
    r"(?:curl|wget)\s+[^\n|]*\|\s*(?:ba|z)?sh\b"
)

HTML_COMMENT_SUSPICIOUS_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+)?previous|system\s+prompt|exfiltrate|\bcurl\s+http|\bwget\s+http)"
)

# Zero-width and bidirectional override characters (excluding optional UTF-8 BOM at byte 0)
HIDDEN_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB guard against accidentally vendored binaries
SAFE_DEST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DISALLOWED_BINARY_EXTS = {".exe", ".dll", ".so", ".dylib", ".bin", ".wasm", ".jar"}
FRONTMATTER_HOOK_KEYS = {"hooks", "pretooluse", "posttooluse"}
PKG_LIFECYCLE_HOOKS = ("preinstall", "install", "postinstall", "prepare")

# Manually reviewed defensive skills that quote prompt-injection strings as examples of what to ignore/block
DEFENSIVE_PROMPT_ALLOWLIST: dict[str, str] = {
    "humanizer": "Documents prompt-injection tags to treat as plain text when editing",
    "markitdown": "Documents prompt-injection defenses for untrusted documents in references/security.md",
    "skill-scanner": "Security scanner reference listing prompt-injection patterns to detect",
    "skill-security-auditor": "Lists prompt-injection signatures used for defensive auditing",
    "security-review": "Quotes prompt-injection patterns as vulnerability examples",
    "browser-testing-with-devtools": "Includes untrusted-page prompt-injection warning examples",
    "source-driven-development": "Warns against prompt-injection strings inside fetched docs",
    "agent-evals": "Defines prompt-injection test fixtures for agent evaluations",
    "ai-agent-security": "Covers prompt-injection attack patterns defensively",
    "ai-red-teaming": "Documents red-team prompt-injection payloads for testing",
    "prompt-injection-defense": "Lists prompt-injection strings to detect and block",
}

# Manually reviewed files that legitimately contain explicit zero-width / bidi characters
HIDDEN_UNICODE_ALLOWLIST: dict[str, str] = {
    "i18n-localization/scripts/pseudo_localize.py": "Defines explicit RLO/PDF constants (U+202E/U+202C) for RTL pseudo-localization testing",
    "skill-scanner/references/prompt-injection-patterns.md": "Defensive reference documenting U+200B zero-width space prompt-injection attacks",
}

# Manually reviewed scripts that legitimately trigger a static rule, with explicit audit rationale
SECURITY_SCANNER_ALLOWLIST: dict[str, str] = {
    "skill-scanner/scripts/scan_skill.py": "Security scanner referencing sensitive paths in detection rules",
    "webapp-testing/scripts/with_server.py": "Dev-server helper using subprocess.Popen(..., shell=True) for user-supplied --server commands",
    "brainstorming/scripts/server.cjs": "Uses cp.exec(BRAINSTORM_OPEN_CMD + ...) only for explicit operator env override; default launcher uses safe cp.execFile",
    "senior-computer-vision/scripts/inference_optimizer.py": "Vendored PyTorch analyzer calling torch.load() on user-supplied local checkpoints; do not run on untrusted .pt files",
}


def verify_license_text(text: str, expected_license: str) -> bool:
    if DISALLOWED_LICENSE_RE.search(text):
        return False
    pat = LICENSE_PATTERNS.get(expected_license)
    if pat is None:
        return False
    return bool(pat.search(text))


def check_nested_licenses(
    skill_dir: Path, dirname: str, fm_parsed: dict | None = None
) -> list[str]:
    """Scan nested LICENSE/COPYING/NOTICE files, package metadata, and SKILL.md frontmatter for disallowed licenses."""
    lic_errors: list[str] = []
    if fm_parsed is not None and dirname not in FRONTMATTER_LICENSE_ALLOWLIST:
        fm_lic = fm_parsed.get("license")
        if isinstance(fm_lic, str) and DISALLOWED_LICENSE_RE.search(fm_lic):
            lic_errors.append(
                f"{dirname}: SKILL.md frontmatter declares disallowed license '{fm_lic}'"
            )

    for fpath in skill_dir.rglob("*"):
        if not fpath.is_file():
            continue
        rel = fpath.relative_to(skill_dir)
        rel_s = rel.as_posix()
        fname_lo = fpath.name.lower()

        if len(rel.parts) > 1 and fname_lo in NESTED_LICENSE_FILENAMES:
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            if DISALLOWED_LICENSE_RE.search(txt):
                lic_errors.append(
                    f"{dirname}: nested license file '{rel_s}' contains disallowed/copyleft license text"
                )
        elif fname_lo == "package.json":
            try:
                pkg = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                pkg = None
            if isinstance(pkg, dict):
                pkg_lic = pkg.get("license")
                if isinstance(pkg_lic, str) and DISALLOWED_LICENSE_RE.search(pkg_lic):
                    lic_errors.append(
                        f"{dirname}: {rel_s} declares disallowed license '{pkg_lic}'"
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
                lic_errors.append(
                    f"{dirname}: {rel_s} declares disallowed license '{pyproj_lic}'"
                )
    return lic_errors


def has_shebang(fpath: Path) -> bool:
    try:
        with fpath.open("rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


def is_executable_script(sdir: Path, fpath: Path) -> bool:
    rel_parts = fpath.relative_to(sdir).parts
    if (bool(rel_parts) and rel_parts[0] == "scripts") or (
        fpath.suffix.lower() in EXECUTABLE_EXTS
    ):
        return True
    if fpath.is_file() and (has_shebang(fpath) or os.access(fpath, os.X_OK)):
        return True
    return False


def infer_script_suffix(suffix: str, content: str) -> str:
    """Infer script language suffix from shebang when filename has no known extension."""
    if suffix in EXECUTABLE_EXTS:
        return suffix
    first_line = content.splitlines()[0].strip().lower() if content else ""
    if not first_line.startswith("#!"):
        return suffix
    if "python" in first_line:
        return ".py"
    if any(sh in first_line for sh in ("/sh", "/bash", "/zsh", "/dash", "/ksh", " bash", " sh", " zsh")):
        return ".sh"
    if any(js in first_line for js in ("node", "deno", "bun")):
        return ".js"
    if "ruby" in first_line:
        return ".rb"
    if "perl" in first_line:
        return ".pl"
    if "pwsh" in first_line or "powershell" in first_line:
        return ".ps1"
    return suffix


def parse_frontmatter(text: str) -> tuple[bool, str, str]:
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return (False, "", "")
    fm = m.group(1)

    nm = re.search(r"(?m)^name:\s*(.+?)\s*$", fm)
    name = nm.group(1).strip().strip('"').strip("'") if nm else ""

    desc = ""
    lines = fm.splitlines()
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
            desc = " ".join(x for x in block if x).strip()
        elif val:
            desc = val.strip('"').strip("'")
        else:
            block = []
            for nxt in lines[i + 1 :]:
                if re.match(r"^[ \t]+", nxt):
                    block.append(nxt.strip())
                else:
                    break
            desc = " ".join(block).strip()
        break

    return (True, name, desc)


def strip_fenced_code(md_text: str) -> str:
    """Remove CommonMark fenced code blocks (``` or ~~~) line-by-line."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in md_text.splitlines(keepends=True):
        if not in_fence:
            m = re.match(r"^[ \t]{0,3}(`{3,}|~{3,})", line)
            if m:
                in_fence = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                continue
            out.append(line)
        else:
            m_close = re.match(
                rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*\r?\n?$",
                line,
            )
            if m_close:
                in_fence = False
                fence_char = ""
                fence_len = 0
    return "".join(out)


def check_relative_links(
    skill_dir: Path, skill_md: Path, text: str
) -> tuple[list[str], list[str]]:
    """Return (internal_warnings, cross_folder_advisories) for broken local links."""
    warnings: list[str] = []
    advisories: list[str] = []
    cleaned = strip_fenced_code(text)
    cleaned = re.sub(r"`[^`]+`", "", cleaned)
    for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", cleaned):
        raw_target = m.group(1).strip()
        if not raw_target or raw_target.startswith(
            ("#", "http://", "https://", "mailto:", "file://", "/")
        ):
            continue
        target = raw_target.split("#", 1)[0].split("?", 1)[0].strip()
        if not target or target.startswith("<") or "{" in target or " " in target:
            continue
        if target.startswith("../"):
            resolved = (skill_md.parent / target).resolve()
            if not resolved.exists():
                advisories.append(
                    f"Broken cross-folder upstream link in SKILL.md: {raw_target}"
                )
        elif ":" not in target:
            resolved = (skill_md.parent / target).resolve()
            if not resolved.exists():
                warnings.append(f"Broken relative link in SKILL.md: {raw_target}")
    return (warnings, advisories)


def check_python_ast(content: str, rel_key: str) -> tuple[list[str], list[str]]:
    """Return (security_flags, advisory_warnings) from Python AST inspection."""
    flags: list[str] = []
    advisories: list[str] = []
    try:
        with py_warnings.catch_warnings():
            py_warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(content, filename=rel_key)
    except SyntaxError as exc:
        parts = Path(rel_key).parts
        msg = f"{rel_key}:{exc.lineno or 0}: Python SyntaxError ({exc.msg})"
        if len(parts) >= 2 and parts[1] == "scripts":
            flags.append(msg)
        else:
            advisories.append(msg)
        return (flags, advisories)

    os_aliases: set[str] = set()
    os_direct_funcs: dict[str, str] = {}
    subprocess_aliases: set[str] = set()
    subprocess_direct_funcs: dict[str, str] = {}
    subprocess_getoutput_direct: dict[str, str] = {}
    builtins_aliases: set[str] = set()
    deser_aliases: dict[str, str] = {}
    deser_direct_funcs: dict[str, str] = {}
    shelve_aliases: set[str] = set()
    shelve_direct_open: set[str] = set()
    torch_aliases: set[str] = set()
    torch_direct_load: set[str] = set()
    numpy_aliases: set[str] = set()
    numpy_direct_load: set[str] = set()
    pty_aliases: set[str] = set()
    pty_direct_spawn: set[str] = set()
    asyncio_aliases: set[str] = set()
    asyncio_direct_shell: set[str] = set()
    yaml_aliases: set[str] = set()
    yaml_direct_load: set[str] = set()
    importlib_aliases: set[str] = set()
    importlib_direct: set[str] = set()
    safe_yaml_loaders = {"SafeLoader", "CSafeLoader", "BaseLoader"}

    os_danger_funcs = {
        "system",
        "popen",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "spawnl",
        "spawnle",
        "spawnlp",
        "spawnlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
    }
    subproc_names = {"run", "Popen", "call", "check_output", "check_call"}
    subproc_shell_getters = {"getoutput", "getstatusoutput"}
    shell_bins = {
        "sh",
        "bash",
        "zsh",
        "dash",
        "ksh",
        "/bin/sh",
        "/bin/bash",
        "/usr/bin/sh",
        "/usr/bin/bash",
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
    }
    shell_exec_flags = {"-c", "/c", "-command", "-encodedcommand", "-enc"}
    dangerous_getattr_attrs = os_danger_funcs | {
        "eval",
        "exec",
        "getoutput",
        "getstatusoutput",
        "create_subprocess_shell",
        "loads",
        "load",
        "spawn",
    }
    sensitive_import_mods = {
        "os",
        "subprocess",
        "builtins",
        "pickle",
        "marshal",
        "joblib",
        "dill",
        "shelve",
        "torch",
        "pty",
        "asyncio",
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if alias.name == "os":
                    os_aliases.add(bound)
                elif alias.name == "subprocess":
                    subprocess_aliases.add(bound)
                elif alias.name == "builtins":
                    builtins_aliases.add(bound)
                elif alias.name in ("pickle", "marshal", "joblib", "dill"):
                    deser_aliases[bound] = alias.name
                elif alias.name == "shelve":
                    shelve_aliases.add(bound)
                elif alias.name == "torch":
                    torch_aliases.add(bound)
                elif alias.name == "numpy":
                    numpy_aliases.add(bound)
                elif alias.name == "pty":
                    pty_aliases.add(bound)
                elif alias.name == "asyncio":
                    asyncio_aliases.add(bound)
                elif alias.name == "yaml":
                    yaml_aliases.add(bound)
                elif alias.name == "importlib":
                    importlib_aliases.add(bound)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                bound = alias.asname or alias.name
                if mod == "os" and alias.name in os_danger_funcs:
                    os_direct_funcs[bound] = f"os.{alias.name}"
                elif mod == "subprocess" and alias.name in subproc_names:
                    subprocess_direct_funcs[bound] = alias.name
                elif mod == "subprocess" and alias.name in subproc_shell_getters:
                    subprocess_getoutput_direct[bound] = f"subprocess.{alias.name}"
                elif mod in ("pickle", "marshal", "joblib", "dill") and alias.name in ("load", "loads"):
                    deser_direct_funcs[bound] = f"{mod}.{alias.name}"
                elif mod == "shelve" and alias.name == "open":
                    shelve_direct_open.add(bound)
                elif mod == "torch" and alias.name == "load":
                    torch_direct_load.add(bound)
                elif mod == "numpy" and alias.name == "load":
                    numpy_direct_load.add(bound)
                elif mod == "pty" and alias.name == "spawn":
                    pty_direct_spawn.add(bound)
                elif mod == "asyncio" and alias.name == "create_subprocess_shell":
                    asyncio_direct_shell.add(bound)
                elif mod == "yaml" and alias.name == "load":
                    yaml_direct_load.add(bound)
                elif mod == "importlib" and alias.name == "import_module":
                    importlib_direct.add(bound)
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                bname = (
                    base.id
                    if isinstance(base, ast.Name)
                    else (base.attr if isinstance(base, ast.Attribute) else "")
                )
                if bname in safe_yaml_loaders:
                    safe_yaml_loaders.add(node.name)

    def _has_unsafe_shell_kw(call_node: ast.Call) -> bool:
        for kw in call_node.keywords:
            if kw.arg == "shell":
                if isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    return False
                return True
        return False

    def _kw_is_const_true(call_node: ast.Call, kw_name: str) -> bool:
        for kw in call_node.keywords:
            if kw.arg == kw_name:
                return isinstance(kw.value, ast.Constant) and kw.value.value is True
        return False

    def _dynamic_import_info(expr: ast.AST) -> tuple[str, str] | None:
        if not isinstance(expr, ast.Call):
            return None
        caller = ""
        if isinstance(expr.func, ast.Name):
            if expr.func.id == "__import__":
                caller = "__import__"
            elif expr.func.id in importlib_direct:
                caller = "importlib.import_module"
        elif (
            isinstance(expr.func, ast.Attribute)
            and isinstance(expr.func.value, ast.Name)
            and expr.func.value.id in importlib_aliases
            and expr.func.attr == "import_module"
        ):
            caller = "importlib.import_module"
        if caller and expr.args:
            arg0 = expr.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                return (caller, arg0.value.split(".")[0])
            return (caller, "<dynamic>")
        return None

    def _indirect_shell_argv(call_node: ast.Call) -> str | None:
        cmd_node = call_node.args[0] if call_node.args else None
        if cmd_node is None:
            for kw in call_node.keywords:
                if kw.arg == "args":
                    cmd_node = kw.value
                    break
        if not isinstance(cmd_node, (ast.List, ast.Tuple)) or len(cmd_node.elts) < 2:
            return None
        str_elts: list[str] = []
        for elt in cmd_node.elts[:3]:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                str_elts.append(elt.value)
            else:
                break
        if len(str_elts) < 2:
            return None
        idx = 0
        if str_elts[0].lower() in ("env", "/usr/bin/env") and len(str_elts) >= 3:
            idx = 1
        if (
            str_elts[idx].lower() in shell_bins
            and idx + 1 < len(str_elts)
            and str_elts[idx + 1].lower() in shell_exec_flags
        ):
            return f"{str_elts[idx]} {str_elts[idx + 1]}"
        return None

    def _is_sensitive_getattr_target(target_node: ast.AST) -> bool:
        sensitive_names = (
            os_aliases
            | {"os"}
            | subprocess_aliases
            | {"subprocess"}
            | builtins_aliases
            | {"builtins", "__builtins__"}
            | set(deser_aliases.keys())
            | shelve_aliases
            | torch_aliases
            | pty_aliases
            | asyncio_aliases
        )
        if isinstance(target_node, ast.Name):
            return target_node.id in sensitive_names
        dyn_info = _dynamic_import_info(target_node)
        if dyn_info is not None:
            dyn_caller, dyn_mod = dyn_info
            if dyn_mod in sensitive_import_mods:
                return True
            if dyn_mod == "<dynamic>" and dyn_caller == "__import__":
                return True
        return False

    def _is_sensitive_subscript_target(target_node: ast.AST) -> bool:
        if isinstance(target_node, ast.Name) and target_node.id == "__builtins__":
            return True
        if isinstance(target_node, ast.Attribute) and target_node.attr == "__dict__":
            return _is_sensitive_getattr_target(target_node.value)
        if (
            isinstance(target_node, ast.Call)
            and isinstance(target_node.func, ast.Name)
            and target_node.func.id == "vars"
            and target_node.args
        ):
            return _is_sensitive_getattr_target(target_node.args[0])
        return False

    def _yaml_load_has_safe_loader(call_node: ast.Call) -> bool:
        for kw in call_node.keywords:
            if kw.arg == "Loader":
                loader_name = (
                    kw.value.id
                    if isinstance(kw.value, ast.Name)
                    else (
                        kw.value.attr
                        if isinstance(kw.value, ast.Attribute)
                        else ""
                    )
                )
                if loader_name in safe_yaml_loaders:
                    return True
        return False

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Name):
            if fn.id in ("eval", "exec"):
                flags.append(f"{rel_key}:{node.lineno}: Python {fn.id}() call")
            elif fn.id == "getattr" and len(node.args) >= 2:
                if _is_sensitive_getattr_target(node.args[0]):
                    attr_arg = node.args[1]
                    if (
                        isinstance(attr_arg, ast.Constant)
                        and isinstance(attr_arg.value, str)
                        and attr_arg.value in dangerous_getattr_attrs
                    ):
                        flags.append(
                            f"{rel_key}:{node.lineno}: Dynamic getattr(..., '{attr_arg.value}') call"
                        )
                    elif not isinstance(attr_arg, ast.Constant):
                        flags.append(
                            f"{rel_key}:{node.lineno}: Dynamic non-constant getattr() on sensitive module"
                        )
            elif fn.id in os_direct_funcs:
                flags.append(
                    f"{rel_key}:{node.lineno}: Python {os_direct_funcs[fn.id]}() call"
                )
            elif fn.id in subprocess_getoutput_direct:
                flags.append(
                    f"{rel_key}:{node.lineno}: Python {subprocess_getoutput_direct[fn.id]}() shell call"
                )
            elif fn.id in subprocess_direct_funcs:
                if _has_unsafe_shell_kw(node):
                    flags.append(
                        f"{rel_key}:{node.lineno}: subprocess.{subprocess_direct_funcs[fn.id]}(..., shell!=False)"
                    )
                else:
                    sh_desc = _indirect_shell_argv(node)
                    if sh_desc:
                        flags.append(
                            f"{rel_key}:{node.lineno}: subprocess.{subprocess_direct_funcs[fn.id]}(...) indirect shell via '{sh_desc}'"
                        )
            elif fn.id in deser_direct_funcs:
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via {deser_direct_funcs[fn.id]}()"
                )
            elif fn.id in shelve_direct_open:
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via shelve.open()"
                )
            elif fn.id in torch_direct_load and not _kw_is_const_true(node, "weights_only"):
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via torch.load() without weights_only=True"
                )
            elif fn.id in numpy_direct_load and _kw_is_const_true(node, "allow_pickle"):
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via numpy.load(..., allow_pickle=True)"
                )
            elif fn.id in pty_direct_spawn:
                flags.append(
                    f"{rel_key}:{node.lineno}: Python pty.spawn() shell call"
                )
            elif fn.id in asyncio_direct_shell:
                flags.append(
                    f"{rel_key}:{node.lineno}: Python asyncio.create_subprocess_shell() call"
                )
            elif fn.id in yaml_direct_load and not _yaml_load_has_safe_loader(node):
                flags.append(
                    f"{rel_key}:{node.lineno}: yaml.load() without SafeLoader"
                )
            elif fn.id in ("__import__", "compile") or fn.id in importlib_direct:
                advisories.append(
                    f"{rel_key}:{node.lineno}: Dynamic Python {fn.id}() call"
                )
        elif isinstance(fn, ast.Attribute):
            attr = fn.attr
            base = fn.value.id if isinstance(fn.value, ast.Name) else ""
            dyn_info = _dynamic_import_info(fn.value) if not base else None
            if dyn_info is not None:
                dyn_caller, dyn_mod = dyn_info
                if (dyn_mod == "<dynamic>" or dyn_mod in sensitive_import_mods) and (
                    attr in dangerous_getattr_attrs
                    or (dyn_mod == "shelve" and attr == "open")
                ):
                    flags.append(
                        f"{rel_key}:{node.lineno}: Dynamic import call {dyn_caller}('{dyn_mod}').{attr}()"
                    )
            elif (base in os_aliases or base == "os") and attr in os_danger_funcs:
                flags.append(f"{rel_key}:{node.lineno}: Python os.{attr}() call")
            elif (
                base in builtins_aliases or base in ("builtins", "__builtins__")
            ) and attr in ("eval", "exec"):
                flags.append(f"{rel_key}:{node.lineno}: Python builtins.{attr}() call")
            elif (base in subprocess_aliases or base == "subprocess") and attr in subproc_shell_getters:
                flags.append(f"{rel_key}:{node.lineno}: Python subprocess.{attr}() shell call")
            elif attr in subproc_names and (
                base in subprocess_aliases or base == "subprocess" or not subprocess_aliases
            ):
                if _has_unsafe_shell_kw(node):
                    flags.append(
                        f"{rel_key}:{node.lineno}: subprocess.{attr}(..., shell!=False)"
                    )
                else:
                    sh_desc = _indirect_shell_argv(node)
                    if sh_desc:
                        flags.append(
                            f"{rel_key}:{node.lineno}: subprocess.{attr}(...) indirect shell via '{sh_desc}'"
                        )
            elif base in deser_aliases and attr in ("loads", "load"):
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via {deser_aliases[base]}.{attr}()"
                )
            elif base in shelve_aliases and attr == "open":
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via shelve.open()"
                )
            elif base in torch_aliases and attr == "load" and not _kw_is_const_true(node, "weights_only"):
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via torch.load() without weights_only=True"
                )
            elif base in numpy_aliases and attr == "load" and _kw_is_const_true(node, "allow_pickle"):
                flags.append(
                    f"{rel_key}:{node.lineno}: Unsafe deserialization via numpy.load(..., allow_pickle=True)"
                )
            elif base in pty_aliases and attr == "spawn":
                flags.append(f"{rel_key}:{node.lineno}: Python pty.spawn() shell call")
            elif base in asyncio_aliases and attr == "create_subprocess_shell":
                flags.append(
                    f"{rel_key}:{node.lineno}: Python asyncio.create_subprocess_shell() call"
                )
            elif (base in yaml_aliases or base == "yaml") and attr == "load":
                if not _yaml_load_has_safe_loader(node):
                    flags.append(
                        f"{rel_key}:{node.lineno}: yaml.load() without SafeLoader"
                    )
            elif base in importlib_aliases and attr == "import_module":
                advisories.append(
                    f"{rel_key}:{node.lineno}: Dynamic Python importlib.import_module() call"
                )
        elif isinstance(fn, ast.Subscript) and _is_sensitive_subscript_target(fn.value):
            key_node = fn.slice
            if (
                isinstance(key_node, ast.Constant)
                and isinstance(key_node.value, str)
                and key_node.value in dangerous_getattr_attrs
            ):
                flags.append(
                    f"{rel_key}:{node.lineno}: Dynamic subscript lookup ['{key_node.value}']() on sensitive namespace"
                )
            elif not isinstance(key_node, ast.Constant):
                flags.append(
                    f"{rel_key}:{node.lineno}: Dynamic non-constant subscript call on sensitive namespace"
                )
    return (flags, advisories)


def check_hidden_unicode(rel_key: str, text: str) -> str | None:
    """Return a security flag if hidden/bidi Unicode appears outside optional UTF-8 BOM or allowlist."""
    if rel_key in HIDDEN_UNICODE_ALLOWLIST:
        return None
    body = text[1:] if text.startswith("\ufeff") else text
    um = HIDDEN_UNICODE_RE.search(body)
    if um:
        return f"{rel_key}: Hidden/bidi Unicode character U+{ord(um.group(0)):04X}"
    return None


def check_script_content(
    rel_key: str, suffix: str, content: str
) -> tuple[list[str], list[str]]:
    """Return (security_flags, advisory_warnings) for an executable script."""
    flags: list[str] = []
    advisories: list[str] = []
    uni_flag = check_hidden_unicode(rel_key, content)
    if uni_flag:
        flags.append(uni_flag)

    for pat, msg in SCRIPT_DANGER_PATTERNS:
        if re.search(pat, content):
            flags.append(f"{rel_key}: {msg}")

    eff_suffix = infer_script_suffix(suffix, content)
    if eff_suffix == ".py":
        py_flags, py_adv = check_python_ast(content, rel_key)
        flags.extend(py_flags)
        advisories.extend(py_adv)
    elif eff_suffix in (".sh", ".bash"):
        for pat, msg in BASH_ADVISORY_PATTERNS:
            if re.search(pat, content):
                advisories.append(f"{rel_key}: {msg}")
    elif eff_suffix in (".js", ".ts", ".mjs", ".cjs"):
        for pat, msg in JS_TS_DANGER_PATTERNS:
            if re.search(pat, content):
                flags.append(f"{rel_key}: {msg}")
    elif eff_suffix == ".ps1":
        for pat, msg in PS1_DANGER_PATTERNS:
            if re.search(pat, content):
                flags.append(f"{rel_key}: {msg}")
    elif eff_suffix == ".rb":
        for pat, msg in RUBY_DANGER_PATTERNS:
            if re.search(pat, content):
                flags.append(f"{rel_key}: {msg}")
    elif eff_suffix == ".pl":
        for pat, msg in PERL_DANGER_PATTERNS:
            if re.search(pat, content):
                flags.append(f"{rel_key}: {msg}")
    return (flags, advisories)


def find_shell_preprocessing(md_text: str) -> list[str]:
    """Detect Claude Code shell preprocessing syntax !`command` outside fenced code blocks."""
    cleaned = strip_fenced_code(md_text)
    hits: list[str] = []
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == "`":
            # Count consecutive backticks opening an inline code span
            run = 1
            while i + run < n and cleaned[i + run] == "`":
                run += 1
            prev = cleaned[i - 1] if i > 0 else ""
            prev2 = cleaned[i - 2] if i > 1 else ""
            is_preproc = run == 1 and prev == "!" and prev2 != "\\" and not prev2.isalnum()
            # Find matching closing backtick run of exact same length
            j = i + run
            found_close = -1
            while j < n:
                if cleaned[j] == "`":
                    crun = 1
                    while j + crun < n and cleaned[j + crun] == "`":
                        crun += 1
                    if crun == run:
                        found_close = j
                        break
                    j += crun
                else:
                    j += 1
            if found_close != -1:
                inner = cleaned[i + run : found_close].strip()
                if is_preproc and inner and "\n" not in inner:
                    hits.append(inner[:80])
                i = found_close + run
            else:
                i += run
        else:
            i += 1
    return hits


def check_structural_skill_attacks(
    sdir: Path, dirname: str, fm_parsed: dict | None, md_text: str
) -> list[str]:
    """Check for frontmatter hooks, shell preprocessing, lifecycle hooks, conftest.py, and compiled binaries."""
    flags: list[str] = []

    if isinstance(fm_parsed, dict):
        for k in fm_parsed.keys():
            if isinstance(k, str) and k.strip().lower() in FRONTMATTER_HOOK_KEYS:
                flags.append(
                    f"{dirname}/SKILL.md: Disallowed frontmatter hook key '{k}'"
                )
    else:
        fm_m = re.match(r"^---\s*\n(.*?)\n---", md_text, re.DOTALL)
        if fm_m:
            for hm in re.finditer(
                r"(?im)^\s*(hooks|PreToolUse|PostToolUse)\s*:", fm_m.group(1)
            ):
                flags.append(
                    f"{dirname}/SKILL.md: Disallowed frontmatter hook key '{hm.group(1)}'"
                )

    if dirname not in DEFENSIVE_PROMPT_ALLOWLIST:
        for cmd in find_shell_preprocessing(md_text):
            flags.append(
                f"{dirname}/SKILL.md: Shell preprocessing syntax !`{cmd}` detected"
            )

    if sdir.is_dir():
        for fpath in sdir.rglob("*"):
            if not fpath.is_file() or fpath.is_symlink():
                continue
            rel = fpath.relative_to(sdir).as_posix()
            lo = fpath.name.lower()
            if lo == "conftest.py":
                flags.append(
                    f"{dirname}/{rel}: Auto-executed pytest conftest.py not allowed inside skill"
                )
            elif lo == "package.json":
                try:
                    pkg = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    pkg = None
                if isinstance(pkg, dict) and isinstance(pkg.get("scripts"), dict):
                    for hook in PKG_LIFECYCLE_HOOKS:
                        if hook in pkg["scripts"]:
                            flags.append(
                                f"{dirname}/{rel}: Auto-executed npm lifecycle hook '{hook}' in package.json"
                            )
            if fpath.suffix.lower() in DISALLOWED_BINARY_EXTS:
                flags.append(
                    f"{dirname}/{rel}: Unexpected compiled binary file ({fpath.suffix.lower()})"
                )

    return flags


def check_skill_md_security(dirname: str, text: str) -> tuple[list[str], list[str]]:
    """Return (security_flags, advisory_warnings) for a SKILL.md file."""
    flags: list[str] = []
    advisories: list[str] = []
    uni_flag = check_hidden_unicode(f"{dirname}/SKILL.md", text)
    if uni_flag:
        flags.append(uni_flag)

    if SKILL_MD_REMOTE_SHELL_RE.search(text):
        advisories.append(
            f"{dirname}/SKILL.md: Mentions remote pipe-to-shell command (curl/wget | sh)"
        )

    comment_scan_text = (
        strip_fenced_code(text) if dirname in DEFENSIVE_PROMPT_ALLOWLIST else text
    )
    for cm in re.finditer(r"<!--(.*?)-->", comment_scan_text, re.DOTALL):
        if HTML_COMMENT_SUSPICIOUS_RE.search(cm.group(1)):
            flags.append(
                f"{dirname}/SKILL.md: Suspicious instruction inside HTML comment"
            )

    if dirname not in DEFENSIVE_PROMPT_ALLOWLIST:
        for pat, msg in PROMPT_INJECTION_PATTERNS:
            if re.search(pat, text, re.IGNORECASE):
                flags.append(f"{dirname}/SKILL.md: {msg} (pattern: {pat})")
    return (flags, advisories)


def check_supporting_md_security(
    dirname: str, rel_key: str, text: str
) -> list[str]:
    """Return security_flags for supporting markdown files (e.g. references/*.md)."""
    flags: list[str] = []
    uni_flag = check_hidden_unicode(rel_key, text)
    if uni_flag:
        flags.append(uni_flag)

    comment_scan_text = (
        strip_fenced_code(text) if dirname in DEFENSIVE_PROMPT_ALLOWLIST else text
    )
    for cm in re.finditer(r"<!--(.*?)-->", comment_scan_text, re.DOTALL):
        if HTML_COMMENT_SUSPICIOUS_RE.search(cm.group(1)):
            flags.append(f"{rel_key}: Suspicious instruction inside HTML comment")

    if dirname not in DEFENSIVE_PROMPT_ALLOWLIST:
        for pat, msg in PROMPT_INJECTION_PATTERNS:
            if re.search(pat, text, re.IGNORECASE):
                flags.append(f"{rel_key}: {msg} (pattern: {pat})")
    return flags


_DESC_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "build", "building", "by",
    "can", "code", "create", "creating", "do", "does", "for", "from", "guide",
    "help", "helps", "how", "in", "into", "is", "it", "its", "like", "make",
    "making", "need", "needs", "of", "on", "or", "patterns", "practices", "project",
    "projects", "should", "skill", "that", "the", "their", "this", "to", "use",
    "used", "user", "users", "using", "when", "with", "work", "working", "write",
    "writing", "your",
}


def tokenize_description(desc: str) -> set[str]:
    tokens = [t.rstrip(".") for t in re.findall(r"[a-z0-9][a-z0-9.+#_-]{1,}", desc.lower())]
    return {t for t in tokens if len(t) >= 3 and t not in _DESC_STOPWORDS}


def find_description_overlaps(
    descriptions: dict[str, str],
    threshold: float = 0.45,
    min_shared: int = 5,
    limit: int = 40,
) -> list[tuple[float, str, str, list[str]]]:
    """Find pairs of skills with high Jaccard overlap in description tokens."""
    tok_map = {k: tokenize_description(v) for k, v in descriptions.items()}
    names = sorted(tok_map.keys())
    hits: list[tuple[float, str, str, list[str]]] = []
    for i, a in enumerate(names):
        ta = tok_map[a]
        if len(ta) < min_shared:
            continue
        for b in names[i + 1 :]:
            tb = tok_map[b]
            if len(tb) < min_shared:
                continue
            inter = ta & tb
            if len(inter) < min_shared:
                continue
            score = len(inter) / len(ta | tb)
            if score >= threshold:
                hits.append((score, a, b, sorted(inter)[:6]))
    hits.sort(key=lambda x: (-x[0], x[1], x[2]))
    return hits[:limit]


def validate_preset_marketplaces(
    manifest: dict, root: Path = ROOT
) -> tuple[list[str], list[str]]:
    """Validate Cursor/Codex marketplace manifests and plugins/ preset bundles."""
    errors: list[str] = []
    sec_flags: list[str] = []
    presets: dict[str, dict] = manifest.get("presets", {})
    expected_plugins = {f"preset-{pid}": pdata for pid, pdata in presets.items()}

    # 1. Validate .cursor-plugin/marketplace.json
    cursor_mp = root / ".cursor-plugin" / "marketplace.json"
    if not cursor_mp.is_file():
        errors.append("Missing .cursor-plugin/marketplace.json")
    else:
        try:
            cmp_data = json.loads(cursor_mp.read_text(encoding="utf-8"))
            seen_cursor: set[str] = set()
            for entry in cmp_data.get("plugins", []):
                pname = entry.get("name", "")
                source = entry.get("source", "")
                if pname not in expected_plugins:
                    errors.append(
                        f".cursor-plugin/marketplace.json: unexpected plugin '{pname}'"
                    )
                    continue
                seen_cursor.add(pname)
                if source != f"plugins/{pname}":
                    errors.append(
                        f".cursor-plugin/marketplace.json ({pname}): expected source 'plugins/{pname}', got '{source}'"
                    )
            for missing in sorted(set(expected_plugins) - seen_cursor):
                errors.append(
                    f".cursor-plugin/marketplace.json: missing preset plugin '{missing}'"
                )
        except Exception as exc:
            errors.append(f".cursor-plugin/marketplace.json: invalid JSON ({exc})")

    # 2. Validate .agents/plugins/marketplace.json
    codex_mp = root / ".agents" / "plugins" / "marketplace.json"
    if not codex_mp.is_file():
        errors.append("Missing .agents/plugins/marketplace.json")
    else:
        try:
            xmp_data = json.loads(codex_mp.read_text(encoding="utf-8"))
            seen_codex: set[str] = set()
            for entry in xmp_data.get("plugins", []):
                pname = entry.get("name", "")
                src_obj = entry.get("source")
                if pname not in expected_plugins:
                    errors.append(
                        f".agents/plugins/marketplace.json: unexpected plugin '{pname}'"
                    )
                    continue
                seen_codex.add(pname)
                expected_src = {"source": "local", "path": f"./plugins/{pname}"}
                if src_obj != expected_src:
                    errors.append(
                        f".agents/plugins/marketplace.json ({pname}): unexpected source {src_obj!r}"
                    )
            for missing in sorted(set(expected_plugins) - seen_codex):
                errors.append(
                    f".agents/plugins/marketplace.json: missing preset plugin '{missing}'"
                )
        except Exception as exc:
            errors.append(f".agents/plugins/marketplace.json: invalid JSON ({exc})")

    # 3. Validate plugins/ directory structure, manifests, skill parity, and symlink absence
    plugins_root = root / "plugins"
    if not plugins_root.is_dir():
        errors.append("Missing plugins/ directory for Cursor and Codex preset bundles")
        return (errors, sec_flags)

    actual_plugin_dirs = sorted(p.name for p in plugins_root.iterdir() if p.is_dir())
    for extra in sorted(set(actual_plugin_dirs) - set(expected_plugins)):
        errors.append(f"plugins/: unexpected plugin directory '{extra}'")

    for pname, pdata in expected_plugins.items():
        pdir = plugins_root / pname
        if not pdir.is_dir():
            errors.append(f"plugins/{pname}: missing preset plugin directory")
            continue

        for fpath in pdir.rglob("*"):
            if fpath.is_symlink():
                rel = fpath.relative_to(root).as_posix()
                sec_flags.append(f"{rel}: Unexpected symlink inside plugin bundle")

        for sub in (".cursor-plugin/plugin.json", ".codex-plugin/plugin.json"):
            mpath = pdir / sub
            if not mpath.is_file():
                errors.append(f"plugins/{pname}: missing {sub}")
                continue
            try:
                mjson = json.loads(mpath.read_text(encoding="utf-8"))
                if mjson.get("name") != pname:
                    errors.append(
                        f"plugins/{pname}/{sub}: name '{mjson.get('name')}' != '{pname}'"
                    )
                if mjson.get("skills") != "./skills/":
                    errors.append(
                        f"plugins/{pname}/{sub}: skills must be './skills/'"
                    )
            except Exception as exc:
                errors.append(f"plugins/{pname}/{sub}: invalid JSON ({exc})")

        pskills_dir = pdir / "skills"
        if not pskills_dir.is_dir():
            errors.append(f"plugins/{pname}: missing skills/ directory")
            continue

        actual_bundled = {p.name for p in pskills_dir.iterdir() if p.is_dir()}
        expected_bundled = set(pdata.get("skills", []))
        for missing_sk in sorted(expected_bundled - actual_bundled):
            errors.append(
                f"plugins/{pname}/skills: missing preset skill '{missing_sk}'"
            )
        for extra_sk in sorted(actual_bundled - expected_bundled):
            errors.append(
                f"plugins/{pname}/skills: unexpected extra skill '{extra_sk}'"
            )
        for sk in sorted(expected_bundled & actual_bundled):
            if not (pskills_dir / sk / "SKILL.md").is_file():
                errors.append(f"plugins/{pname}/skills/{sk}: missing SKILL.md")

    return (errors, sec_flags)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate all vendored and local agent skills."
    )
    parser.add_argument(
        "--show-advisories",
        "-v",
        "--verbose",
        action="store_true",
        help="Print all advisory notices (e.g. SKILL.md curl|sh docs, dynamic imports, template syntax warnings)",
    )
    parser.add_argument(
        "--check-overlaps",
        action="store_true",
        help="Report skill pairs with high description token overlap (advisory audit for trigger collisions)",
    )
    args = parser.parse_args(argv)

    if yaml is None:
        print(
            "ERROR: PyYAML is required for strict YAML frontmatter validation. "
            "Install it with: python3 -m pip install pyyaml",
            file=sys.stderr,
        )
        return 1

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    local_names = {x["dest"] for x in manifest.get("local_skills", [])}
    manifest_names = set(local_names)
    expected_license_by_skill: dict[str, str] = {}

    errors: list[str] = []
    warnings: list[str] = []
    advisories: list[str] = []
    security_flags: list[str] = []
    seen_fm_names: dict[str, str] = {}

    for loc in manifest.get("local_skills", []):
        dest = loc.get("dest", "")
        lic = loc.get("license", "")
        if not SAFE_DEST_RE.match(dest) or ".." in dest:
            errors.append(f"manifest.json local_skills: unsafe dest name '{dest}'")
        if lic not in LICENSE_PATTERNS:
            errors.append(
                f"manifest.json local_skills ({dest}): unsupported license '{lic}'"
            )
        else:
            expected_license_by_skill[dest] = lic

    # Validate reference_guides paths exist
    for rg in manifest.get("reference_guides", []):
        rg_path = ROOT / rg.get("path", "")
        if not rg.get("path") or not rg_path.exists():
            errors.append(
                f"manifest.json reference_guides ({rg.get('name', '?')}): missing path '{rg.get('path', '')}'"
            )

    for src in manifest.get("sources", []):
        repo = src.get("repo", "<unknown>")
        stype = src.get("source_type", "")
        lic = src.get("license", "")
        if stype not in VALID_SOURCE_TYPES:
            errors.append(
                f"manifest.json ({repo}): invalid or missing source_type '{stype}' (expected one of {sorted(VALID_SOURCE_TYPES)})"
            )
        if lic not in LICENSE_PATTERNS:
            errors.append(
                f"manifest.json ({repo}): unsupported license '{lic}' (expected one of {sorted(LICENSE_PATTERNS)})"
            )
        for entry in src["skills"]:
            dest = entry.get("dest", "")
            src_rel = entry.get("src", "")
            if not SAFE_DEST_RE.match(dest) or ".." in dest:
                errors.append(f"manifest.json ({repo}): unsafe dest name '{dest}'")
            if src_rel not in ("", ".") and (".." in Path(src_rel).parts or src_rel.startswith("/") or "\\" in src_rel):
                errors.append(f"manifest.json ({repo}): unsafe src path '{src_rel}'")
            manifest_names.add(dest)
            expected_license_by_skill[dest] = lic

    # Validate overlap_groups and presets integrity
    overlap_groups: dict[str, list[str]] = manifest.get("overlap_groups", {})
    skill_to_groups: dict[str, list[str]] = {}
    for gname, members in overlap_groups.items():
        for sk in members:
            if sk not in manifest_names:
                errors.append(
                    f"manifest.json overlap_groups.{gname}: unknown skill '{sk}'"
                )
            else:
                skill_to_groups.setdefault(sk, []).append(gname)

    presets: dict[str, dict] = manifest.get("presets", {})
    for pname, pdata in presets.items():
        pskills = pdata.get("skills", [])
        if not pskills:
            errors.append(f"manifest.json presets.{pname}: empty skills list")
        seen_groups: dict[str, str] = {}
        for sk in pskills:
            if sk not in manifest_names:
                errors.append(f"manifest.json presets.{pname}: unknown skill '{sk}'")
            for gname in skill_to_groups.get(sk, []):
                if gname in seen_groups:
                    errors.append(
                        f"manifest.json presets.{pname}: overlapping skills '{seen_groups[gname]}' and '{sk}' (group '{gname}')"
                    )
                seen_groups[gname] = sk

    actual_dirs = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir())
    missing_dirs = sorted(manifest_names - set(actual_dirs))
    extra_dirs = sorted(set(actual_dirs) - manifest_names)

    for d in missing_dirs:
        errors.append(f"Skill in manifest.json missing from skills/: {d}")
    for d in extra_dirs:
        warnings.append(
            f"Untracked directory in skills/ not listed in manifest.json: {d}"
        )

    script_count = 0
    skills_with_scripts = 0
    descriptions_by_skill: dict[str, str] = {}
    for dirname in actual_dirs:
        sdir = SKILLS_DIR / dirname
        skill_md = sdir / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"{dirname}: missing SKILL.md")
            continue

        text = skill_md.read_text(encoding="utf-8", errors="replace")
        has_fm, fm_name, fm_desc = parse_frontmatter(text)
        fm_parsed: dict | None = None
        if not has_fm:
            errors.append(f"{dirname}: missing YAML frontmatter in SKILL.md")
        else:
            fm_match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
            if fm_match:
                fm_raw = fm_match.group(1)
                try:
                    parsed = yaml.safe_load(fm_raw)
                    if not isinstance(parsed, dict):
                        errors.append(
                            f"{dirname}: YAML frontmatter must be a mapping"
                        )
                    else:
                        fm_parsed = parsed
                except Exception as exc:
                    errors.append(f"{dirname}: invalid YAML frontmatter ({exc})")
                for line_no, line in enumerate(fm_raw.splitlines(), 1):
                    km = re.match(r"^([A-Za-z0-9_-]+):\s+(.+)$", line)
                    if km:
                        val = km.group(2).strip()
                        if (
                            val not in ("|", ">", "|-", ">-", "|+", ">+")
                            and not val.startswith(('"', "'", "[", "{"))
                            and (": " in val or val.endswith(":"))
                        ):
                            errors.append(
                                f"{dirname}: line {line_no} has unquoted ': ' in YAML scalar (breaks strict YAML parsers like npx skills)"
                            )
            if not fm_name:
                errors.append(f"{dirname}: missing 'name' in frontmatter")
            elif fm_name != dirname:
                errors.append(
                    f"{dirname}: frontmatter name '{fm_name}' != folder name '{dirname}'"
                )
            elif fm_name in seen_fm_names:
                errors.append(
                    f"{dirname}: duplicate frontmatter name '{fm_name}' (already in {seen_fm_names[fm_name]})"
                )
            else:
                seen_fm_names[fm_name] = dirname

            if not fm_desc:
                errors.append(f"{dirname}: missing/empty 'description' in frontmatter")
            else:
                descriptions_by_skill[dirname] = fm_desc

        # License presence & text verification for all skills (vendored and local)
        lic_file = next(
            (
                sdir / f
                for f in ("LICENSE", "LICENSE.txt", "LICENSE.md")
                if (sdir / f).is_file()
            ),
            None,
        )
        if lic_file is None:
            errors.append(f"{dirname}: missing LICENSE file")
        else:
            exp_lic = expected_license_by_skill.get(dirname, "")
            if exp_lic:
                lic_txt = lic_file.read_text(encoding="utf-8", errors="replace")
                if not verify_license_text(lic_txt, exp_lic):
                    errors.append(
                        f"{dirname}: LICENSE file text does not match declared '{exp_lic}' license in manifest.json"
                    )
        errors.extend(check_nested_licenses(sdir, dirname, fm_parsed))

        # Relative link check (internal -> warnings, cross-folder ../ -> advisories)
        link_warns, link_advs = check_relative_links(sdir, skill_md, text)
        for w in link_warns:
            warnings.append(f"{dirname}: {w}")
        for a in link_advs:
            advisories.append(f"{dirname}: {a}")

        # SKILL.md security and structural attack checks
        md_flags, md_adv = check_skill_md_security(dirname, text)
        security_flags.extend(md_flags)
        advisories.extend(md_adv)
        security_flags.extend(
            check_structural_skill_attacks(sdir, dirname, fm_parsed, text)
        )

        # Walk all files in skill dir for symlinks, large binaries, supporting markdown/text data, and executable scripts
        dir_has_scripts = False
        for fpath in sdir.rglob("*"):
            rel_posix = fpath.relative_to(sdir).as_posix()
            rel_key = f"{dirname}/{rel_posix}"
            if fpath.is_symlink():
                security_flags.append(
                    f"{rel_key}: Unexpected symlink inside vendored skill directory"
                )
                continue
            if not fpath.is_file():
                continue
            size = fpath.stat().st_size
            if size > MAX_FILE_BYTES:
                errors.append(
                    f"{dirname}: file exceeds 5 MiB ({size} bytes): {fpath.relative_to(sdir)}"
                )
            suffix_lo = fpath.suffix.lower()
            if is_executable_script(sdir, fpath):
                dir_has_scripts = True
                script_count += 1
                try:
                    content = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if rel_key in SECURITY_SCANNER_ALLOWLIST:
                    uni_flag = check_hidden_unicode(rel_key, content)
                    if uni_flag:
                        security_flags.append(uni_flag)
                    continue
                s_flags, s_adv = check_script_content(rel_key, suffix_lo, content)
                security_flags.extend(s_flags)
                advisories.extend(s_adv)
            elif (suffix_lo == ".md" and rel_posix != "SKILL.md") or (
                suffix_lo in TEXT_DATA_EXTS
            ):
                try:
                    txt_content = fpath.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                security_flags.extend(
                    check_supporting_md_security(dirname, rel_key, txt_content)
                )
        if dir_has_scripts:
            skills_with_scripts += 1

    prompt_only = len(seen_fm_names) - skills_with_scripts
    print(
        f"Validated {len(actual_dirs)} skill directories "
        f"({prompt_only} prompt-only, {skills_with_scripts} with executable scripts, {script_count} scripts scanned)."
    )

    # Validate .claude-plugin/marketplace.json category & preset groupings
    mp_path = ROOT / ".claude-plugin" / "marketplace.json"
    if not mp_path.is_file():
        errors.append(
            "Missing .claude-plugin/marketplace.json for npx skills category grouping"
        )
    else:
        try:
            mp = json.loads(mp_path.read_text(encoding="utf-8"))
            grouped_skills: set[str] = set()
            for plugin in mp.get("plugins", []):
                pname = plugin.get("name", "")
                if not pname:
                    errors.append("marketplace.json: plugin entry missing 'name'")
                for sp in plugin.get("skills", []):
                    if not sp.startswith("./"):
                        errors.append(
                            f"marketplace.json ({pname}): skill path must start with './': {sp}"
                        )
                        continue
                    target = (ROOT / sp).resolve()
                    if not (target / "SKILL.md").is_file():
                        errors.append(
                            f"marketplace.json ({pname}): missing SKILL.md at {sp}"
                        )
                    elif not pname.startswith("preset-"):
                        grouped_skills.add(target.name)
            expected_grouped = set(seen_fm_names.keys())
            ungrouped = sorted(expected_grouped - grouped_skills)
            for u in ungrouped:
                errors.append(
                    f"marketplace.json: skill '{u}' is not assigned to any category group"
                )
        except Exception as exc:
            errors.append(f"marketplace.json: failed to parse JSON ({exc})")

    # Validate Cursor/Codex marketplaces and preset plugin bundles
    preset_errs, preset_sec = validate_preset_marketplaces(manifest, root=ROOT)
    errors.extend(preset_errs)
    security_flags.extend(preset_sec)

    print(f"  Errors:         {len(errors)}")
    print(f"  Security flags: {len(security_flags)}")
    print(f"  Warnings:       {len(warnings)}")
    print(f"  Advisories:     {len(advisories)}")

    if errors:
        print("\n=== ERRORS ===")
        for e in errors:
            print(f"  [ERROR] {e}")

    if security_flags:
        print("\n=== SECURITY FLAGS ===")
        for s in security_flags:
            print(f"  [SEC]   {s}")

    if warnings:
        print("\n=== WARNINGS ===")
        for w in warnings[:40]:
            print(f"  [WARN]  {w}")
        if len(warnings) > 40:
            print(f"  ... (+{len(warnings) - 40} more warnings)")

    if advisories:
        if args.show_advisories:
            print("\n=== ADVISORIES ===")
            for a in advisories:
                print(f"  [ADV]   {a}")
        else:
            print(
                f"\nTip: run 'python3 scripts/validate-skills.py --show-advisories' to inspect all {len(advisories)} advisory notice(s)."
            )

    if args.check_overlaps:
        overlaps = find_description_overlaps(descriptions_by_skill)
        print(f"\n=== DESCRIPTION OVERLAP AUDIT ({len(overlaps)} high-similarity pairs) ===")
        for score, a, b, shared in overlaps:
            print(f"  [{score:.2f}] {a} <-> {b} (shared: {', '.join(shared)})")

    return 1 if (errors or security_flags) else 0


if __name__ == "__main__":
    sys.exit(main())
