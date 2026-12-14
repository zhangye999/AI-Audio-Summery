# -*- coding: utf-8 -*-
"""查看数学课程（14299）的科目与讲次结构。临时用。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ai_audio.minshi import fetch_table  # noqa: E402


def main() -> None:
    t = fetch_table(14299)
    print("课程：", t["title"])
    for sub in t["subjects"]:
        print(f"  {sub['title']}: {len(sub['lessons'])} 讲")
        for les in sub["lessons"][:8]:
            print("     -", les["title"], "|", les["duration"])


if __name__ == "__main__":
    main()
