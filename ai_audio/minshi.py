# -*- coding: utf-8 -*-
"""敏试教育（vip.minshiedu.com）音频抓取适配器。

站点结构：课程 14046 = 27届中小学教综线上班，下分 教育学 / 心理学 / 师德法规 三个科目。
每讲在 Polyv 播放器里有一份独立的「音频」资源（mp3），音频 vid 与视频 vid 不一定相同，
所以必须让播放器自己切到「音频」模式，读出 video.pv-video 的 src。

三段式：
    table     用 token 直接调 API 拿课程表（不碰浏览器）
    resolve   连上已登录的浏览器，逐讲切音频、读出 mp3 地址，缓存到 data/audio_index.json
    download  按缓存并发下载，断点续传，按 <科目目录>/<讲次标题>.mp3 落盘

用法：
    python -m ai_audio.minshi table
    python -m ai_audio.minshi resolve --subject 教育学
    python -m ai_audio.minshi download --subject 教育学
    python -m ai_audio.minshi all --subject 教育学        # resolve + download
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from tqdm import tqdm

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
INDEX_FILE = DATA_DIR / "audio_index.json"
COOKIE_JSON = ROOT / "cookies.json"

BASE = "https://vip.minshiedu.com"
COURSE_ID = 14046
CDP = "http://127.0.0.1:9222"

SUBJECT_DIRS = {
    "教育学": "pedagogy",
    "心理学": "psychology",
    "师德法规": "education regulation",
    "主干知识": "math",
    "数学": "math",
    "教材教法": "math teaching method",
    "数学教学论": "math teaching method",
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36")

BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def safe_name(title: str, max_len: int = 80) -> str:
    name = BAD_CHARS.sub(" ", title or "").strip(" .")
    return re.sub(r"\s{2,}", " ", name)[:max_len].rstrip(" .") or "untitled"


# ---------------- token / API ----------------
def load_token() -> str:
    if not COOKIE_JSON.exists():
        raise SystemExit("缺少 cookies.json，请先运行：python -m ai_audio.login")
    data = json.loads(COOKIE_JSON.read_text(encoding="utf-8"))
    for origin in data.get("origins", []):
        for item in origin.get("localStorage", []):
            if item.get("name") == "user":
                token = json.loads(item["value"]).get("token")
                if token:
                    return token
    raise SystemExit("cookies.json 里没有 user.token，请重新登录")


def api_headers(token: str) -> dict:
    return {
        "authorization": token,
        "joineast-system-id": "82",
        "platform-proxy": "am9pbmVhc3QtYXBw",
        "accept": "application/json, text/plain, */*",
        "referer": BASE + "/",
        "user-agent": UA,
    }


def fetch_table(course_id: int = COURSE_ID) -> dict:
    """返回 {'title': ..., 'subjects': [{'title':..., 'lessons':[{id,title,duration}]}]}"""
    token = load_token()
    resp = requests.get(
        f"{BASE}/api/learning/ext/courseDetails/new/courseTableInfo/{course_id}",
        headers=api_headers(token),
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json().get("data") or {}
    subjects = []
    for sub in data.get("courseList", []):
        lessons = []
        for item in sub.get("courseList", []):
            lessons.append({
                "id": str(item.get("courseTableId") or item.get("courseId")),
                "title": (item.get("title") or "").strip(),
                "duration": item.get("classHour") or "",
                "video_id": item.get("videoId") or "",
            })
        subjects.append({"title": sub.get("title") or "未命名", "lessons": lessons})
    return {"title": data.get("title") or str(course_id), "subjects": subjects}


# ---------------- 解析 mp3 地址 ----------------
def load_index() -> dict:
    if INDEX_FILE.exists():
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    return {}


def save_index(index: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


class SkipLesson(Exception):
    """该讲尚未上传/未开播，本轮跳过。"""


def _current_src(page) -> str:
    return page.evaluate(
        """() => { const v = document.querySelector('video.pv-video'); return v ? v.src : ''; }"""
    )


def _pending_notice(page) -> str:
    """返回「直播未开始，请稍等」这类未上传提示，没有则返回空串。"""
    try:
        return page.evaluate(
            """() => {
                const t = document.body ? document.body.innerText : '';
                const hits = ['直播未开始', '暂无回放', '回放生成中', '暂未上传'];
                return hits.find(k => t.includes(k)) || '';
            }"""
        )
    except Exception:  # noqa: BLE001
        return ""


def resolve_one(page, lesson_id: str, wait_s: float = 25.0) -> str:
    """把播放器切到该讲并读出 mp3 地址；未上传则抛 SkipLesson。"""
    page.evaluate("(id) => localStorage.setItem('courseId', id)", lesson_id)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(2500)

    notice = _pending_notice(page)
    if notice:
        raise SkipLesson(notice)

    try:
        page.wait_for_selector("video.pv-video", timeout=15000)
    except Exception:  # noqa: BLE001
        notice = _pending_notice(page)
        raise SkipLesson(notice or "播放器未加载出 video 元素")
    page.wait_for_timeout(1200)

    src = _current_src(page)
    if ".mp3" in src:
        return src

    # 控件默认隐藏，先把鼠标移到播放器上
    page.mouse.move(640, 420)
    page.wait_for_timeout(700)
    page.locator("button.pv-icon-settings").first.click(timeout=8000)
    page.wait_for_timeout(500)
    # 面板会盖在 video 上，用 DOM click 触发，绕开「被 video 拦截 pointer events」
    clicked = page.evaluate(
        """() => {
            const el = document.querySelector('.pv-setting-select-wrap span[data-mode="audio"]')
                    || document.querySelector('span[data-mode="audio"]');
            if (!el) return false;
            el.click();
            return true;
        }"""
    )
    if not clicked:
        raise RuntimeError("没找到「音频」切换按钮")

    deadline = time.time() + wait_s
    while time.time() < deadline:
        page.wait_for_timeout(500)
        src = _current_src(page)
        if ".mp3" in src:
            return src
    raise RuntimeError(f"未能在 {wait_s:.0f}s 内拿到 mp3 地址（lesson {lesson_id}）")


def cmd_resolve(args: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    table = fetch_table(args.course_id)
    index = load_index()
    targets = []
    for s_idx, sub in enumerate(table["subjects"]):
        if args.subject and sub["title"] not in args.subject:
            continue
        for order, les in enumerate(sub["lessons"]):
            entry = index.get(les["id"]) or {}
            if not args.force and (entry.get("mp3") or entry.get("skipped")):
                continue
            targets.append((s_idx, sub["title"], order, les))
    if args.limit:
        targets = targets[: args.limit]
    if not targets:
        log("没有需要解析的讲次（缓存已齐）")
        return 0

    log(f"待解析 {len(targets)} 讲，连接浏览器 CDP {args.cdp}")
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(args.cdp)
        ctx = browser.contexts[0]
        pages = [pg for pg in ctx.pages if "playerVideo" in pg.url]
        page = pages[0] if pages else ctx.new_page()
        if not pages:
            page.goto(f"{BASE}/#/playerVideo/{args.course_id}", wait_until="domcontentloaded")
            page.wait_for_timeout(3000)

        ok = skip = fail = 0
        for i, (s_idx, subject, order, les) in enumerate(targets, 1):
            try:
                mp3 = resolve_one(page, les["id"])
            except SkipLesson as exc:
                skip += 1
                index[les["id"]] = {
                    "subject": subject,
                    "subject_order": s_idx,
                    "order": order,
                    "title": les["title"],
                    "duration": les["duration"],
                    "video_id": les.get("video_id", ""),
                    "skipped": True,
                    "reason": str(exc),
                    "checked_at": datetime.now().isoformat(timespec="seconds"),
                }
                save_index(index)
                log(f"  [{i}/{len(targets)}] 跳过（未上传）：{les['title']} —— {exc}")
                continue
            except Exception as exc:  # noqa: BLE001
                fail += 1
                log(f"  [{i}/{len(targets)}] 失败 {les['title']}：{exc!r}")
                continue

            index[les["id"]] = {
                "subject": subject,
                "subject_order": s_idx,
                "order": order,
                "title": les["title"],
                "duration": les["duration"],
                "video_id": les.get("video_id", ""),
                "mp3": mp3,
                "resolved_at": datetime.now().isoformat(timespec="seconds"),
            }
            save_index(index)
            ok += 1
            log(f"  [{i}/{len(targets)}] {les['title']} → {mp3.split('/')[-1]}")
        log(f"解析完成：成功 {ok}，跳过 {skip}，失败 {fail}，缓存 {INDEX_FILE}")
    return 0 if fail == 0 else 2


# ---------------- 下载 ----------------
def download(url: str, dest: Path, retries: int = 4) -> int:
    if dest.exists() and dest.stat().st_size > 0:
        return dest.stat().st_size
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(retries + 1):
        try:
            have = part.stat().st_size if part.exists() else 0
            headers = {"User-Agent": UA, "Referer": BASE + "/"}
            if have:
                headers["Range"] = f"bytes={have}-"
            with requests.get(url, headers=headers, stream=True, timeout=60) as r:
                if have and r.status_code != 206:
                    have = 0
                    part.unlink(missing_ok=True)
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0) + have
                mode = "ab" if have else "wb"
                with part.open(mode) as f, tqdm(
                    total=total or None, initial=have, unit="B", unit_scale=True,
                    unit_divisor=1024, desc=safe_name(dest.stem, 28), leave=False,
                ) as bar:
                    for chunk in r.iter_content(256 * 1024):
                        if chunk:
                            f.write(chunk)
                            bar.update(len(chunk))
            part.replace(dest)
            return dest.stat().st_size
        except Exception as exc:  # noqa: BLE001
            if attempt >= retries:
                raise
            log(f"  重试 {attempt + 1}/{retries}：{exc!r}")
            time.sleep(2 * (attempt + 1))
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    index = load_index()
    rows = []
    for lid, item in index.items():
        if args.subject and item.get("subject") not in args.subject:
            continue
        if not item.get("mp3"):
            continue
        rows.append((lid, item))
    # 按课程表原顺序（科目 → 讲次）下载
    rows.sort(key=lambda kv: (kv[1].get("subject_order", 99), kv[1].get("order", 999)))

    if not rows:
        log("缓存里没有可下载的讲次，先跑 resolve")
        return 1

    ok = skipped = fail = 0
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def task(lid: str, item: dict):
        subject_dir = SUBJECT_DIRS.get(item.get("subject", ""), safe_name(item.get("subject", "未分类")))
        dest = ROOT / "audio" / subject_dir / (safe_name(item["title"]) + ".mp3")
        if dest.exists() and dest.stat().st_size > 1_000_000:
            return "skip", dest, dest.stat().st_size
        size = download(item["mp3"], dest)
        return "ok", dest, size

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(task, lid, item): (lid, item) for lid, item in rows}
        for fut in as_completed(futures):
            lid, item = futures[fut]
            try:
                state, dest, size = fut.result()
            except Exception as exc:  # noqa: BLE001
                fail += 1
                log(f"  [失败] {item['title']}：{exc!r}")
                continue
            if state == "skip":
                skipped += 1
                log(f"  [已存在] {dest.name}")
            else:
                ok += 1
                log(f"  [完成] {dest.name}  {size / 1024 / 1024:.1f} MB")
    log(f"下载结束：新增 {ok}，已存在 {skipped}，失败 {fail}")
    return 0 if fail == 0 else 2


# ---------------- table ----------------
def cmd_table(args: argparse.Namespace) -> int:
    table = fetch_table(args.course_id)
    print(f"课程：{table['title']}")
    total = 0
    for sub in table["subjects"]:
        total += len(sub["lessons"])
        print(f"  {sub['title']}: {len(sub['lessons'])} 讲  →  audio/{SUBJECT_DIRS.get(sub['title'], '?')}")
    print(f"合计 {total} 讲")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="敏试教育课程音频抓取")
    sub = parser.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("table", help="打印课程表")
    t.add_argument("--course-id", type=int, default=COURSE_ID, help="课程 id，默认教综班 14046，数学班 14299")
    t.set_defaults(func=cmd_table)

    r = sub.add_parser("resolve", help="浏览器里逐讲解析 mp3 地址（需先登录并保持浏览器打开）")
    r.add_argument("--course-id", type=int, default=COURSE_ID)
    r.add_argument("--subject", nargs="*", default=[], help="只处理指定科目，如 --subject 教育学")
    r.add_argument("--limit", type=int, default=0, help="最多解析几讲，便于试跑")
    r.add_argument("--force", action="store_true", help="忽略缓存重新解析")
    r.add_argument("--cdp", default=CDP, help="CDP 地址")
    r.set_defaults(func=cmd_resolve)

    d = sub.add_parser("download", help="按缓存下载音频")
    d.add_argument("--subject", nargs="*", default=[], help="只下载指定科目")
    d.add_argument("--workers", type=int, default=3)
    d.set_defaults(func=cmd_download)

    a = sub.add_parser("all", help="先解析再下载")
    a.add_argument("--course-id", type=int, default=COURSE_ID)
    a.add_argument("--subject", nargs="*", default=[])
    a.add_argument("--limit", type=int, default=0)
    a.add_argument("--force", action="store_true")
    a.add_argument("--workers", type=int, default=3)
    a.add_argument("--cdp", default=CDP)

    args = parser.parse_args()
    if args.cmd == "all":
        code = cmd_resolve(argparse.Namespace(
            course_id=args.course_id, subject=args.subject, limit=args.limit,
            force=args.force, cdp=args.cdp,
        ))
        if code != 0:
            log("解析有失败项，仍尝试下载已解析的部分")
        return cmd_download(argparse.Namespace(subject=args.subject, workers=args.workers))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
