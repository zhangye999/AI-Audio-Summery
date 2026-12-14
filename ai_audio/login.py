# -*- coding: utf-8 -*-
r"""敏试教育（vip.minshiedu.com）登录：图形验证码可交给外部识别，短信验证码人工输入。

为什么要开浏览器而不是纯 requests：
    图形验证码由 POST /api/loginauth/graphic 返回 base64 图片，答案绑定在当前会话上。
    只有在这个浏览器会话里填、点、提交，cookie 才是有效的登录态。

图形验证码的两种处理方式（--captcha-mode）：
    auto    存图 -> 轮询 logs\captcha_answer.txt -> 读到就自动填入（默认）
            外部（人/助手）看 logs\captcha_*.png 后把答案写进该文件即可；
            超过 --captcha-wait 秒没有答案，自动降级为命令行手动输入。
    manual  直接在控制台输入。

用法：
    .\.venv\Scripts\python.exe -m ai_audio.login                 # auto 模式
    .\.venv\Scripts\python.exe -m ai_audio.login --captcha-mode manual
    .\.venv\Scripts\python.exe -m ai_audio.login --probe         # 只验证链路，不发短信

登录成功后产出：
    cookies.txt    Netscape 格式，给 main.py crawl --cookies 用
    cookies.json   Playwright 完整 storage_state（含 localStorage）
运行日志：logs\login_run.log（外部程序可据此判断进度，不必盯着窗口）
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, TimeoutError as PWTimeoutError, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / ".browser_profile"      # 持久化浏览器配置，下次可免登录
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "login_run.log"
ANSWER_FILE = LOG_DIR / "captcha_answer.txt"
REQUEST_FILE = LOG_DIR / "captcha_request.json"
COOKIE_TXT = ROOT / "cookies.txt"
COOKIE_JSON = ROOT / "cookies.json"

LOGIN_URL = "https://vip.minshiedu.com/#/login?redirect=/login"
DEFAULT_PHONE = "13370185578"

SELECTOR = {
    "tab_sms": "text=验证码登录",
    "phone": 'input[placeholder="请输入手机号码"]',
    "captcha": 'input[placeholder="请输入图形验证码"]',
    "sms": 'input[placeholder="请输入验证码"]',
    "captcha_img": 'form img[style*="cursor"]',
    # 获取验证码按钮：点完文字会变成「59s后重新获取」，不能用 :has-text 定位
    "send": "form button.is-round",
    "submit": "form button[type='submit']",
}

if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def log(msg: str) -> None:
    """同时输出到窗口和日志文件，方便外部轮询进度。"""
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        LOG_DIR.mkdir(exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def ask(prompt: str) -> str:
    """阻塞等待用户输入，空输入重问。"""
    while True:
        try:
            value = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            raise SystemExit("\n已取消。")
        if value:
            return value
        print("  （不能为空，请重新输入）")


def prune_captchas(keep: int = 10) -> None:
    """只保留最近几张验证码图，避免 logs 目录越堆越多。"""
    try:
        files = sorted(LOG_DIR.glob("captcha_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


def save_captcha(page: Page) -> Path | None:
    """截图当前图形验证码，并清掉上一轮的答案，避免串号。"""
    LOG_DIR.mkdir(exist_ok=True)
    try:
        src = page.locator(SELECTOR["captcha_img"]).first.get_attribute("src") or ""
    except PWTimeoutError:
        return None
    if "base64," not in src:
        return None
    raw = src.split("base64,", 1)[1]
    path = LOG_DIR / f"captcha_{datetime.now():%H%M%S}.png"
    path.write_bytes(base64.b64decode(raw))
    ANSWER_FILE.unlink(missing_ok=True)
    REQUEST_FILE.write_text(
        json.dumps({"png": str(path), "time": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False),
        encoding="utf-8",
    )
    prune_captchas()
    return path


def wait_answer(timeout: float) -> str | None:
    """轮询答案文件；读到即消费并返回。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if ANSWER_FILE.exists():
            try:
                value = ANSWER_FILE.read_text(encoding="utf-8").strip()
            except OSError:
                value = ""
            ANSWER_FILE.unlink(missing_ok=True)
            if value:
                return value
        time.sleep(0.4)
    return None


def resolve_captcha(page: Page, mode: str, wait_seconds: float, label: str = "") -> str:
    """取一张新验证码并拿到答案：auto 先等外部识别，超时降级为手动。"""
    img = save_captcha(page)
    if img:
        log(f"图形验证码已保存{label}：{img}")
    else:
        log("未能截取验证码图片，请直接看浏览器窗口")

    if mode == "auto":
        log(f"等待外部识别（最多 {int(wait_seconds)}s，答案写入 {ANSWER_FILE.name}）…")
        answer = wait_answer(wait_seconds)
        if answer:
            log(f"收到外部识别的验证码：{answer}")
            return answer
        log("等待超时，改为手动输入")
    return ask("请输入图形验证码，回车确认：")


def toast_text(page: Page) -> str:
    """读取 Element UI 的全局提示文字。"""
    try:
        return page.evaluate(
            """() => Array.from(document.querySelectorAll('.el-message'))
                .map(e => e.innerText.trim()).join(' | ')"""
        )
    except Exception:  # noqa: BLE001
        return ""


def fill(page: Page, selector: str, value: str) -> None:
    box = page.locator(selector).first
    box.click()
    box.fill(value)
    if box.input_value() != value:  # Vue 受控组件偶尔吞 fill
        box.type(value, delay=30)


def button_text(page: Page, selector: str, timeout: float = 800) -> str:
    """读按钮文字，元素消失/被替换时返回空串而不是抛异常。"""
    try:
        return page.locator(selector).first.inner_text(timeout=timeout).strip()
    except Exception:  # noqa: BLE001
        return ""


def send_sms(page: Page, timeout: float = 10.0) -> tuple[str, str]:
    """点「获取验证码」并判断结果：ok / error / unknown。"""
    btn = page.locator(SELECTOR["send"])
    if btn.count() == 0:
        return "error", "页面上找不到「获取验证码」按钮"
    try:
        btn.first.click(timeout=5000)
    except Exception as exc:  # noqa: BLE001
        if re.search(r"\d+\s*(s|秒)", button_text(page, SELECTOR["send"])):
            return "ok", "按钮已在倒计时，视为已发送"
        return "error", f"点击失败：{exc}"

    deadline = time.time() + timeout
    while time.time() < deadline:
        text = toast_text(page)
        if text:
            if any(k in text for k in ("错误", "失败", "不正确", "过期", "频繁", "超过")):
                return "error", text
            if any(k in text for k in ("成功", "已发送", "注意查收")):
                return "ok", text
        label = button_text(page, SELECTOR["send"])
        if re.search(r"\d+\s*(s|秒)", label) or "重新获取" in label:
            return "ok", label
        page.wait_for_timeout(300)
    return "unknown", toast_text(page)


def refresh_captcha(page: Page) -> None:
    try:
        page.locator(SELECTOR["captcha_img"]).first.click()
        page.wait_for_timeout(800)
    except PWTimeoutError:
        pass


def wait_login(page: Page, timeout: float = 120.0) -> tuple[bool, str]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        url = page.url
        if "/login" not in url:
            return True, url
        text = toast_text(page)
        if text and any(k in text for k in ("错误", "失败", "不正确", "过期")):
            return False, text
        page.wait_for_timeout(500)
    return False, f"超时未跳转，当前仍在 {page.url}"


def export_cookies(context) -> int:
    """导出 Netscape cookies.txt + storage_state。"""
    cookies = context.cookies()
    lines = ["# Netscape HTTP Cookie File", "# 由 ai_audio.login 生成，含登录态，勿提交仓库", ""]
    for c in cookies:
        domain = c["domain"]
        flag = "TRUE" if domain.startswith(".") else "FALSE"
        expires = int(c.get("expires") or 0)
        if expires <= 0:
            expires = int(time.time()) + 30 * 24 * 3600  # 会话 cookie 给个 30 天寿命
        lines.append(
            "\t".join([domain, flag, c.get("path", "/"), "TRUE" if c.get("secure") else "FALSE",
                       str(expires), c["name"], c["value"]])
        )
    COOKIE_TXT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    context.storage_state(path=str(COOKIE_JSON))
    return len(cookies)


def do_login(args: argparse.Namespace) -> int:
    with sync_playwright() as p:
        launch_args = ["--disable-blink-features=AutomationControlled"]
        if args.debug_port:
            launch_args.append(f"--remote-debugging-port={args.debug_port}")
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            channel="chrome",
            headless=False,
            viewport={"width": 1280, "height": 900},
            args=launch_args,
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(15000)
        try:
            log(f"打开登录页 {LOGIN_URL}")
            page.goto(LOGIN_URL, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)

            if page.locator(SELECTOR["phone"]).count() == 0:
                n = export_cookies(context)
                log(f"检测到已有登录态，直接导出 {n} 条 cookie（未重复登录）")
                return 0

            page.locator(SELECTOR["tab_sms"]).first.click()
            page.wait_for_selector(SELECTOR["captcha"], timeout=10000)
            fill(page, SELECTOR["phone"], args.phone)
            log(f"手机号已填：{args.phone}")

            refresh_captcha(page)

            if args.probe:
                resolve_captcha(page, args.captcha_mode, args.captcha_wait, "（probe）")
                log("--probe 模式：选择器、手机号、验证码抓图与识别链路正常，未提交任何请求")
                return 0

            sms_ready = False
            for attempt in range(1, args.max_tries + 1):
                code = resolve_captcha(page, args.captcha_mode, args.captcha_wait, f"（第 {attempt} 次）")
                fill(page, SELECTOR["captcha"], code)
                status, detail = send_sms(page)
                if status == "ok":
                    log(f"短信已发出（{detail}）")
                    sms_ready = True
                    break
                if status == "unknown":
                    log(f"未读到发送反馈（{detail or '无提示'}），可能已发出；继续等待短信")
                    sms_ready = True
                    break
                log(f"第 {attempt} 次失败：{detail}")
                if attempt >= args.max_tries:
                    log("多次失败，退出。请检查手机号或稍后再试。")
                    return 1
                refresh_captcha(page)

            if not sms_ready:
                return 1

            page.wait_for_timeout(1200)
            sms_code = ask("请输入手机收到的短信验证码，回车确认：")
            fill(page, SELECTOR["sms"], sms_code)
            log("提交登录…")
            page.locator(SELECTOR["submit"]).first.click()

            ok, detail = wait_login(page, timeout=args.timeout)
            if not ok:
                log(f"登录失败：{detail}")
                shot = LOG_DIR / f"login_failed_{datetime.now():%H%M%S}.png"
                try:
                    page.screenshot(path=str(shot), full_page=True)
                    log(f"已保存失败截图：{shot}")
                except Exception:  # noqa: BLE001
                    pass
                return 1

            n = export_cookies(context)
            log(f"登录成功，已导出 {n} 条 cookie：{COOKIE_TXT.name} / {COOKIE_JSON.name}")
            log("下一步： .\\.venv\\Scripts\\python.exe main.py crawl \"<课程页URL>\" --subject pedagogy --cookies cookies.txt --dry-run")
            page.wait_for_timeout(1200)
            return 0
        finally:
            if args.keep_open:
                log(f"浏览器保持打开，方便人工导航取证；关闭浏览器窗口即结束（调试端口 {args.debug_port or '未开'}）")
                try:
                    while context.pages:
                        time.sleep(1)
                except (KeyboardInterrupt, Exception):  # noqa: BLE001
                    pass
            try:
                context.close()   # 关掉浏览器窗口，不留进程
            except Exception:  # noqa: BLE001
                pass
            REQUEST_FILE.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="敏试教育网页版登录，导出 cookie 供爬虫使用")
    parser.add_argument("--phone", default=DEFAULT_PHONE, help="登录手机号")
    parser.add_argument("--captcha-mode", choices=["auto", "manual"], default="auto",
                        help="auto：等外部把答案写进 logs\\captcha_answer.txt；manual：控制台输入")
    parser.add_argument("--captcha-wait", type=float, default=120,
                        help="auto 模式等待外部识别答案的秒数，超时转手动")
    parser.add_argument("--probe", action="store_true", help="只验证链路，不点发送短信")
    parser.add_argument("--keep-open", action="store_true", help="登录/导出后不关浏览器，留着人工导航")
    parser.add_argument("--debug-port", type=int, default=0,
                        help="开远程调试端口（如 9222），便于外部 CDP 连接检查页面")
    parser.add_argument("--max-tries", type=int, default=3, help="图形验证码最多重试次数")
    parser.add_argument("--timeout", type=float, default=120, help="点击登录后等待跳转的秒数")
    args = parser.parse_args()
    try:
        return do_login(args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130
    except Exception as exc:  # noqa: BLE001
        import traceback

        print(f"\n登录流程异常：{exc!r}")
        traceback.print_exc()
        print("浏览器窗口已关闭。把上面的报错发我即可定位。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
