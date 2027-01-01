"""Convert Rain Classroom .vtt / .srt subtitle files into clean readable Markdown transcripts."""

from __future__ import annotations

import re
from pathlib import Path

_TIMECODE_RE = re.compile(
    r"^(?P<start>\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?)\s*-->\s*(?P<end>\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?)"
)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_subtitle_cues(raw_text: str) -> list[tuple[str, str]]:
    """Parse VTT or SRT text into deduplicated (start_timestamp, cleaned_text) cues."""
    lines = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cues: list[tuple[str, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i].strip()
        m = _TIMECODE_RE.match(ln)
        if not m:
            i += 1
            continue
        start = m.group("start").replace(",", ".").split(".")[0]
        i += 1
        buf: list[str] = []
        while i < n and lines[i].strip():
            cleaned = _TAG_RE.sub("", lines[i]).strip()
            if cleaned:
                buf.append(cleaned)
            i += 1
        text = " ".join(buf).strip()
        if text and (not cues or cues[-1][1] != text):
            cues.append((start, text))
    return cues


def subtitle_to_markdown(sub_path: str | Path, output_md: str | Path | None = None) -> Path | None:
    """Convert a .vtt or .srt file into a clean timestamped Markdown transcript."""
    src = Path(sub_path).expanduser().resolve()
    if not src.is_file():
        return None
    raw = src.read_text(encoding="utf-8-sig", errors="replace")
    cues = parse_subtitle_cues(raw)
    if not cues:
        return None

    target = Path(output_md) if output_md else src.with_name(f"{src.stem}_讲稿.md")
    lines = [
        f"# {src.stem} — 课堂文字讲稿",
        "",
        f"> 来源字幕：`{src.name}` · 共 {len(cues)} 条字幕片段",
        "",
    ]
    for ts, txt in cues:
        lines.append(f"- `{ts}` {txt}")
    lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def convert_all_subtitles(root_dir: str | Path) -> list[Path]:
    """Find all .vtt/.srt files under root_dir and generate readable Markdown transcripts."""
    root = Path(root_dir).expanduser().resolve()
    created: list[Path] = []
    for ext in ("*.vtt", "*.srt"):
        for sub in sorted(root.rglob(ext)):
            if sub.name.startswith("."):
                continue
            out = subtitle_to_markdown(sub)
            if out:
                created.append(out)
    return created
