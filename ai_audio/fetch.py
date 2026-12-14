# -*- coding: utf-8 -*-
"""HTTP 客户端：统一 UA / Cookie / 重试 / 断点续传。"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any, Iterable

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


class HttpClient:
    """带重试和登录态的会话封装。

    cookies_file 支持两种格式：
      * Netscape 格式（浏览器插件导出的 cookies.txt）
      * JSON：{"name": "value"} 或 [{"name": ..., "value": ..., "domain": ...}, ...]
    """

    def __init__(
        self,
        cookies_file: str | Path | None = None,
        headers: dict[str, str] | None = None,
        retries: int = 4,
        timeout: float = 30.0,
        proxy: str | None = None,
        delay: float = 0.3,
    ) -> None:
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        if headers:
            self.session.headers.update(headers)
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
        self.retries = retries
        self.timeout = timeout
        self.delay = delay
        if cookies_file:
            self.load_cookies(cookies_file)

    # ---------- Cookie ----------
    def load_cookies(self, path: str | Path) -> None:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Cookie 文件不存在: {p}")
        if p.suffix.lower() == ".json":
            data = json.loads(p.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else [
                {"name": k, "value": v} for k, v in data.items()
            ]
            for it in items:
                self.session.cookies.set(
                    it["name"], it["value"], domain=it.get("domain"), path=it.get("path", "/")
                )
            return

        # Netscape cookies.txt
        count = 0
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, cpath, _secure, _exp, name, value = parts[:7]
            self.session.cookies.set(name, value, domain=domain, path=cpath or "/")
            count += 1
        if count == 0:
            raise ValueError(f"未能从 {p} 解析出任何 Cookie，请检查是否 Netscape 格式")

    # ---------- 请求 ----------
    def _sleep(self) -> None:
        if self.delay:
            time.sleep(self.delay + random.random() * 0.2)

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                self._sleep()
                resp = self.session.request(method, url, **kwargs)
                if resp.status_code in RETRY_STATUS:
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                return resp
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt >= self.retries:
                    break
                wait = min(2 ** attempt, 12) + random.random()
                print(f"  ! {method} {url[:90]} 失败({exc})，{wait:.1f}s 后重试 {attempt + 1}/{self.retries}")
                time.sleep(wait)
        assert last_exc is not None
        raise last_exc

    def get_text(self, url: str, encoding: str | None = None) -> str:
        resp = self.get(url)
        if encoding:
            resp.encoding = encoding
        elif resp.encoding in (None, "ISO-8859-1"):
            resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text

    def stream(self, url: str, headers: dict[str, str] | None = None):
        """流式下载用的响应对象（调用方负责 close）。"""
        merged = {"Accept-Encoding": "identity"}
        if headers:
            merged.update(headers)
        return self.get(url, headers=merged, stream=True)
