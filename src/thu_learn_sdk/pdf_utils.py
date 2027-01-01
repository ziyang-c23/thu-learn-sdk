"""Zero-dependency JPEG & PNG to PDF 1.4 compiler for Rain Classroom slide decks."""

from __future__ import annotations

import struct
import zlib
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
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 8:
                height, width, comps = struct.unpack(">HHB", data[i + 3 : i + 8])
                if width > 0 and height > 0 and comps in (1, 3, 4):
                    return width, height, comps
            break
        i += seg_len
    return None


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


_ADAM7_PASSES = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)


def _unfilter_scanlines(raw: bytes, offset: int, width: int, height: int, bpp: int) -> tuple[bytearray, int] | None:
    """Unfilter `height` PNG scanlines starting at `offset` in `raw`."""
    stride = width * bpp
    needed = height * (stride + 1)
    if offset + needed > len(raw):
        return None
    recon = bytearray(height * stride)
    paeth = _paeth
    for y in range(height):
        row_start = offset + y * (stride + 1)
        ftype = raw[row_start]
        src_start = row_start + 1
        dst_off = y * stride
        if ftype == 0:
            recon[dst_off : dst_off + stride] = raw[src_start : src_start + stride]
            continue
        prev_off = (y - 1) * stride
        if ftype == 1:
            for x in range(bpp):
                recon[dst_off + x] = raw[src_start + x]
            for x in range(bpp, stride):
                recon[dst_off + x] = (raw[src_start + x] + recon[dst_off + x - bpp]) & 0xFF
        elif ftype == 2:
            if y == 0:
                recon[dst_off : dst_off + stride] = raw[src_start : src_start + stride]
            else:
                for x in range(stride):
                    recon[dst_off + x] = (raw[src_start + x] + recon[prev_off + x]) & 0xFF
        elif ftype == 3:
            for x in range(stride):
                left = recon[dst_off + x - bpp] if x >= bpp else 0
                up = recon[prev_off + x] if y > 0 else 0
                recon[dst_off + x] = (raw[src_start + x] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(stride):
                left = recon[dst_off + x - bpp] if x >= bpp else 0
                up = recon[prev_off + x] if y > 0 else 0
                up_left = recon[prev_off + x - bpp] if (y > 0 and x >= bpp) else 0
                recon[dst_off + x] = (raw[src_start + x] + paeth(left, up, up_left)) & 0xFF
        else:
            return None
    return recon, offset + needed


def _parse_png_to_rgb_flate(data: bytes) -> tuple[bytes, int, int, int] | None:
    """Decode 8-bit PNG (non-interlaced or Adam7 interlaced; Gray/RGB/Palette/GrayA/RGBA) into zlib PDF pixels."""
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    idat = bytearray()
    plte = b""
    trns = b""
    n = len(data)
    while pos + 8 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk) >= 13:
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", chunk[:13])
        elif ctype == b"PLTE":
            plte = chunk
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break

    if width <= 0 or height <= 0 or bit_depth != 8 or interlace not in (0, 1) or color_type not in (0, 2, 3, 4, 6):
        return None
    if color_type == 3 and not plte:
        return None

    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    try:
        raw = zlib.decompress(bytes(idat))
    except Exception:
        return None

    if interlace == 0:
        res = _unfilter_scanlines(raw, 0, width, height, bpp)
        if res is None:
            return None
        recon, _ = res
    else:
        recon = bytearray(width * height * bpp)
        off = 0
        row_bytes = width * bpp
        for x0, y0, dx, dy in _ADAM7_PASSES:
            pw = (width - x0 + dx - 1) // dx
            ph = (height - y0 + dy - 1) // dy
            if pw <= 0 or ph <= 0:
                continue
            res = _unfilter_scanlines(raw, off, pw, ph, bpp)
            if res is None:
                return None
            pass_buf, off = res
            p_stride = pw * bpp
            for py in range(ph):
                dy_off = (y0 + py * dy) * row_bytes
                py_off = py * p_stride
                for px in range(pw):
                    dst_i = dy_off + (x0 + px * dx) * bpp
                    src_i = py_off + px * bpp
                    recon[dst_i : dst_i + bpp] = pass_buf[src_i : src_i + bpp]

    # Expand Palette (indexed) PNG to RGB, compositing optional tRNS alpha onto white
    if color_type == 3:
        rgb = bytearray(width * height * 3)
        j = 0
        plen = len(plte) // 3
        tlen = len(trns)
        for idx in recon:
            if idx < plen:
                r, g, b = plte[idx * 3], plte[idx * 3 + 1], plte[idx * 3 + 2]
            else:
                r = g = b = 255
            if idx < tlen:
                a = trns[idx]
                inv = 255 - a
                r = (r * a + 255 * inv) // 255
                g = (g * a + 255 * inv) // 255
                b = (b * a + 255 * inv) // 255
            rgb[j] = r
            rgb[j + 1] = g
            rgb[j + 2] = b
            j += 3
        return zlib.compress(bytes(rgb), level=6), width, height, 3

    # Composite alpha onto white background if RGBA / GrayA
    if color_type == 6:
        rgb = bytearray(width * height * 3)
        j = 0
        for i in range(0, len(recon), 4):
            r, g, b, a = recon[i], recon[i + 1], recon[i + 2], recon[i + 3]
            inv = 255 - a
            rgb[j] = (r * a + 255 * inv) // 255
            rgb[j + 1] = (g * a + 255 * inv) // 255
            rgb[j + 2] = (b * a + 255 * inv) // 255
            j += 3
        return zlib.compress(bytes(rgb), level=6), width, height, 3
    if color_type == 4:
        gray = bytearray(width * height)
        j = 0
        for i in range(0, len(recon), 2):
            v, a = recon[i], recon[i + 1]
            gray[j] = (v * a + 255 * (255 - a)) // 255
            j += 1
        return zlib.compress(bytes(gray), level=6), width, height, 1

    return zlib.compress(bytes(recon), level=6), width, height, (1 if color_type == 0 else 3)


def images_to_pdf(image_paths: list[Path], output_pdf: Path) -> Path | None:
    """Compile a sequence of JPEG and/or PNG slide images into a single lossless PDF 1.4 file (stdlib only).

    Returns output_pdf on success, or None if no valid images were provided.
    """
    # tuple: (encoded_stream, width, height, num_components, pdf_filter)
    pages: list[tuple[bytes, int, int, int, str]] = []
    for p in image_paths:
        if not p.is_file():
            continue
        raw = p.read_bytes()
        jinfo = _parse_jpeg_info(raw)
        if jinfo:
            w, h, comps = jinfo
            pages.append((raw, w, h, comps, "/DCTDecode"))
            continue
        pinfo = _parse_png_to_rgb_flate(raw)
        if pinfo:
            zbytes, w, h, comps = pinfo
            pages.append((zbytes, w, h, comps, "/FlateDecode"))

    if not pages:
        return None

    objects: list[bytes] = []
    page_ids: list[int] = [5 + i * 3 for i in range(len(pages))]

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode("ascii")
    objects.append(b"<< /Type /Pages /Kids [ " + kids + b" ] /Count " + str(len(pages)).encode("ascii") + b" >>")

    for idx, (stream_bytes, w, h, comps, pdf_filter) in enumerate(pages):
        img_id = 3 + idx * 3
        content_id = 4 + idx * 3
        cs = "/DeviceGray" if comps == 1 else ("/DeviceCMYK" if comps == 4 else "/DeviceRGB")

        img_dict = (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace {cs} /BitsPerComponent 8 "
            f"/Filter {pdf_filter} /Length {len(stream_bytes)} >>\nstream\n"
        ).encode("ascii")
        objects.append(img_dict + stream_bytes + b"\nendstream")

        pt_w = 720.0
        pt_h = round(pt_w * h / w, 2)
        cmd = f"q\n{pt_w:.2f} 0 0 {pt_h:.2f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
        objects.append(f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"endstream")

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
    tmp = output_pdf.with_name(f".{output_pdf.name}.part")
    tmp.write_bytes(bytes(out))
    tmp.replace(output_pdf)
    return output_pdf


# Backward-compatible alias
jpegs_to_pdf = images_to_pdf
