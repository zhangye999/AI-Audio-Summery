# -*- coding: utf-8 -*-
"""命令行入口：python main.py crawl <url> --subject 教育学"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .crawler import crawl
from .download import Downloader, find_ffmpeg
from .fetch import HttpClient

ROOT = Path(__file__).resolve().parent.parent


def _cmd_crawl(args: argparse.Namespace) -> int:
    out_dir = Path(args.out) if args.out else ROOT / "audio" / args.subject
    client = HttpClient(
        cookies_file=args.cookies,
        retries=args.retries,
        proxy=args.proxy,
        delay=0 if args.fast else 0.3,
    )
    candidates = crawl(
        args.url,
        client,
        follow=args.follow or "",
        max_pages=args.max_pages,
    )
    if not candidates:
        print("\n没有可下载的音频，已停止。")
        return 1

    print(f"\n共 {len(candidates)} 个音频 → {out_dir}")
    downloader = Downloader(client, out_dir, workers=args.workers, overwrite=args.overwrite)
    results = downloader.run(candidates, start_index=args.start_index, dry_run=args.dry_run)
    if args.dry_run:
        return 0

    ok = [r for r in results if r["status"] == "ok"]
    bad = [r for r in results if r["status"] != "ok"]
    total_mb = sum(r["bytes"] for r in ok) / 1024 / 1024
    print(f"\n完成：成功 {len(ok)}，失败 {len(bad)}，合计 {total_mb:.1f} MB")
    if bad:
        print("失败清单（可直接重跑，脚本会跳过已完成的文件）：")
        for r in bad:
            print(f"  - {r['url']}\n    {r.get('error')}")
    print(f"清单：{downloader.manifest_path}")
    return 0 if not bad else 2


def _cmd_doctor(_: argparse.Namespace) -> int:
    print(f"Python      : {sys.version.split()[0]}  ({sys.executable})")
    missing = []
    for mod in ("requests", "bs4", "lxml", "tqdm", "yaml"):
        try:
            __import__(mod)
            print(f"  ✓ {mod}")
        except ImportError:
            print(f"  ✗ {mod} 缺失")
            missing.append(mod)
    ff = find_ffmpeg()
    print(f"ffmpeg      : {ff or '未安装（HLS 合并需要，MP3 直链不需要）'}")
    if missing:
        print("\n缺少依赖，执行： pip install -r requirements.txt")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-audio",
        description="课程网页音频抓取 → 本地音频库（后续步骤：转写总结、与 xmind 核对）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("crawl", help="抓取网页音频并下载")
    c.add_argument("url", help="课程页面或目录页地址")
    c.add_argument("--subject", default="未分类", help="学科分类，决定默认输出目录 audio/<subject>")
    c.add_argument("--out", default="", help="自定义输出目录")
    c.add_argument("--follow", default="", help="目录页模式：抓取链接文本含此关键字的子页面")
    c.add_argument("--max-pages", type=int, default=50, help="目录页最多抓取多少个子页面")
    c.add_argument("--cookies", default="", help="cookies.txt / cookies.json 路径")
    c.add_argument("--proxy", default="", help="代理，如 http://127.0.0.1:7890")
    c.add_argument("--workers", type=int, default=3, help="并发下载数")
    c.add_argument("--start-index", type=int, default=1, help="文件编号起始值，便于接着已有课时往后排")
    c.add_argument("--overwrite", action="store_true", help="已存在的文件也重新下载")
    c.add_argument("--dry-run", action="store_true", help="只列出解析到的音频，不下载")
    c.add_argument("--fast", action="store_true", help="关闭请求间隔限速")
    c.add_argument("--retries", type=int, default=4)
    c.set_defaults(func=_cmd_crawl)

    d = sub.add_parser("doctor", help="检查运行环境与依赖")
    d.set_defaults(func=_cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
