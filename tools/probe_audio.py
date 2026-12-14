# -*- coding: utf-8 -*-
"""探测 8：在播放器里切到「音频」，读出 mp3 地址，并记录切换时的网络请求。临时用。"""

from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
LESSON_ID = "284142"


def main() -> None:
    out: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        ctx = browser.contexts[0]
        popups = [pg for pg in ctx.pages if "playerVideo" in pg.url]
        page = popups[0]
        seen: list[str] = []
        page.on("request", lambda r: seen.append(r.url))

        page.evaluate("(id) => localStorage.setItem('courseId', id)", LESSON_ID)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(6000)

        # 鼠标移到播放器上，控件才会显形
        page.mouse.move(600, 400)
        page.wait_for_timeout(800)

        out["settings_count"] = page.locator("button.pv-icon-settings").count()
        if out["settings_count"]:
            page.locator("button.pv-icon-settings").first.click()
            page.wait_for_timeout(800)
            out["panel_html"] = page.evaluate(
                """() => { const w = document.querySelector('.pv-setting-select-wrap'); return w ? w.outerHTML.slice(0, 600) : null; }"""
            )
            out["panel_text"] = page.evaluate(
                """() => { const w = document.querySelector('.pv-setting-select-wrap'); return w ? w.innerText.replace(/\\s+/g,' ').trim() : null; }"""
            )
            # 点「音频」
            try:
                page.get_by_text("音频", exact=True).first.click(timeout=4000)
                page.wait_for_timeout(4000)
            except Exception as exc:  # noqa: BLE001
                out["click_audio_error"] = repr(exc)
            out["video_src"] = page.evaluate(
                """() => Array.from(document.querySelectorAll('video')).map(v => ({src: v.src, dur: v.duration}))"""
            )
        out["secure_requests"] = [u for u in seen if "player.polyv.net/secure" in u or ".mp3" in u][:10]
        print(json.dumps(out, ensure_ascii=False, indent=1)[:2500])


if __name__ == "__main__":
    main()
