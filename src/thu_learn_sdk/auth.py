"""Authentication & session persistence for Tsinghua Web Learning."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_SESSION_PATH = Path.home() / ".thu-learn-sdk" / "session.json"
DEFAULT_YKT_SESSION_PATH = Path.home() / ".thu-learn-sdk" / "yuketang_session.json"


@dataclass(slots=True)
class StoredCookie:
    name: str
    value: str
    domain: str = "learn.tsinghua.edu.cn"
    path: str = "/"

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "value": self.value,
            "domain": self.domain,
            "path": self.path,
        }


def extract_cookies_from_text(raw: str) -> list[StoredCookie]:
    """Parse cookies from a Cookie header, Copy-as-cURL snippet, or JSON array/object."""
    text = (raw or "").strip()
    if not text:
        return []

    # 1. JSON array/dict (e.g., browser cookie export or session.json)
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, dict) and "cookies" in data:
                data = data["cookies"]
            if isinstance(data, list):
                out: list[StoredCookie] = []
                for item in data:
                    if isinstance(item, dict) and item.get("name") is not None:
                        out.append(
                            StoredCookie(
                                name=str(item["name"]),
                                value=str(item.get("value", "")),
                                domain=str(item.get("domain") or "learn.tsinghua.edu.cn"),
                                path=str(item.get("path") or "/"),
                            )
                        )
                if out:
                    return out
            elif isinstance(data, dict):
                return [
                    StoredCookie(name=str(k), value=str(v))
                    for k, v in data.items()
                    if isinstance(v, (str, int, float))
                ]
        except json.JSONDecodeError:
            pass

    # 2. Copy-as-cURL snippet (-H 'cookie: ...' or -b '...')
    m_curl = re.search(
        r"(?:-H|--header)\s+['\"]cookie\s*:\s*([^'\"]+)['\"]",
        text,
        flags=re.IGNORECASE,
    )
    if not m_curl:
        m_curl = re.search(r"(?:-b|--cookie)\s+['\"]([^'\"]+)['\"]", text)
    if m_curl:
        cookie_str = m_curl.group(1)
    else:
        # 3. Raw Cookie header or bare "k1=v1; k2=v2"
        cookie_str = re.sub(r"^\s*cookie\s*:\s*", "", text, flags=re.IGNORECASE)

    cookies: list[StoredCookie] = []
    for part in cookie_str.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k:
            cookies.append(StoredCookie(name=k, value=v))
    return cookies


def load_cookies_from_orca_browser(
    orca_bin: str | None = None,
    url_substring: str = "learn.tsinghua.edu.cn",
    domain_filter: str = "tsinghua.edu.cn",
) -> list[StoredCookie]:
    """Read site cookies from an already logged-in Orca browser tab."""
    exe = (
        orca_bin
        or os.environ.get("ORCA_CLI_COMMAND")
        or ("/Applications/Orca.app/Contents/Resources/bin/orca"
            if Path("/Applications/Orca.app/Contents/Resources/bin/orca").exists()
            else shutil.which("orca"))
    )
    if not exe:
        raise RuntimeError("未找到 Orca CLI，请使用 Cookie/cURL 导入或账号密码登录。")

    tab_proc = subprocess.run(
        [exe, "browser", "tab", "list", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if tab_proc.returncode != 0:
        raise RuntimeError(f"无法读取 Orca 浏览器标签页：{tab_proc.stderr.strip() or tab_proc.stdout.strip()}")

    tabs_data = json.loads(tab_proc.stdout)
    tabs = tabs_data.get("result", {}).get("tabs", [])
    target_page = None
    for tab in tabs:
        if url_substring in (tab.get("url") or ""):
            target_page = tab.get("browserPageId")
            break
    if not target_page:
        raise RuntimeError(f"未在 Orca 浏览器中找到已打开的 {url_substring} 标签页。")

    ck_proc = subprocess.run(
        [exe, "browser", "cookie", "get", "--page", target_page, "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if ck_proc.returncode != 0:
        raise RuntimeError(f"无法从 Orca 浏览器获取 Cookie：{ck_proc.stderr.strip() or ck_proc.stdout.strip()}")

    ck_data = json.loads(ck_proc.stdout)
    raw_cookies = (
        ck_data.get("result", {}).get("cookies")
        or ck_data.get("result", {}).get("result")
        or ck_data.get("result")
        or []
    )
    out: list[StoredCookie] = []
    if isinstance(raw_cookies, list):
        for c in raw_cookies:
            if not isinstance(c, dict):
                continue
            domain = str(c.get("domain") or url_substring)
            if domain_filter and domain_filter not in domain:
                continue
            name = str(c.get("name") or "")
            value = str(c.get("value") or "")
            if name:
                out.append(StoredCookie(name=name, value=value, domain=domain, path=str(c.get("path") or "/")))
    if not out:
        raise RuntimeError(f"Orca 浏览器标签页中未读取到有效的 {url_substring} Cookie。")
    return out


class SessionStore:
    """Persist Web Learning cookies securely (0600) without storing user passwords."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_SESSION_PATH

    def save(self, cookies: list[StoredCookie], meta: dict[str, Any] | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "cookies": [c.to_dict() for c in cookies],
            "meta": meta or {},
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def load(self) -> tuple[list[StoredCookie], dict[str, Any]]:
        if not self.path.exists():
            return [], {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return [], {}
        cookies = [
            StoredCookie(
                name=str(c["name"]),
                value=str(c.get("value", "")),
                domain=str(c.get("domain") or "learn.tsinghua.edu.cn"),
                path=str(c.get("path") or "/"),
            )
            for c in data.get("cookies", [])
            if isinstance(c, dict) and c.get("name")
        ]
        return cookies, data.get("meta") if isinstance(data.get("meta"), dict) else {}

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()
