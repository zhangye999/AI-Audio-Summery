# -*- coding: utf-8 -*-
"""探测 5：用 localStorage 里的 token 直调 API，确认课程表与音频地址。临时用。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://vip.minshiedu.com"
COURSE_ID = "14046"
LESSON_ID = "284140"


def token_from_storage() -> str:
    data = json.loads((ROOT / "cookies.json").read_text(encoding="utf-8"))
    for origin in data["origins"]:
        for item in origin["localStorage"]:
            if item["name"] == "user":
                return json.loads(item["value"])["token"]
    raise RuntimeError("cookies.json 里没有 user.token，请先重新登录")


def headers(token: str) -> dict:
    return {
        "authorization": token,
        "joineast-system-id": "82",
        "platform-proxy": "am9pbmVhc3QtYXBw",
        "accept": "application/json, text/plain, */*",
        "referer": BASE + "/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
    }


def main() -> None:
    tk = token_from_storage()
    print("token 长度:", len(tk))
    h = headers(tk)

    r = requests.get(f"{BASE}/api/learning/ext/courseDetails/new/courseTableInfo/{COURSE_ID}", headers=h, timeout=20)
    print("courseTableInfo:", r.status_code)
    info = r.json()
    print(json.dumps(info, ensure_ascii=False)[:800])

    r2 = requests.get(f"{BASE}/api/learning/ext/courseDetails/play/{LESSON_ID}?version=1", headers=h, timeout=20)
    print("\nplay:", r2.status_code)
    play = r2.json()
    text = json.dumps(play, ensure_ascii=False)
    print(text[:1200])
    print("\n.mp3 命中:", [u[:140] for u in dict.fromkeys(re.findall(r"https?://[^\"\\\s]+?\.mp3[^\"\\\s]*", text))][:3])


if __name__ == "__main__":
    main()
