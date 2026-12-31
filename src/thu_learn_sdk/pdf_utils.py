"""Zero-dependency JPEG-to-PDF compiler for Rain Classroom slide decks."""

from __future__ import annotations

import struct
from pathlib import Path


def _parse_jpeg_info(data: bytes) -> tuple[int, int, int] | None:
    """Return (width, height, num_components) from a JPEG byte stream, or None if not a valid JPEG."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i < n:
        while i < n and data[i] != 0xFF:
            i += 1
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            break
        seg_len = struct.unpack(">H", data[i : i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            break
        # SOF0..SOF3, SOF5..SOF7, SOF9..SOF11, SOF13..SOF15
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 8:
                height, width, comps = struct.unpack(">HHB", data[i + 3 : i + 8])
                if width > 0 and height > 0 and comps in (1, 3, 4):
                    return width, height, comps
            break
        i += seg_len
    return None


def jpegs_to_pdf(image_paths: list[Path], output_pdf: Path) -> Path | None:
    """Compile a sequence of JPEG slide images into a single lossless PDF 1.4 file (stdlib only).

    Returns output_pdf on success, or None if no valid JPEG images were provided.
    """
    pages: list[tuple[bytes, int, int, int]] = []
    for p in image_paths:
        if not p.is_file():
            continue
        raw = p.read_bytes()
        info = _parse_jpeg_info(raw)
        if info:
            w, h, comps = info
            pages.append((raw, w, h, comps))

    if not pages:
        return None

    # PDF object numbering:
    # 1: Catalog
    # 2: Pages
    # For each page idx (0-based):
    #   img_id     = 3 + idx * 3
    #   content_id = 4 + idx * 3
    #   page_id    = 5 + idx * 3
    objects: list[bytes] = []
    page_ids: list[int] = [5 + i * 3 for i in range(len(pages))]

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode("ascii")
    objects.append(b"<< /Type /Pages /Kids [ " + kids + b" ] /Count " + str(len(pages)).encode("ascii") + b" >>")

    for idx, (raw, w, h, comps) in enumerate(pages):
        img_id = 3 + idx * 3
        content_id = 4 + idx * 3
        cs = b"/DeviceGray" if comps == 1 else (b"/DeviceCMYK" if comps == 4 else b"/DeviceRGB")

        img_dict = (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace {cs.decode('ascii')} /BitsPerComponent 8 "
            f"/Filter /DCTDecode /Length {len(raw)} >>\nstream\n"
        ).encode("ascii")
        objects.append(img_dict + raw + b"\nendstream")

        # Scale page to standard width 720pt while preserving exact slide aspect ratio
        pt_w = 720.0
        pt_h = round(pt_w * h / w, 2)
        cmd = f"q\n{pt_w:.2f} 0 0 {pt_h:.2f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
        objects.append(
            f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"endstream"
        )

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pt_w:.2f} {pt_h:.2f}] "
            f"/Resources << /XObject << /Im0 {img_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects.append(page_dict)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_pdf.with_suffix(".pdf.tmp")
    tmp.write_bytes(bytes(out))
    tmp.replace(output_pdf)
    return output_pdf
