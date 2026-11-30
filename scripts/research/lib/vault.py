# SPDX-FileCopyrightText: 2026 Eugeniu Ghelbur and contributors
# SPDX-License-Identifier: MIT
# Author: Eugeniu Ghelbur (AI Automation Engineer working on agent memory), https://github.com/eugeniughelbur/obsidian-second-brain
# Questions or consulting: e.ghelbur@gmail.com | https://www.linkedin.com/in/eugeniu-ghelbur/ | More: https://theaioperator.io | https://x.com/eugeniu_ghelbur
"""Writes AI-first research notes to the Obsidian vault.

Each note follows the AI-first vault rule:
1. Self-contained context
2. "For future agent" preamble
3. Rich frontmatter
4. Recency markers per claim
5. Sources preserved verbatim
6. Mandatory wikilinks
7. Confidence levels (where applicable)
"""

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .config import VAULT_PATH

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from note_io import NoteChangedError, read_exact, write_exact_if_unchanged  # noqa: E402

# Subfolder routing per command (relative to vault root, under Research/)
SUBFOLDERS = {
    "x-read":      Path("Research") / "X-reads",
    "x-pulse":     Path("Research") / "X-pulse",
    "research":    Path("Research") / "Web",
    "research-deep": Path("Research") / "Deep",
    "youtube":     Path("Research") / "YouTube",
    "podcast":     Path("Research") / "Podcasts",
}


def slugify(text: str, max_len: int = 80) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", " ", text).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:max_len].strip().rstrip(" -")


def filename_for(command: str, topic: str) -> str:
    date = datetime.now().strftime("%Y-%m-%d")
    slug = slugify(topic) or "untitled"
    return f"{date} - {slug}.md"


def write_note(command: str, topic: str, frontmatter: dict[str, Any], body: str) -> Path:
    """Write a research note to the vault. Returns the absolute path."""
    if command not in SUBFOLDERS:
        raise ValueError(f"Unknown command: {command}")
    folder = VAULT_PATH / SUBFOLDERS[command]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename_for(command, topic)
    # The same topic researched twice on one day used to overwrite the first
    # note. Keep both: the second run lands beside it with a numeric suffix.
    n = 2
    while path.exists():
        path = folder / f"{Path(filename_for(command, topic)).stem} ({n}).md"
        n += 1

    fm_lines = ["---"]
    for k, v in frontmatter.items():
        fm_lines.append(_yaml_kv(k, v))
    fm_lines.append("---")
    fm_text = "\n".join(fm_lines)

    full = f"{fm_text}\n\n{body.strip()}\n"
    # UTF-8 bytes with no newline translation, here and in the two appenders
    # below: the platform default on Windows is the ANSI code page, where a note
    # carrying a character the page cannot encode (a CJK word, on a
    # Western-European system) failed to save and one it can encode was saved as
    # bytes Obsidian reads as mojibake. Create-only, and through the vault's
    # transaction helper when it has one (see note_io).
    write_exact_if_unchanged(path, full, None, vault_root=VAULT_PATH)
    return path


def _match_newlines(existing: str, addition: str) -> str:
    """Write an appended block in the file's own line-ending style."""
    if "\r\n" in existing:
        return addition.replace("\r\n", "\n").replace("\n", "\r\n")
    return addition


def _yaml_kv(key: str, value: Any) -> str:
    if isinstance(value, list):
        if not value:
            return f"{key}: []"
        items = "\n".join(f"  - {_yaml_scalar(v)}" for v in value)
        return f"{key}:\n{items}"
    if isinstance(value, dict):
        items = "\n".join(f"  {k}: {_yaml_scalar(v)}" for k, v in value.items())
        return f"{key}:\n{items}"
    return f"{key}: {_yaml_scalar(value)}"


def _yaml_scalar(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if any(c in s for c in [":", "#", "\n", '"', "'", "[", "]", "{", "}"]) or s.strip() != s:
        s = s.replace('"', '\\"')
        return f'"{s}"'
    return s


def obsidian_uri(note_path: Path) -> str:
    """Build an obsidian://open?... URI that opens this note directly in Obsidian."""
    vault_name = VAULT_PATH.name
    rel = note_path.relative_to(VAULT_PATH)
    file_no_ext = str(rel).removesuffix(".md")
    return f"obsidian://open?vault={quote(vault_name)}&file={quote(file_no_ext)}"


def print_save_links(note_path: Path, file=None) -> None:
    """Print save confirmation with clickable Obsidian + VS Code links to the saved note.

    Also auto-opens the note in Obsidian unless disabled via RESEARCH_AUTOOPEN=0.
    """
    import os
    import subprocess
    import sys
    out = file or sys.stderr
    rel = note_path.relative_to(VAULT_PATH)
    uri = obsidian_uri(note_path)
    print(f"\n💾 Saved: {rel}", file=out)
    print(f"   📖 Open in Obsidian: {uri}", file=out)
    print(f"   ✏️  Open in VS Code:  code \"{note_path}\"", file=out)

    # Auto-open in Obsidian by default. Disable with RESEARCH_AUTOOPEN=0.
    if os.environ.get("RESEARCH_AUTOOPEN", "1") != "0":
        try:
            import platform
            # Platform-aware open: `open` on macOS, `xdg-open` on Linux,
            # `cmd /c start "" <uri>` on Windows (the empty "" is the window title).
            open_cmd = {
                "Darwin": ["open", uri],
                "Linux": ["xdg-open", uri],
                "Windows": ["cmd", "/c", "start", "", uri],
            }.get(platform.system(), ["open", uri])
            subprocess.run(open_cmd, check=False, timeout=5)
        except Exception:
            pass  # auto-open is a nice-to-have, never block the save flow


def append_to_log(operation_summary: str) -> bool:
    """Append one operation-log line per _CLAUDE.md rules. Returns True if appended.

    The vault's own convention decides where, as the MCP server's
    _append_log_line does: a per-day `Logs/YYYY-MM-DD.md` when `Logs/` exists
    (as /obsidian-init creates it, leaving log.md a pointer), else a dated
    section in log.md.

    A log that is not UTF-8 (one an earlier Windows run wrote in its code page)
    is left exactly as it is, as append_to_daily does: UTF-8 bytes appended to
    it would leave a file that decodes correctly as neither encoding. The
    refusal is said on stderr, so a run that saved its note but changed no log
    does not look like a silent success.
    """
    now = datetime.now()
    date = now.strftime("%Y-%m-%d")
    logs = VAULT_PATH / "Logs"
    if logs.is_dir():
        log_path = logs / f"{date}.md"
        entry = f"**{now.strftime('%H:%M')}** - research-toolkit | {operation_summary}\n"
    else:
        log_path = VAULT_PATH / "log.md"
        entry = f"\n## [{date}] research-toolkit | {operation_summary}\n"
    current = None
    if log_path.exists():
        current = read_exact(log_path)
        if current is None:
            print(
                f"[vault] {log_path.name} is not UTF-8 - left untouched, nothing appended. "
                "Re-save it as UTF-8 once (see the README FAQ) and re-run.",
                file=sys.stderr,
            )
            return False
    if current is None and logs.is_dir():
        # A new per-day file starts with its own frontmatter and heading.
        header = f"---\ntype: log\ndate: {date}\nai-first: true\n---\n\n# {date}\n\n"
        new_text = header + entry
    else:
        new_text = (current or "") + _match_newlines(current or "", entry)
    try:
        write_exact_if_unchanged(log_path, new_text, current, vault_root=VAULT_PATH)
    except NoteChangedError as exc:
        print(f"[vault] {log_path.name} not appended: {exc}", file=sys.stderr)
        return False
    return True


def append_to_daily(summary_md: str) -> bool:
    """Append a research summary to today's daily note. Returns True if appended.

    Both reasons for not appending - no daily note for today, or a daily note
    that is not UTF-8 - are said on stderr, since callers ignore the return
    value and the research note itself has already been saved by then.
    """
    date = datetime.now().strftime("%Y-%m-%d")
    # Both documented layouts (references/folder-map.md): wiki-style
    # `wiki/daily/` and Obsidian-style `Daily/`. Only the first was looked at,
    # so a `Daily/` vault never got a summary even with today's note present.
    candidates = [VAULT_PATH / "wiki" / "daily" / f"{date}.md", VAULT_PATH / "Daily" / f"{date}.md"]
    daily_path = next((p for p in candidates if p.exists()), candidates[0])
    if not daily_path.exists():
        print(
            f"[vault] no daily note at {daily_path.relative_to(VAULT_PATH)} - "
            "research summary not appended (the research note itself is saved).",
            file=sys.stderr,
        )
        return False
    current = read_exact(daily_path)
    if current is None:
        # Not UTF-8 (a note an earlier Windows run rewrote in its code page):
        # leave it as it is rather than rewrite it lossily, as note_io's rule says.
        print(
            f"[vault] {daily_path.name} is not UTF-8 - left untouched, research summary "
            "not appended. Re-save it as UTF-8 once (see the README FAQ) and re-run.",
            file=sys.stderr,
        )
        return False
    block = f"\n### Research - {datetime.now().strftime('%H:%M')}\n\n{summary_md.strip()}\n"
    if "## 🌙 Evening Review" in current:
        insert = _match_newlines(current, f"{block}\n---\n\n")
        new = current.replace("## 🌙 Evening Review", f"{insert}## 🌙 Evening Review", 1)
    else:
        new = current + _match_newlines(current, block)
    try:
        write_exact_if_unchanged(daily_path, new, current, vault_root=VAULT_PATH)
    except NoteChangedError as exc:
        print(f"[vault] {daily_path.name} not appended: {exc}", file=sys.stderr)
        return False
    return True
