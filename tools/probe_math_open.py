# -*- coding: utf-8 -*-
"""探测：点开「27届中学数学线上班」，拿 courseCatalog id 与科目结构。临时用。"""

from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        ctx = browser.contexts[0]
        page = ctx.pages[0]
        page.locator(".learningInfo-list-item").first.click()
        page.wait_for_timeout(5000)
        print(json.dumps({"url": page.url, "title": page.title()}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
