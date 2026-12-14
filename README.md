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

## 进度

- [x] 阶段一 爬虫：通用直链 / `<audio>` / 懒加载 / 内联 JSON / m3u8，断点续传 + 清单
- [ ] 阶段二 转写总结：Whisper 长篇分段转写 + 按考点归纳成纲要
- [ ] 阶段三 核对：与 `markdown/xmind output/` 逐节比对新旧考点，产出 `markdown/new markdown/`
