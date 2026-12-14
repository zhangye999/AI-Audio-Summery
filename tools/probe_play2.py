# -*- coding: utf-8 -*-
"""探测 2：抓听课弹窗的网络请求，找 Polyv 的 vid / mp3 直链。临时用。"""

from __future__ import annotations

import json
import re

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
CARD_ID = "284140"


def main() -> None:
    out: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        ctx = browser.contexts[0]
        page = [pg for pg in ctx.pages if "courseCatalog" in pg.url][0]

        with ctx.expect_page(timeout=30000) as pi:
            page.locator('[id="%s"] .details_tabs_item' % CARD_ID, has_text="听课").first.click()
        popup = pi.value
        seen: list[str] = []
        popup.on("request", lambda r: seen.append(r.url))
        popup.wait_for_load_state("domcontentloaded")
        popup.wait_for_timeout(6000)

        out["popup_url"] = popup.url
        out["media_requests"] = [u for u in seen if any(k in u for k in ("videocc", "polyv", ".mp3", ".m3u8"))][:15]
        out["all_api"] = [u for u in seen if "/api/" in u][:15]
        out["session_keys"] = popup.evaluate("() => Object.keys(sessionStorage)")
        out["session_vals"] = popup.evaluate(
            "() => Object.fromEntries(Object.entries(sessionStorage).map(([k, v]) => [k, v.length > 300 ? v.slice(0, 300) + '...' : v]))"
        )
        html = popup.content()
        out["vid_hits"] = list(dict.fromkeys(re.findall(r"vid[\"']?\s*[:=]\s*[\"']([0-9a-f]{32})[\"']", html)))[:5]
        out["mp3_hits"] = list(dict.fromkeys(re.findall(r"https?://[^\"'\s]+?\.mp3[^\"'\s]*", html)))[:5]
        out["polyv_hits"] = list(dict.fromkeys(re.findall(r"https?://[a-z0-9.]*polyv[^\"'\s]{0,80}", html)))[:5]
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
