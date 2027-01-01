"""Archive integrity verification utility for thu-learn-sdk (`thu-learn verify`)."""

from __future__ import annotations

import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .layout import get_layout

_ZH_LAYOUT = get_layout("zh")
_EN_LAYOUT = get_layout("en")

_ZH_DIRS = {
    _ZH_LAYOUT.dir_info,
    _ZH_LAYOUT.dir_notices,
    _ZH_LAYOUT.dir_courseware,
    _ZH_LAYOUT.dir_assignments,
    _ZH_LAYOUT.dir_videos,
    _ZH_LAYOUT.dir_discussions,
}
_EN_DIRS = {
    _EN_LAYOUT.dir_info,
    _EN_LAYOUT.dir_notices,
    _EN_LAYOUT.dir_courseware,
    _EN_LAYOUT.dir_assignments,
    _EN_LAYOUT.dir_videos,
    _EN_LAYOUT.dir_discussions,
}


@dataclass(slots=True)
class VerifyReport:
    root_dir: str
    courses_checked: int = 0
    total_files: int = 0
    total_bytes: int = 0
    pdfs_checked: int = 0
    zips_checked: int = 0
    media_checked: int = 0
    corrupt_pdfs: list[str] = field(default_factory=list)
    corrupt_zips: list[str] = field(default_factory=list)
    corrupt_media: list[str] = field(default_factory=list)
    part_files: list[str] = field(default_factory=list)
    zero_byte_files: list[str] = field(default_factory=list)
    layout_warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.corrupt_pdfs or self.corrupt_zips or self.corrupt_media or self.part_files)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["ok"] = self.ok
        return d


def _discover_course_dirs(root: Path) -> list[Path]:
    """Find archived course directories (single course dir, flat root, or semester-nested root)."""
    if (
        (root / ".thu_learn_manifest.json").exists()
        or (root / ".yuketang_manifest.json").exists()
        or any((root / m).is_dir() for m in (_ZH_DIRS | _EN_DIRS))
    ):
        return [root]
    subdirs = [p for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith(".")]
    found: list[Path] = []
    for d in subdirs:
        if (d / ".thu_learn_manifest.json").exists() or (d / ".yuketang_manifest.json").exists():
            found.append(d)
            continue
        # Check one level deeper for semester folders (e.g. 2025-2026-1/<course>)
        nested = [
            c
            for c in sorted(d.iterdir())
            if c.is_dir() and ((c / ".thu_learn_manifest.json").exists() or (c / ".yuketang_manifest.json").exists())
        ]
        if nested:
            found.extend(nested)
        elif any((d / m).is_dir() for m in (_ZH_DIRS | _EN_DIRS)):
            found.append(d)
    return found


def verify_archive(path: str | Path) -> VerifyReport:
    """Verify PDF, ZIP/Office, MP4/MP3 integrity, temporary .part files, and 00-05 layout compliance."""
    root = Path(path).expanduser().resolve()
    report = VerifyReport(root_dir=str(root))
    if not root.exists():
        report.layout_warnings.append(f"Directory does not exist: {root}")
        return report

    course_dirs = _discover_course_dirs(root)
    report.courses_checked = len(course_dirs)

    for cdir in course_dirs:
        top_dirs = {p.name for p in cdir.iterdir() if p.is_dir() and not p.name.startswith(".")}
        is_en = bool(top_dirs & _EN_DIRS) and not bool(top_dirs & _ZH_DIRS)
        expected = _EN_DIRS if is_en else _ZH_DIRS
        missing = sorted(expected - top_dirs)
        if missing:
            report.layout_warnings.append(f"{cdir.name}: missing {missing}")

        for p in cdir.rglob("*"):
            if not p.is_file() or p.name == ".DS_Store":
                continue
            rel = p.relative_to(root).as_posix()
            if p.name.endswith(".part"):
                report.part_files.append(rel)
                continue
            if p.name.startswith("."):
                continue

            sz = p.stat().st_size
            report.total_files += 1
            report.total_bytes += sz
            if sz == 0:
                report.zero_byte_files.append(rel)
                continue

            ext = p.suffix.lower()
            if ext == ".pdf":
                report.pdfs_checked += 1
                try:
                    with p.open("rb") as fh:
                        head = fh.read(16)
                        fh.seek(max(0, sz - 1024))
                        tail = fh.read(1024)
                    if b"%PDF-" not in head or b"%%EOF" not in tail:
                        report.corrupt_pdfs.append(rel)
                except Exception:
                    report.corrupt_pdfs.append(rel)
            elif ext in (".zip", ".pptx", ".docx", ".xlsx"):
                report.zips_checked += 1
                try:
                    with zipfile.ZipFile(p, "r") as zf:
                        if not zf.namelist():
                            report.corrupt_zips.append(rel)
                except Exception:
                    report.corrupt_zips.append(rel)
            elif ext in (".mp4", ".mp3"):
                report.media_checked += 1
                try:
                    with p.open("rb") as fh:
                        head = fh.read(16)
                    if ext == ".mp4":
                        if b"ftyp" not in head and b"moov" not in head and b"mdat" not in head:
                            report.corrupt_media.append(rel)
                    elif ext == ".mp3":
                        if not (
                            head.startswith(b"ID3")
                            or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
                        ):
                            report.corrupt_media.append(rel)
                except Exception:
                    report.corrupt_media.append(rel)

    return report
