# -*- coding: utf-8 -*-
"""探测 3：直接用 cookie 调站点 API，看课程表与播放信息里有没有音频地址。临时用。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ai_audio.fetch import HttpClient  # noqa: E402

BASE = "https://vip.minshiedu.com"
COURSE_ID = "14046"
LESSON_ID = "284140"


def show(label: str, data, depth: int = 0) -> None:
    """浅层打印结构，不刷屏。"""
    pad = "  " * depth
    if isinstance(data, dict):
        print(f"{pad}{label}: dict({len(data)})")
        for k, v in list(data.items())[:40]:
            if isinstance(v, (dict, list)):
                show(k, v, depth + 1)
            else:
                s = str(v)
                print(f"{pad}  {k} = {s[:90]}")
    elif isinstance(data, list):
        print(f"{pad}{label}: list({len(data)})")
        if data:
            show("[0]", data[0], depth + 1)


def main() -> None:
    client = HttpClient(cookies_file="cookies.txt")

    r = client.get(f"{BASE}/api/learning/ext/courseDetails/new/courseTableInfo/{COURSE_ID}")
    info = r.json()
    print("=== courseTableInfo ===")
    show("root", info if isinstance(info, dict) else {"data": info}, 0)

    # 找课程表数组
    rows = None
    for key in ("data", "result", "rows"):
        node = info.get(key) if isinstance(info, dict) else None
        if isinstance(node, list):
            rows = node
            break
        if isinstance(node, dict):
            for k2 in ("list", "rows", "records", "courseTableList"):
                if isinstance(node.get(k2), list):
                    rows = node[k2]
                    break
        if rows:
            break
    if rows:
        print(f"\n课程表条数：{len(rows)}，前 3 条：")
        for item in rows[:3]:
            print(json.dumps(item, ensure_ascii=False)[:300])

    r2 = client.get(f"{BASE}/api/learning/ext/courseDetails/play/{LESSON_ID}?version=1")
    play = r2.json()
    print("\n=== play/284140 状态 ===", r2.status_code)
    show("play", play if isinstance(play, dict) else {"data": play}, 0)

    text = json.dumps(play, ensure_ascii=False)
    mp3 = re.findall(r"https?://[^\"'\s]+?\.mp3[^\"'\s]*", text)
    print("\nmp3 直链：", [u[:120] for u in dict.fromkeys(mp3)][:3])


if __name__ == "__main__":
    main()
