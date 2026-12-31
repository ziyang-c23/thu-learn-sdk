"""HTML parsing, filename sanitization, and Markdown conversion helpers (stdlib only)."""

from __future__ import annotations

import base64
import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin

LEARN_ORIGIN = "https://learn.tsinghua.edu.cn"

_INVALID_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MULTISPACE_RE = re.compile(r"[ \t]+")
_MULTIBLANK_RE = re.compile(r"\n{3,}")


def sanitize_filename(name: str, fallback: str = "unnamed", max_len: int = 120) -> str:
    """Turn an arbitrary title or filename into a safe, cross-platform filename."""
    cleaned = html.unescape(name or "").strip()
    cleaned = _INVALID_FILENAME_RE.sub("_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        return fallback
    if len(cleaned) > max_len:
        if "." in cleaned and not cleaned.startswith("."):
            stem, ext = cleaned.rsplit(".", 1)
            if len(ext) <= 10:
                cleaned = stem[: max_len - len(ext) - 1].rstrip(" .") + "." + ext
            else:
                cleaned = cleaned[:max_len].rstrip(" .")
        else:
            cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or fallback


def decode_content_disposition_filename(header_value: str | None) -> str | None:
    """Decode Content-Disposition filename, handling RFC 5987 and Tomcat Latin-1 UTF-8."""
    if not header_value:
        return None
    # RFC 5987: filename*=UTF-8''...
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)?''([^;\r\n]+)", header_value)
    if m_star:
        return unquote(m_star.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]+)"', header_value)
    if not m:
        m = re.search(r"filename\s*=\s*([^;\r\n]+)", header_value)
    if not m:
        return None
    raw = m.group(1).strip().strip('"')
    if "%" in raw:
        try:
            decoded = unquote(raw)
            if decoded != raw:
                return decoded
        except Exception:
            pass
    # Tomcat commonly emits UTF-8 bytes interpreted as ISO-8859-1.
    try:
        re_decoded = raw.encode("latin-1").decode("utf-8")
        return re_decoded
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw


def decode_notice_content_html(ggnr_b64: str | None, ggnr_str: str | None) -> str:
    """Decode notice HTML from Base64 ggnr (preferred) or entity-escaped ggnrStr."""
    if ggnr_b64:
        try:
            raw = base64.b64decode(ggnr_b64).decode("utf-8")
            if raw.strip():
                return raw
        except Exception:
            pass
    if ggnr_str:
        return html.unescape(ggnr_str)
    return ""


class _SimpleMarkdownParser(HTMLParser):
    """Lightweight HTML -> Markdown converter preserving links, paragraphs, lists, and images."""

    def __init__(self, base_url: str = LEARN_ORIGIN) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.link_stack: list[str] = []
        self.in_script_or_style = False
        self.images: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag in ("script", "style"):
            self.in_script_or_style = True
            return
        if self.in_script_or_style:
            return
        if tag in ("p", "div", "section", "tr", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n")
            if tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
                self.parts.append("#" * int(tag[1]) + " ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith("javascript:"):
                resolved = href if href.startswith(("http://", "https://", "mailto:")) else urljoin(self.base_url, href)
                self.link_stack.append(resolved)
                self.parts.append("[")
            else:
                self.link_stack.append("")
        elif tag == "img":
            src = attr_map.get("src", "").strip()
            if src:
                full = src if src.startswith("data:") else urljoin(self.base_url, src)
                if full not in self.images:
                    self.images.append(full)
                alt = attr_map.get("alt", "").strip() or "image"
                self.parts.append(f"\n![{alt}]({full})\n")
        elif tag in ("strong", "b"):
            self.parts.append("**")
        elif tag in ("em", "i"):
            self.parts.append("*")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self.in_script_or_style = False
            return
        if self.in_script_or_style:
            return
        if tag in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n")
        elif tag == "a" and self.link_stack:
            href = self.link_stack.pop()
            if href:
                self.parts.append(f"]({href})")
        elif tag in ("strong", "b"):
            self.parts.append("**")
        elif tag in ("em", "i"):
            self.parts.append("*")
        elif tag == "td":
            self.parts.append(" | ")

    def handle_data(self, data: str) -> None:
        if self.in_script_or_style:
            return
        text = data.replace("\xa0", " ")
        self.parts.append(text)


def html_to_markdown(raw_html: str, base_url: str = LEARN_ORIGIN) -> tuple[str, list[str]]:
    """Convert an HTML fragment into clean Markdown and return (markdown, image_urls)."""
    if not raw_html or not raw_html.strip():
        return "", []
    parser = _SimpleMarkdownParser(base_url=base_url)
    parser.feed(raw_html)
    parser.close()
    text = "".join(parser.parts)
    lines = [_MULTISPACE_RE.sub(" ", line).strip() for line in text.splitlines()]
    md = "\n".join(lines).strip()
    md = _MULTIBLANK_RE.sub("\n\n", md)
    # Clean degenerate markdown links like [url](url)
    md = re.sub(r"\[(https?://[^\]\s]+)\]\(\1\)", r"\1", md)
    return md, parser.images


def extract_csrf_token(page_html: str) -> str:
    """Extract the learn2018 _csrf token from page HTML."""
    patterns = (
        r'name=["\']_csrf["\']\s+content=["\']([a-fA-F0-9-]+)["\']',
        r'content=["\']([a-fA-F0-9-]+)["\']\s+name=["\']_csrf["\']',
        r"[?&]_csrf=([a-fA-F0-9-]+)",
        r'["\']_csrf["\']\s*[:=]\s*["\']([a-fA-F0-9-]+)["\']',
    )
    for pat in patterns:
        m = re.search(pat, page_html)
        if m:
            return m.group(1)
    return ""


def parse_course_info_html(course_id: str, page_html: str) -> dict[str, str]:
    """Parse key-value fields and section blocks from the student course info page."""
    # Extract <th>/<td> and <h4>/<div> sections cleanly
    text, _ = html_to_markdown(page_html)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sections: dict[str, str] = {}

    known_headers = [
        "课程简介",
        "英文课程简介",
        "进度安排",
        "考核方式",
        "教材及参考书",
        "主教材",
        "参考书",
        "授课教师",
        "选课指导",
        "先修要求",
        "Open Office Hour",
        "成绩评定标准",
        "教师教学特色",
        # English learn2018 headings
        "Description in Chinese",
        "Description in English",
        "Course Schedule",
        "Assessment Methods",
        "Assessment Methods*",
        "Textbook and Reference Book",
        "Textbook",
        "Reference Book",
        "Course Work Evaluation Standards",
        "Teaching Features",
        "Course key information",
    ]
    stop_markers = {
        "问题反馈邮箱",
        "版权所有 © 清华大学",
        "服务热线",
        "Official WeChat",
        "Copyright © Tsinghua",
        "Service Hotline",
    }

        # Capture compact metadata table rows via regex on raw HTML
    for m in re.finditer(
        r"<t[hd][^>]*>(.*?)</t[hd]>\s*<td[^>]*>(.*?)</td>",
        page_html,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        k, _ = html_to_markdown(m.group(1))
        v, _ = html_to_markdown(m.group(2))
        k = k.strip(" ：:|*")
        v = v.strip(" |")
        if k and len(k) <= 40 and v:
            sections[k] = v

    # Capture long narrative sections by heading positions
    current_key: str | None = None
    buf: list[str] = []
    for line in lines:
        clean_line = line.lstrip("# ").strip()
        if any(stop in clean_line for stop in stop_markers):
            break
        if clean_line in known_headers:
            if current_key and buf:
                sections[current_key] = "\n\n".join(buf).strip()
            current_key = clean_line.rstrip("*")
            buf = []
        elif current_key:
            buf.append(line)
    if current_key and buf:
        sections[current_key] = "\n\n".join(buf).strip()

    sections.setdefault("course_id", course_id)
    return sections


def parse_homework_detail_html(page_html: str) -> dict[str, object]:
    """Extract description, answer notes, attachments, and embedded images from viewZy/viewTj/viewCj."""
    # Strip HTML comments first so developer comments like <!--作业附件--> never confuse section detection.
    clean_html = re.sub(r"<!--.*?-->", "", page_html, flags=re.DOTALL)

    attachments: list[dict[str, str]] = []
    submitted_attachments: list[dict[str, str]] = []
    answer_attachments: list[dict[str, str]] = []
    grade_attachments: list[dict[str, str]] = []

    # Locate all direct downloadFile links with surrounding context
    for m in re.finditer(
        r'<a[^>]+href=["\']([^"\']*?/b/wlxt/kczy/zy/student/downloadFile/[^"\']+)["\'][^>]*>(.*?)</a>',
        clean_html,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        href = urljoin(LEARN_ORIGIN, html.unescape(m.group(1)))
        if "openNewWindow" in href:
            continue
        link_text, _ = html_to_markdown(m.group(2))
        # Inspect preceding 800 chars for the nearby filename anchor,
        # and full preceding HTML for the nearest enclosing section heading.
        prefix = clean_html[max(0, m.start() - 800) : m.start()]
        before = clean_html[: m.start()]
        # Try finding filename in preceding anchor or text
        name_match = re.findall(
            r'openNewWindow[^>]*>(.*?)</a>',
            prefix,
            flags=re.IGNORECASE | re.DOTALL,
        )
        fname = ""
        if name_match:
            fname, _ = html_to_markdown(name_match[-1])
        if not fname or fname in ("下载", "预览", "Download", "Preview"):
            fname = link_text if link_text and link_text not in ("下载", "预览", "Download", "Preview") else "attachment"
        fname = fname.strip()

        item = {"name": fname, "url": href}
        # Classify by nearest preceding heading marker (supports both zh_CN & en_US pages)
        hw_matches = [
            hm.start()
            for hm in re.finditer(r"(?<!上交)作业附件|Contents and Requirements|>\s*Description\s*<", before, re.IGNORECASE)
        ]
        sub_matches = [
            sm.start()
            for sm in re.finditer(r"上交作业附件|本人提交|My coursework submitted", before, re.IGNORECASE)
        ]
        ans_matches = [
            am.start()
            for am in re.finditer(r"答案附件|>\s*ANS\s*<", before, re.IGNORECASE)
        ]
        grade_matches = [
            gm.start()
            for gm in re.finditer(r"批阅附件|评语附件|Grading|Evaluation", before, re.IGNORECASE)
        ]
        markers = [
            ("grade", grade_matches[-1] if grade_matches else -1),
            ("answer", ans_matches[-1] if ans_matches else -1),
            ("submitted", sub_matches[-1] if sub_matches else -1),
            ("homework", hw_matches[-1] if hw_matches else -1),
        ]
        bucket, pos = max(markers, key=lambda x: x[1])
        if pos < 0:
            bucket = "homework"
        if bucket == "submitted":
            submitted_attachments.append(item)
        elif bucket == "answer":
            answer_attachments.append(item)
        elif bucket == "grade":
            grade_attachments.append(item)
        else:
            attachments.append(item)

    # Extract description text between 作业说明/Description and 作业附件/Attach./答案说明/ANS/发布对象/Assign to
    desc_html = ""
    m_desc = re.search(
        r">\s*(?:作业说明|Description)\s*</[^>]+>(.*?)(?:>\s*(?:作业附件|Attach\.?|答案说明|ANS|发布对象|Assign to)\s*<)",
        clean_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_desc:
        desc_html = m_desc.group(1)

    ans_html = ""
    m_ans = re.search(
        r">\s*(?:答案说明|ANS)\s*</[^>]+>(.*?)(?:>\s*(?:答案附件|Attach\.?|发布对象|Assign to)\s*<|本人提交|My coursework submitted)",
        clean_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_ans:
        ans_html = m_ans.group(1)

    desc_md, imgs = html_to_markdown(desc_html)
    ans_md, ans_imgs = html_to_markdown(ans_html)
    all_imgs = [
        u
        for u in imgs + ans_imgs
        if "common/downloadFiles" in u or u.startswith("data:")
    ]

    return {
        "description_html": desc_html.strip(),
        "description_markdown": desc_md,
        "answer_description": ans_md,
        "attachments": attachments,
        "submitted_attachments": submitted_attachments,
        "answer_attachments": answer_attachments,
        "grade_attachments": grade_attachments,
        "embedded_image_urls": all_imgs,
    }
