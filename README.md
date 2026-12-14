# AI-Audio-Summery

课程已经学过一遍，但怕有遗漏、理解偏差和新考点。逐个重听课效率极低，所以把「重听」交给机器：
**抓取音频 → 转写并总结成纲要/思维导图 → 与旧 xmind 导出的 markdown 逐条核对，产出可直接背诵的新 markdown。**

```
网页课程 ──① 爬虫──▶ audio/<学科>/*.mp3
                          │
                    ② 转写 + 总结（Whisper / ASR + LLM）
                          ▼
                  markdown/新总结 纲要式 md
                          │
                    ③ 与 markdown/xmind output/*.md 对比（增删改）
                          ▼
                  markdown/new markdown/*.md ──▶ 导入 XMind
```

## 目录

```
audio/                     抓到的音频（不进仓库，按学科分目录）
  pedagogy/  psychology/  education regulation/  math/  math teaching method/
markdown/
  xmind output/            旧导图导出的 md（核对基准）
  new markdown/            核对后生成的新 md（成品）
docs/                      项目信息、笔记
ai_audio/                  代码
  fetch.py                 HTTP 会话：UA / Cookie / 重试 / 限速
  extract.py               从 HTML、内联 JSON 中抽音频直链；m3u8 解析
  download.py              下载器：断点续传、并发、HLS 合并、sha256、清单
  crawler.py               抓取编排：单页 / 目录页 → 课时页
  cli.py                   命令行
tests/                     离线解析自检
```

## 快速开始

```powershell
# 依赖已装在 .venv，若换机器：
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 自检（不联网）
.\.venv\Scripts\python.exe tests\test_extract.py

# 环境体检
.\.venv\Scripts\python.exe main.py doctor
```

### 抓取

```powershell
# 只看解析结果，先确认能不能抓到
.\.venv\Scripts\python.exe main.py crawl "<课程页URL>" --subject pedagogy --dry-run

# 单页下载
.\.venv\Scripts\python.exe main.py crawl "<单节课页面>" --subject pedagogy

# 目录页模式：抓取链接文字含「第」的课时页，逐个解析下载
.\.venv\Scripts\python.exe main.py crawl "<目录页URL>" --subject pedagogy --follow "第"

# 需要登录的课程：浏览器导出 cookies.txt（Netscape 格式）后传入
.\.venv\Scripts\python.exe main.py crawl "<URL>" --subject pedagogy --cookies cookies.txt
```

常用参数：`--workers 3` 并发、`--start-index 21` 接着已有编号往后排、`--overwrite` 重下、
`--max-pages 50` 目录页最多翻多少节、`--retries 4`、`--fast` 关限速。

下载完成后目录里会有：

- `NNN_课时标题.mp3` —— 统一编号，天然等于听课顺序，便于后续按顺序总结；
- `_manifest.jsonl` —— 每条的 URL、字节数、sha256、耗时、状态。失败重跑会**跳过已完成**的文件，只补失败的。

### 断点续传与去重

下载先写 `.part`，再用 `Range` 续传；完成后校验 sha256 才改名为正式文件。重跑同一批任务时，
清单里状态为 ok 且文件仍在的条目直接跳过，不会重复消耗流量。

### HLS（m3u8）课程

分片会先落到 `audio/<学科>/_hls/<课时>/`，再用 ffmpeg 无损合并为 `.m4a`。
没装 ffmpeg 时会退化为二进制拼接成 `.ts`（能用但不推荐）。建议：

```powershell
winget install --id Gyan.FFmpeg -e
```

## 抓不到音频时

脚本会打印排查提示。常见三类：

1. **页面是 JS 渲染的（SPA/Vue/React）**：源码里没有音频字样，需要抓 XHR 接口或在浏览器里渲染后再解析。
2. **需要登录**：导出 cookies.txt 用 `--cookies` 传入；有的站点还要 `--proxy` 走本地代理。
3. **站点有签名/加密参数**（如带 `sign`、`token` 的直链）：需要按站点写专用适配器，放在 `ai_audio/adapters/` 下。

遇到这三种，把课程页 URL 发我，按真实结构补适配器比盲改通用规则更快。

## 敏试教育（vip.minshiedu.com）实战流程

站点是 Vue SPA + Element UI，课程音频挂在 Polyv 播放器里。实测结论：

| 事实 | 影响 |
|---|---|
| 课程表接口 `courseTableInfo/14046` 需要 `authorization: <JWT>`，JWT 存在 localStorage 的 `user.token` | 登录后从 `cookies.json` 取 token，课程表可以纯 requests 拉，不用浏览器 |
| 登录态不持久（`JSESSIONID` + sessionStorage 里只有 loginTime，重开浏览器就掉登录） | 每次新开浏览器要重新登录一次，登录后把当轮抓取跑完 |
| 视频 vid 与音频 vid 不是同一个（同一讲 mp3 的 hash 与 videoId 无关） | 必须让播放器切到「音频」模式，读 `video.pv-video` 的 `src`，无法拼 URL |
| mp3 直链 `https://mpv.videocc.net/...` 免 cookie 免鉴权 | 拿到地址后可用 requests 并发下载，断点续传 |
| 部分讲次未上传，播放器显示「直播未开始，请稍等」 | 解析时自动跳过，记进缓存，之后 `--force` 可重扫 |

四步：

```powershell
# 1) 登录（图形验证码可自动代填，短信码由你输入）
.\.venv\Scripts\python.exe -m ai_audio.login

# 2) 看课程表
.\.venv\Scripts\python.exe -m ai_audio.minshi table

# 3) 解析每讲的 mp3 地址（复用已登录浏览器，写 data\audio_index.json）
.\.venv\Scripts\python.exe -m ai_audio.minshi resolve --subject 教育学

# 4) 下载（断点续传，已存在自动跳过）
.\.venv\Scripts\python.exe -m ai_audio.minshi download --workers 4
```

科目与目录对应：教育学 → `audio/pedagogy`，心理学 → `audio/psychology`，师德法规 → `audio/education regulation`。

**图形验证码协作**：`login.py` 存图到 `logs\captcha_YYYYMMDD.png` 后会轮询 `logs\captcha_answer.txt`（默认 120 秒）。
把答案写进该文件即自动填入并点「获取验证码」；超时则降级为控制台手动输入。验证码是算式题（如 `5 × 7 = ?` → 35）。

## 进度

- [x] 阶段一 爬虫：通用直链 / `<audio>` / 懒加载 / 内联 JSON / m3u8，断点续传 + 清单
- [ ] 阶段二 转写总结：Whisper 长篇分段转写 + 按考点归纳成纲要
- [ ] 阶段三 核对：与 `markdown/xmind output/` 逐节比对新旧考点，产出 `markdown/new markdown/`
