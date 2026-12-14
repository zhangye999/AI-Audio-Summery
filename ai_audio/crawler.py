# -*- coding: utf-8 -*-
"""抓取流程编排：单页解析 or 目录页 → 逐个课时页解析。"""

from __future__ import annotations

from .extract import AudioCandidate, extract_from_html, list_page_links
from .fetch import HttpClient


def crawl(
    url: str,
    client: HttpClient,
    follow: str = "",
    max_pages: int = 50,
    verbose: bool = True,
) -> list[AudioCandidate]:
    """抓取入口。

    follow 为空：只解析当前页（适合单节课页面 / 已渲染好的目录页）。
    follow 非空：把当前页当目录，抓取链接文本或地址包含该关键字的子页面。
    """
    if verbose:
        print(f"→ 抓取页面：{url}")
    html = client.get_text(url)
    candidates = extract_from_html(html, url)
    if verbose:
        print(f"  当前页解析到 {len(candidates)} 个音频")

    if not follow:
        if not candidates and verbose:
            _diagnose(html, url)
        return candidates

    links = list_page_links(html, url, keyword=follow)
    if verbose:
        print(f"  目录页匹配「{follow}」的链接 {len(links)} 个")
    if not links:
        _diagnose(html, url)
        return candidates

    seen = {c.dedupe_key() for c in candidates}
    for i, (page_url, title) in enumerate(links[:max_pages], 1):
        try:
            sub_html = client.get_text(page_url)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! 第 {i} 页失败 {page_url}：{exc}")
            continue
        subs = extract_from_html(sub_html, page_url)
        if verbose:
            print(f"  [{i}/{min(len(links), max_pages)}] {title[:40]} → {len(subs)} 个音频")
        for sub in subs:
            if sub.dedupe_key() in seen:
                continue
            seen.add(sub.dedupe_key())
            sub.title = title if len(subs) == 1 else f"{title}_{sub.title}"
            candidates.append(sub)
    return candidates


def _diagnose(html: str, url: str) -> None:
    """抓不到音频时给排查线索，而不是静默返回空列表。"""
    lower = html.lower()
    hints = []
    if "<audio" not in lower and ".mp3" not in lower and ".m3u8" not in lower:
        hints.append("页面源码里没有 audio/mp3/m3u8 字样，音频很可能是 JS 动态加载或走 XHR 接口")
    if any(k in lower for k in ("vconsole", "spa", "__nuxt__", "window.__init", "react")):
        hints.append("疑似前端框架渲染（SPA/Nuxt/React），需改用接口抓包或浏览器渲染")
    if "login" in lower or "登录" in html:
        hints.append("页面可能要求登录，试试导出 cookies.txt 并用 --cookies 传入")
    print("\n⚠ 未解析到音频：" + url)
    for h in hints or ["请把该页 URL 发我，我按实际结构写专用适配器"]:
        print(f"  · {h}")
