"""Zero-dependency Tsinghua Cloud (cloud.tsinghua.edu.cn / Seafile) & course link archiver."""

from __future__ import annotations

import http.cookiejar
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .client import USER_AGENT
from .html_utils import sanitize_filename

CLOUD_ORIGIN = "https://cloud.tsinghua.edu.cn"

_CLOUD_URL_RE = re.compile(
    r"https?://cloud\.tsinghua\.edu\.cn/(?P<kind>d|f)/(?P<token>[A-Za-z0-9_-]+)/?",
    re.IGNORECASE,
)
_PWD_NEARBY_RE = re.compile(
    r"(?:密码|提取码|口令|password|pwd|pass)\s*[:：=]?\s*([A-Za-z0-9!@#$%^&*_-]{3,20})",
    re.IGNORECASE,
)
_GIT_URL_RE = re.compile(
    r"https?://(?:git\.tsinghua\.edu\.cn|github\.com)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
    re.IGNORECASE,
)


@dataclass(slots=True)
class CloudShareLink:
    url: str
    kind: str  # "d" (directory) or "f" (single file)
    token: str
    password: str = ""
    source_file: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CloudDownloadResult:
    token: str
    files_downloaded: int = 0
    files_skipped: int = 0
    bytes_downloaded: int = 0
    saved_paths: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_cloud_links(text: str, source_file: str = "") -> list[CloudShareLink]:
    """Extract cloud.tsinghua.edu.cn share links and nearby extraction passwords from text."""
    seen: set[str] = set()
    found: list[CloudShareLink] = []
    for m in _CLOUD_URL_RE.finditer(text or ""):
        token = m.group("token")
        kind = m.group("kind").lower()
        if token in seen:
            continue
        seen.add(token)
        nearby = (text or "")[max(0, m.start() - 30) : min(len(text or ""), m.end() + 80)]
        pm = _PWD_NEARBY_RE.search(nearby)
        pwd = pm.group(1) if pm else ""
        found.append(
            CloudShareLink(
                url=f"{CLOUD_ORIGIN}/{kind}/{token}/",
                kind=kind,
                token=token,
                password=pwd,
                source_file=source_file,
            )
        )
    return found


def extract_git_links(text: str) -> list[str]:
    """Extract unique git.tsinghua.edu.cn and github.com repository URLs from text."""
    seen: set[str] = set()
    out: list[str] = []
    for m in _GIT_URL_RE.finditer(text or ""):
        u = m.group(0).rstrip(".,;:)")
        if u.endswith(".git"):
            u = u[:-4]
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


class TsinghuaCloudClient:
    """Zero-dependency Seafile public share downloader for cloud.tsinghua.edu.cn."""

    def __init__(self, origin: str = CLOUD_ORIGIN, timeout: float = 60.0) -> None:
        self.origin = origin.rstrip("/")
        self.timeout = timeout
        self.cookie_jar = http.cookiejar.CookieJar()
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
        )

    def _unlock_if_needed(self, link: CloudShareLink) -> None:
        page_url = f"{self.origin}/{link.kind}/{link.token}/"
        req = urllib.request.Request(page_url, headers={"User-Agent": USER_AGENT})
        with self._opener.open(req, timeout=self.timeout) as resp:
            page_html = resp.read().decode("utf-8", errors="replace")
        if link.password and ("csrfmiddlewaretoken" in page_html or "password" in page_html.lower()):
            m = re.search(r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([^"\']+)["\']', page_html)
            csrf = m.group(1) if m else ""
            body = urllib.parse.urlencode(
                {"csrfmiddlewaretoken": csrf, "token": link.token, "password": link.password}
            ).encode("utf-8")
            post = urllib.request.Request(
                page_url,
                data=body,
                headers={
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": page_url,
                },
                method="POST",
            )
            with self._opener.open(post, timeout=self.timeout):
                pass

    def _list_dirents(self, token: str, sub_path: str = "/") -> list[dict[str, Any]]:
        api = f"{self.origin}/api/v2.1/share-links/{urllib.parse.quote(token)}/dirents/"
        qs = urllib.parse.urlencode({"path": sub_path})
        req = urllib.request.Request(f"{api}?{qs}", headers={"User-Agent": USER_AGENT})
        with self._opener.open(req, timeout=self.timeout) as resp:
            parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
        return list(parsed.get("dirent_list") or [])

    def _download_stream(self, url: str, target: Path, skip_existing: bool = True) -> tuple[bool, int]:
        if skip_existing and target.exists() and target.stat().st_size > 0:
            return False, target.stat().st_size
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.part")
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with self._opener.open(req, timeout=max(self.timeout, 120.0)) as resp:
            cl = int(resp.headers.get("Content-Length") or 0)
            written = 0
            with tmp.open("wb") as fh:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    fh.write(chunk)
                    written += len(chunk)
            if cl > 0 and written != cl:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"Incomplete download ({written}/{cl} bytes): {target.name}")
            tmp.replace(target)
            return True, written

    def download_share(
        self,
        url_or_link: str | CloudShareLink,
        dest_dir: str | Path,
        password: str = "",
        skip_existing: bool = True,
        max_file_size_mb: int = 0,
    ) -> CloudDownloadResult:
        """Download a cloud.tsinghua.edu.cn file or directory share recursively."""
        if isinstance(url_or_link, CloudShareLink):
            link = url_or_link
        else:
            links = extract_cloud_links(url_or_link)
            if not links:
                raise ValueError(f"Invalid Tsinghua Cloud share URL: {url_or_link}")
            link = links[0]
            if password:
                link.password = password

        dest = Path(dest_dir).expanduser().resolve()
        dest.mkdir(parents=True, exist_ok=True)
        res = CloudDownloadResult(token=link.token)
        max_bytes = max_file_size_mb * 1024 * 1024 if max_file_size_mb > 0 else 0

        try:
            self._unlock_if_needed(link)
        except Exception as exc:
            res.errors.append(f"Share unlock/access failed ({link.url}): {exc}")
            return res

        if link.kind == "f":
            dl_url = f"{self.origin}/f/{link.token}/?dl=1"
            try:
                req = urllib.request.Request(dl_url, headers={"User-Agent": USER_AGENT})
                with self._opener.open(req, timeout=max(self.timeout, 120.0)) as resp:
                    cd = resp.headers.get("Content-Disposition") or ""
                    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd, re.I)
                    fname = urllib.parse.unquote(m.group(1)) if m else f"cloud_{link.token}"
                    target = dest / sanitize_filename(fname)
                    if skip_existing and target.exists() and target.stat().st_size > 0:
                        res.files_skipped += 1
                        res.saved_paths.append(str(target))
                        return res
                    tmp = target.with_name(f".{target.name}.part")
                    written = 0
                    with tmp.open("wb") as fh:
                        while chunk := resp.read(262144):
                            fh.write(chunk)
                            written += len(chunk)
                    tmp.replace(target)
                    res.files_downloaded += 1
                    res.bytes_downloaded += written
                    res.saved_paths.append(str(target))
            except Exception as exc:
                res.errors.append(f"File download failed ({link.url}): {exc}")
            return res

        # Directory share: recursive traversal
        stack = ["/"]
        while stack:
            cur = stack.pop()
            try:
                entries = self._list_dirents(link.token, cur)
            except Exception as exc:
                res.errors.append(f"List dir failed ({cur}): {exc}")
                continue
            for item in entries:
                if item.get("is_dir"):
                    fpath = str(item.get("folder_path") or "")
                    if fpath:
                        stack.append(fpath)
                else:
                    fpath = str(item.get("file_path") or "")
                    fname = str(item.get("file_name") or Path(fpath).name)
                    fsize = int(item.get("size") or 0)
                    if max_bytes and fsize > max_bytes:
                        res.files_skipped += 1
                        continue
                    rel_parts = [sanitize_filename(p) for p in fpath.strip("/").split("/") if p]
                    target = dest.joinpath(*rel_parts) if rel_parts else (dest / sanitize_filename(fname))
                    dl_url = f"{self.origin}/d/{link.token}/files/?p={urllib.parse.quote(fpath)}&dl=1"
                    try:
                        downloaded, sz = self._download_stream(dl_url, target, skip_existing=skip_existing)
                        if downloaded:
                            res.files_downloaded += 1
                            res.bytes_downloaded += sz
                        else:
                            res.files_skipped += 1
                        res.saved_paths.append(str(target))
                    except Exception as exc:
                        res.errors.append(f"Download failed ({fpath}): {exc}")

        return res
