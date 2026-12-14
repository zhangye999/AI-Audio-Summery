# -*- coding: utf-8 -*-
"""离线自检：不联网，验证解析逻辑是否靠谱。

运行： python tests\test_extract.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai_audio.extract import extract_from_html, list_page_links, parse_m3u8  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample_index.html"
BASE = "https://www.example.com/course/index.html"


def main() -> int:
    html = FIXTURE.read_text(encoding="utf-8")
    items = extract_from_html(html, BASE)
    print(f"解析到 {len(items)} 个音频：")
    for it in items:
        print(f"  [{it.kind}] {it.title}  ->  {it.url}")

    urls = " ".join(i.url for i in items)
    checks = {
        "audio 标签相对路径": "https://www.example.com/media/lesson01.mp3" in urls,
        "a 标签绝对路径带查询串": "lesson02.mp3?token=abc" in urls,
        "data-audio 懒加载": "lesson03.m4a" in urls,
        "内联 JSON 转义斜杠": "lesson04.mp3" in urls,
        "m3u8 被识别为 hls": any(i.kind == "hls" for i in items),
    }
    links = list_page_links(html, BASE, keyword="/course/")
    print(f"\n目录链接 {len(links)} 个，首个：{links[0] if links else None}")

    media, segs = parse_m3u8("#EXTM3U\n#EXTINF:10,\na.ts\n#EXTINF:10,\nb.ts\n", "https://x.com/hls/i.m3u8")
    checks["m3u8 分片解析"] = media == "media" and len(segs) == 2

    print()
    for name, ok in checks.items():
        print(f"  {'✓' if ok else '✗'} {name}")
    failed = [k for k, v in checks.items() if not v]
    print("\n全部通过" if not failed else f"\n失败 {len(failed)} 项：{failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
