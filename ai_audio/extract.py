# -*- coding: utf-8 -*-
"""从课程页面里抽取音频地址。

通用策略（不依赖具体站点）：
  1. <audio src> / <audio><source src>
  2. <a href> 指向音频文件（终结点式下载）
  3. 页面内 JSON / JS 里出现的音频直链（含 m3u8）
  4. data-src / data-url 等懒加载属性

站点有专门接口（XHR 返回 JSON、需要签名）时，在 adapters/ 下补一个适配器，
不要往这里堆 if 分支。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac", ".opus", ".webm", ".m3u8"}

# 页面内直链：放在引号里的 xxx.mp3 / xxx.m3u8（允许查询串）
_URL_IN_TEXT = re.compile(
    r"""["'(\s=]((?:https?:)?//[^"'()\s\\]+?|/[^"'()\s\\]+?|[\w./-]+?)"""
    r"""\.(mp3|m4a|aac|wav|ogg|flac|opus|webm|m3u8)(\?[^"'()\s\\]*)?""",
    re.IGNORECASE,
)


@dataclass
class AudioCandidate:
    url: str
    title: str = ""
    kind: str = "file"  # file | hls
    extra: dict = field(default_factory=dict)

    def dedupe_key(self) -> str:
        return self.url.split("#")[0]


def _clean_title(text: str) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    text = re.sub(r"^[\d.、,，\-_\s]+", "", text)
    return text[:120]


def _title_from_url(url: str) -> str:
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    return re.sub(r"\.(mp3|m4a|aac|wav|ogg|flac|opus|webm|m3u8)$", "", name, flags=re.I) or name


def _guess_kind(url: str) -> str:
    path = urlparse(url).path.lower()
    return "hls" if path.endswith(".m3u8") else "file"


def extract_from_html(html: str, base_url: str) -> list[AudioCandidate]:
    """返回页面上所有可下载音频候选，按出现顺序去重。"""
    soup = BeautifulSoup(html, "lxml")
    found: list[AudioCandidate] = []
    seen: set[str] = set()

    def push(url: str, title: str = "") -> None:
        if not url:
            return
        abs_url = urljoin(base_url, url.strip())
        if not abs_url.startswith(("http://", "https://")):
            return
        key = abs_url.split("#")[0]
        if key in seen:
            return
        seen.add(key)
        found.append(
            AudioCandidate(url=abs_url, title=_clean_title(title) or _title_from_url(abs_url), kind=_guess_kind(abs_url))
        )

    # 1) <audio> / <source>
    for tag in soup.find_all(["audio", "source"]):
        for attr in ("src", "data-src", "data-url"):
            if tag.get(attr):
                parent_text = tag.find_parent(["li", "div", "a"]) 
                title = tag.get("title") or tag.get("aria-label") or (
                    parent_text.get_text(" ", strip=True) if parent_text else ""
                )
                push(tag[attr], title)

    # 2) <a href> 指向音频
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if any(urlparse(urljoin(base_url, href)).path.lower().endswith(ext) for ext in AUDIO_EXTS):
            push(href, a.get_text(" ", strip=True) or a.get("title", ""))

    # 3) 懒加载属性
    lazy_tags = soup.select("[data-audio], [data-audio-url], [data-src], [data-file], [data-media]")
    for tag in lazy_tags:
        for attr in ("data-audio", "data-audio-url", "data-src", "data-file", "data-media"):
            val = tag.get(attr)
            if isinstance(val, str) and any(
                urlparse(urljoin(base_url, val)).path.lower().endswith(ext) for ext in AUDIO_EXTS
            ):
                push(val, tag.get("title", ""))

    # 4) 内联 JSON / JS 里的直链（先把 JS 字符串里的 \/ 还原成 /）
    flat = html.replace("\\/", "/")
    for m in _URL_IN_TEXT.finditer(flat):
        push(m.group(1) + "." + m.group(2) + (m.group(3) or ""))

    return found


def list_page_links(html: str, base_url: str, keyword: str = "") -> list[tuple[str, str]]:
    """列出页面上的子页面链接（用于「课程目录 → 每节课页面」两层结构）。"""
    soup = BeautifulSoup(html, "lxml")
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"])
        if not url.startswith(("http://", "https://")):
            continue
        text = _clean_title(a.get_text(" ", strip=True) or a.get("title", ""))
        if keyword and keyword not in text and keyword not in url:
            continue
        key = url.split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        links.append((url, text or _title_from_url(url)))
    return links


# ---------- HLS ----------
def parse_m3u8(text: str, base_url: str) -> tuple[str, list[str]]:
    """解析 m3u8。

    返回 ("master", [各清晰度播放列表]) 或 ("media", [各分片地址])。
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(ln.startswith("#EXT-X-STREAM-INF") for ln in lines):
        variants = [urljoin(base_url, ln) for ln in lines if not ln.startswith("#")]
        return "master", variants
    segments = [
        urljoin(base_url, ln)
        for ln in lines
        if not ln.startswith("#") and ln.lower().split("?")[0].endswith((".ts", ".m4s", ".aac", ".mp3", ".mp4", ""))
    ]
    return "media", segments


def pick_best_variant(variants: list[str]) -> str:
    """master 列表按 BANDWIDTH 顺序排列，取最后一档（通常最高码率）。"""
    return variants[-1] if variants else ""
