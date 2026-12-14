# -*- coding: utf-8 -*-
"""下载器：断点续传、并发、HLS 合并、清单落盘。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from tqdm import tqdm

from .extract import AudioCandidate, parse_m3u8, pick_best_variant
from .fetch import HttpClient

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def sanitize(name: str, max_len: int = 80) -> str:
    name = _BAD_CHARS.sub(" ", name or "").strip(" .")
    name = re.sub(r"\s{2,}", " ", name)
    return (name[:max_len].rstrip(" .") or "untitled")


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Downloader:
    def __init__(self, client: HttpClient, out_dir: Path, workers: int = 3, overwrite: bool = False):
        self.client = client
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.workers = max(1, workers)
        self.overwrite = overwrite
        self.manifest_path = self.out_dir / "_manifest.jsonl"

    # ---------- 清单 ----------
    def _record(self, item: dict) -> None:
        with self.manifest_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    def existing_files(self) -> dict[str, int]:
        if not self.manifest_path.exists():
            return {}
        done: dict[str, int] = {}
        for line in self.manifest_path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("status") == "ok" and rec.get("file"):
                done[rec["url"]] = rec.get("bytes", 0)
        return done

    # ---------- 单文件 ----------
    def _download_file(self, cand: AudioCandidate, target: Path) -> int:
        part = target.with_suffix(target.suffix + ".part")
        downloaded = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={downloaded}-"} if downloaded else {}

        resp = self.client.stream(cand.url, headers=headers)
        try:
            if downloaded and resp.status_code != 206:
                # 服务器不支持断点续传，从头来
                downloaded = 0
                part.unlink(missing_ok=True)
            total = int(resp.headers.get("Content-Length", 0)) + downloaded
            mode = "ab" if downloaded else "wb"
            with part.open(mode) as f, tqdm(
                total=total or None,
                initial=downloaded,
                unit="B",
                unit_scale=True,
                unit_divisor=1024,
                desc=sanitize(target.stem, 36),
                leave=False,
            ) as bar:
                for chunk in resp.iter_content(256 * 1024):
                    if chunk:
                        f.write(chunk)
                        bar.update(len(chunk))
        finally:
            resp.close()

        if target.exists():
            target.unlink()
        part.replace(target)
        return target.stat().st_size

    # ---------- HLS ----------
    def _download_hls(self, cand: AudioCandidate, target: Path) -> Path:
        text = self.client.get_text(cand.url)
        kind, urls = parse_m3u8(text, cand.url)
        if kind == "master":
            if not urls:
                raise RuntimeError(f"master m3u8 无可用码率: {cand.url}")
            playlist = pick_best_variant(urls)
            kind, urls = parse_m3u8(self.client.get_text(playlist), playlist)
        if not urls:
            raise RuntimeError(f"m3u8 未解析到分片: {cand.url}")

        seg_dir = target.parent / "_hls" / target.stem
        seg_dir.mkdir(parents=True, exist_ok=True)
        seg_files: list[Path] = []
        for i, seg_url in enumerate(tqdm(urls, desc=f"{sanitize(target.stem, 24)} 分片", leave=False)):
            seg = seg_dir / f"{i:05d}{os.path.splitext(seg_url.split('?')[0])[1] or '.ts'}"
            seg_files.append(seg)
            if seg.exists() and seg.stat().st_size > 0:
                continue
            resp = self.client.stream(seg_url)
            try:
                seg.write_bytes(resp.content)
            finally:
                resp.close()

        ffmpeg = find_ffmpeg()
        if ffmpeg:
            with (seg_dir / "segments.txt").open("w", encoding="utf-8") as f:
                for seg in seg_files:
                    f.write(f"file '{seg.as_posix()}'\n")
            cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(seg_dir / "segments.txt"),
                "-c", "copy", str(target),
            ]
            subprocess.run(cmd, check=True)
            return target

        # 无 ffmpeg 时退化为二进制拼接（TS 分段可直接拼），落 .ts 由后续转写环节处理
        ts_path = target.with_suffix(".ts")
        with ts_path.open("wb") as out:
            for seg in seg_files:
                out.write(seg.read_bytes())
        print("  ! 未检测到 ffmpeg，已按二进制拼成 .ts；建议安装 ffmpeg 以便合并转码")
        return ts_path

    # ---------- 批处理 ----------
    def run(self, candidates: list[AudioCandidate], start_index: int = 1, dry_run: bool = False) -> list[dict]:
        stored = self.existing_files()
        jobs: list[tuple[AudioCandidate, Path]] = []
        index = start_index
        for cand in candidates:
            ext = ".m4a" if cand.kind == "hls" else (os.path.splitext(cand.url.split("?")[0])[1].lower() or ".mp3")
            target = self.out_dir / f"{index:03d}_{sanitize(cand.title)}{ext}"
            index += 1
            if not self.overwrite and cand.url in stored and target.exists():
                print(f"  - 已存在，跳过：{target.name}")
                continue
            jobs.append((cand, target))

        if dry_run:
            for cand, target in jobs:
                print(f"  [dry-run] {cand.kind:4} {target.name}  <- {cand.url}")
            return []

        results: list[dict] = []

        def task(cand: AudioCandidate, target: Path) -> dict:
            t0 = time.time()
            try:
                if cand.kind == "hls":
                    final = self._download_hls(cand, target)
                else:
                    self._download_file(cand, target)
                    final = target
                rec = {
                    **asdict(cand),
                    "file": str(final.relative_to(self.out_dir)),
                    "bytes": final.stat().st_size,
                    "sha256": sha256_of(final),
                    "status": "ok",
                    "seconds": round(time.time() - t0, 1),
                    "time": datetime.now().isoformat(timespec="seconds"),
                }
            except Exception as exc:  # noqa: BLE001
                rec = {
                    **asdict(cand),
                    "file": "",
                    "bytes": 0,
                    "status": "failed",
                    "error": repr(exc),
                    "time": datetime.now().isoformat(timespec="seconds"),
                }
            self._record(rec)
            return rec

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {pool.submit(task, c, t): (c, t) for c, t in jobs}
            for fut in as_completed(futures):
                rec = fut.result()
                results.append(rec)
                flag = "OK " if rec["status"] == "ok" else "ERR"
                print(f"  [{flag}] {rec.get('file') or rec['url']} {rec.get('error', '')}")
        return results
