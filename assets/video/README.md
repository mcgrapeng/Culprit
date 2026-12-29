# 介绍视频的素材与脚本

这个目录放着 README 里那两支介绍视频，以及生成它们的全部输入。

| 文件 | 是什么 |
|---|---|
| `culprit-intro.mp4` | 英文旁白版，2 分 47 秒 |
| `culprit-intro-poster.jpg` | 英文版的封面帧 |
| `culprit-intro-zh.mp4` | 中文旁白版，同一支片子换一条嗓子 |
| `culprit-intro-zh-poster.jpg` | 中文版的封面帧 |

**两支片子是同一次剪辑。** 场景、字幕、画面完全一样，只有旁白和字幕卡里两行的主次换了：英文版英文在上，中文版中文在上。

## 生成

```bash
python3 scripts/build-intro-video.py --lang en
python3 scripts/build-intro-video.py --lang zh
```

脚本是**可复现**的：同一份输入（旁白脚本 + 截图 + 字体）渲染出同一个文件。`--check` 会重渲染一遍并逐字节比对已入库的 MP4，不一致就退出 1 —— 改了旁白或换了截图之后，用它确认要不要重新提交。

封面帧（poster）也是脚本生成的，取「发送之前」那一帧：左边是日志面板，右边是写着片段、模型和目的地的分析面板 —— 一眼能看出这东西在做什么。README 在视频播之前先显示这一帧。

```bash
python3 scripts/build-intro-video.py --lang en --check
python3 scripts/build-intro-video.py --verify-claims
```

`--verify-claims` 查的是另一件事：旁白里的数字跟代码还对不对得上。它数一遍 MCP 工具、检查规则、术语解释这三处，跟 `narration.json` 里写的比。数字对不上就退出 1 —— 片子不会变成一句听起来没毛病的假话。

## 词典缺词会**直接失败**，不是静默丢掉

Kokoro 找不到的词会被跳过，而且只在 stderr 上留一行 `OOV word skipped` —— 构建照常完成，于是那句话里就少了一个词。视频里看不出哪里坏了，只是那句话有点不对。

所以构建前先查一遍词典覆盖：缺词直接中止构建，把缺的词和它出现在哪句里一起打出来。

```
these words are not in the lexicon, so the synthesiser would drop them silently:
  ingress  (in ai3)
add them to the lexicon file and build again
```

## 输入从哪来

| 输入 | 来源 |
|---|---|
| 旁白与字幕 | `scripts/video/narration.json` —— 21 个场景、26 句旁白，双语，逐句 |
| 画面 | `frontend/e2e/readme-screenshots.spec.ts` 抓的真实界面截图 |
| 字体 | `assets/fonts/` 里的 OFL 字体 + `frontend/public/fonts/` 的 Geist Mono + 系统宋体 |
| 旁白声音 | Kokoro multi-lang（两支片子共用同一个模型） |
| 发音词典 | `scripts/video/lexicon-latin.txt`、`scripts/video/lexicon-zh-latin.txt` |

**画面是真的，不是示意图。** 截图是对着 fixture 集群抓的真实界面，中文版抓的是 `zh-CN` 下的界面 —— 侧边栏是中文，不是把英文界面翻译一遍。

**中文字幕用的是宋体，不是黑体。** 拉丁标题是衬线体，中文那一行也是 —— 两边一个调。脚本优先挑 `Songti.ttc`，没有就退到黑体或 PingFang。

**词典是必需的，不是可选的。** Kokoro 的自定义词典会**替换**内置词典，所以产品自己的词（Kubernetes、kubeconfig、LiteLLM、CrashLoopBackOff……）在两份词典里手工标了音。词典写的是普通 IPA，脚本在合成前会翻译成模型自己的记号（`_normalise_phonemes`）。改了旁白里的新词，记得给词典补一行 —— 少了构建会**直接失败**，并告诉你是哪个词、出现在哪句里。

**时长是量出来的，不是填出来的。** `narration.json` 里每句的 `dur` 由构建时实测的音频长度回写（`_record_durations`），所以场景计划和音轨永远一致 —— 手填一个对不上的数字，会让字幕比那句话晚到。

## 依赖

```bash
pip install pillow numpy sherpa-onnx fonttools
```

另外需要 `ffmpeg` 与 `rsvg-convert`（macOS 自带；Linux 用 `librsvg2-bin`）。

`fonttools` 是用来把 Geist Mono 的 woff2 转成 Pillow 能读的 ttf 的 —— 仓库里只存前端要用的 woff2，转换在构建时做一次，不往仓库里塞第二份字体二进制。

TTS 模型不进仓库（太大）。脚本会从 sherpa-onnx 的 release 下载到缓存目录：

- `kokoro-multi-lang-v1_1`（约 365 MB）—— **两个版本都用这一个**

两支片子共用一个模型是有原因的，不是省事：英文专用的 `kokoro-en-v0_19` 不带词典，而它的 token 表里没有 `ᵊ`，而现存的每一份英文词典都在用 `ᵊ`（一万五千多处）。词典和 token 必须来自同一个模型 —— 混着用的结果是每个带 `ᵊ` 的词都被静默跳过。multi-lang 模型把词典、token、声音配齐了。

装好依赖后先跑一次，模型会自动落到 `~/.cache/culprit-video/`（可用 `CULPRIT_VIDEO_CACHE` 改）。

## 旁白里的数字必须跟着代码走

旁白里有三处硬数字。它们不是文案，是代码里的事实，改了实现就得改旁白：

| 旁白里说的 | 代码里的出处 |
|---|---|
| 十三个只读工具 | `backend/app/interface/api/mcp/tools.py` 里的 `Tool(...)` 条目（13 个） |
| 三十八项确定性检查 | `app.domain.services.checks.registry.ALL_RULES` 的长度（38） |
| 四十一个术语解释 | `frontend/src/lib/k8sTerms.ts` 里 `EXPLAINED_TERMS` 的长度（41） |

`backend/tests/integration/test_mcp_endpoint.py::test_no_tool_name_carries_a_write_verb` 是「只读」这句话的担保：它断言每个工具名里没有写动词，且每个工具带 `readOnlyHint: True`。多一个写工具，这条测试就红。

改实现之后，先跑一遍上面那三条数一遍，数字对不上就改 `narration.json`，再重新生成片子。

## 为什么要两个版本

英文版给 GitHub 上的访客，中文版给中文用户。两者都带中英字幕，所以**在静音环境下看，任何一个版本都能看懂全部内容** —— 字幕不是翻译的附赠品，是第二份信息。

## 别做的事

- 不要手改 MP4。改了就在源码里改，然后重跑脚本。
- 不要把字幕改成和 `narration.json` 不一致的两份。
- 不要在 `--check` 失败时改基线。`--check` 失败说明输入变了，重新生成、重新提交，让 diff 说话。
