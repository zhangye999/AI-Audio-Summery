# -*- coding: utf-8 -*-
"""探测：找到用户课程列表里的「数学」课程，拿到它的 courseCatalog id。临时用。"""

from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
BASE = "https://vip.minshiedu.com"


def main() -> None:
    out: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        ctx = browser.contexts[0]
        page = ctx.pages[0]
        reqs: list[str] = []
        page.on("request", lambda r: reqs.append(r.url))

        page.goto(f"{BASE}/#/", wait_until="domcontentloaded")
        page.wait_for_timeout(5000)

        out["url"] = page.url
        out["card_titles"] = page.evaluate(
            """() => Array.from(document.querySelectorAll('.learningInfo-list-item-l-info-title')).map(e => e.innerText.trim())"""
        )
        out["cards_html"] = page.evaluate(
            """() => Array.from(document.querySelectorAll('.learningInfo-list-item')).slice(0,3).map(e => e.outerHTML.slice(0, 400))"""
        )
        out["api"] = [u for u in reqs if "/api/" in u][:20]
        print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])


if __name__ == "__main__":
    main()
