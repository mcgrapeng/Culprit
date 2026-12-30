# 介绍视频的素材与脚本

这个目录放着 README 里那两支介绍视频，以及生成它们的全部输入。

| 文件 | 是什么 |
|---|---|
| `culprit-intro.mp4` | 英文旁白版，2 分 47 秒 |
| `culprit-intro-poster.jpg` | 英文版的封面帧 |
| `culprit-intro-zh.mp4` | 中文旁白版，同一支片子换一条嗓子 |
| `culprit-intro-zh-poster.jpg` | 中文版的封面帧 |

**两支片子是同一次剪辑。** 场景、字幕、画面完全一样，只有旁白和字幕卡里两行的主次换了：英文版英文在上，中文版中文在上。

## README 里播的是哪一份

仓库里的 MP4 **不是** README 直接播的那一份。README 指向 GitHub 的**附件存储**：

| 版本 | README 里的地址 |
|---|---|
| 英文旁白 | `https://github.com/user-attachments/assets/1bfa7f89-30ad-4d43-8534-96967ced885d` |
| 中文旁白 | `https://github.com/user-attachments/assets/aa631f3b-85cb-4eb4-b756-c0f85f0878e7` |
| 60 秒短版 | `https://github.com/user-attachments/assets/ec167289-e925-4b80-aafe-7f2e3f0845d6` |

这三个地址是 `scripts/video/attachments.json` 里记着的当前值。**别手抄** —— 重新生成了片子就跑脚本，它自己上传、自己改这三个文件。

### 地址要**单独一行写**，外层套 `<div>`，不能套 `<p>`

这一条是硬要求，写错了就播不出来。

GitHub 只对**独占一行的裸地址**做服务端改写：把它换成带签名的 `private-user-images.githubusercontent.com/...` 直连，并挂上封面帧。四种写法实测下来，只有一种真的会播：

| 写法 | 渲染结果 | 加载 |
|---|---|---|
| `<div align="center">` + 独占一行的裸地址 | `<video src="private-user-images...jwt=...">` | `readyState: 4`，979×552，自带封面帧 |
| 独占一行的裸地址（不套任何标签） | `<video src="private-user-images...jwt=...">` | 同上 |
| `<p align="center">` + 独占一行的裸地址 | 普通 `<a>` 链接 | **不是视频** |
| `<video src="附件地址">` | `<video src="github.com/user-attachments/...">` | `readyState: 0`，300×200，黑框 |

两个坑各有各的坏处：

- **`<p>` 会把地址变成普通链接。** `<p>` 里的内容按段落解析，裸地址变成 autolink，GitHub 的视频转换根本轮不上。所以居中要用 `<div>`，不能用 `<p>`。
- **`<video>` 标签里的 `src` 不会被改写。** GitHub 原样保留，浏览器拿到的是一个 302 重定向 —— 实测那种写法**永远停在 `readyState: 0`**，画面卡在 300×200 的黑框，十几秒都不动。

所以 README 里长这样：

```markdown
<div align="center">

https://github.com/user-attachments/assets/1bfa7f89-30ad-4d43-8534-96967ced885d

</div>
```

**`<video>` 标签不要用。** GitHub 还会顺手把它身上的 `poster` 属性剥掉，所以想塞封面帧也塞不进去 —— 封面帧是 GitHub 自己从视频里取的。

**为什么绕这一圈。** 放在仓库里的 MP4，GitHub 用 `content-type: application/octet-stream` 送出来。这个类型**并不会**让 `<video>` 播不了 —— Chromium 播仓库里那份照样正常。真正变的是**点链接的时候**：仓库里的文件带 `Content-Disposition: attachment`，点一下就是存文件；附件存储返回的是 `video/mp4`，浏览器直接播。

实测过所有 GitHub 自己托管的位置：

| 位置 | Content type | `<video src>` 播不播 | 点链接会怎样 |
|---|---|---|---|
| `raw/HEAD/...` | `application/octet-stream` | 播 | **下载** |
| `blob/` | `text/html` | 不播 | 下载 |
| release 资产 | `application/octet-stream` | 播 | 下载 |
| GitHub Pages | 同 `raw/` | 播 | 下载 |
| jsDelivr / CDN | `application/octet-stream` | 播 | 下载 |
| Gist raw | `text/plain` | 不播 | 下载 |
| **附件存储** | **`video/mp4`** | **播** | **直接播** |

**代价是这几个 URL 原本得手工维护。** GitHub 没有公开的附件上传 API，网页上传走的是浏览器会话 + CSRF，脚本没法直接用 —— 但网页背后那个端点本身是认 token 的。`scripts/upload-video-attachments.py` 把整条链路包起来了：

```bash
python3 scripts/upload-video-attachments.py --check     # 只报告，不上传
python3 scripts/upload-video-attachments.py --lang en    # 只处理这一支
python3 scripts/upload-video-attachments.py --retire     # 合并之后再跑
```

脚本做三件事：

1. **上传**到 `uploads.github.com/user-attachments/assets`（`gh` CLI 的 `--attach` 走的就是这个端点），拿到 `https://github.com/user-attachments/assets/<uuid>`。
2. **落地**。刚上传的附件会回 404，直到 GitHub 上有个东西指向它 —— 网页上传的"描述框里留下一个链接"就是这个作用。脚本建一个正文就是该地址的 issue，等附件真的能取了，再把 issue 关掉。**关掉不影响附件**：实测过，关掉 issue #98 之后地址照样 302 到 S3、返回 `video/mp4`、字节数一致。那个 issue 只是上传时的落脚点，不是附件的依赖 —— 但**删掉**它就不行了，见下面「退场」。
3. **改地址**。把旧地址换成新的，三个文件一起改：`README.md`、`README.zh-CN.md`、`assets/video/README.md`，同时更新清单 `scripts/video/attachments.json`。

**被替换掉的旧附件要等合并之后再退场。** 上传这一步**不会**顺手把它停掉 —— 那会让 master 上的 README 在 PR 还没合并的整段时间里指向一个 404。旧地址被记进 `scripts/video/pending-retire.json`，带着当时关闭的那个 issue 编号；等改地址的 PR 合并进来，再跑 `--retire`：

```bash
python3 scripts/upload-video-attachments.py --retire
```

它只退役**没人再引用**的那些：地址还出现在任何 README 里，就说明改动还没有合并到当前检出，它会把那条留着、报告出来、退出 1。地址还活着但没人引用，才真的停掉它。

地址在 `scripts/video/attachments.json` 里。哪个文件对应哪个地址、当前地址是什么，都以它为准。

**文件没变就什么都不做。** 脚本先比对本地文件和当前地址上的字节，一致就跳过上传 —— 重复跑一次不花钱，也不会在 GitHub 上多留一份附件。

**地址对不上会自己修。** 以前手抄最容易出的错是：地址写进了 README，清单里却没记上。现在脚本发现清单里没有的地址，会去取它的字节 —— 跟某个本地视频一样就说明是同一个视频，直接把这个地址收进清单；取不到或者对不上任何视频，就报出来让人看。`--check` 也会因此失败退出 1。

**退场有两种做法，结果不一样。**

- **改掉引用**（脚本做的）：编辑承载附件的那个 issue，把正文里的地址删掉。附件随即不再对外提供 —— 实测过，编辑后十几秒到几分钟内，公开地址从 302 变成 404。**只删这一个地址**：一个 issue 可以同时放着好几条地址，比如 issue #98 里就有英文版和中文版两条 —— 整段正文替换掉会把另一支视频一起带下去。
- **删掉承载的 issue**：附件**照样还在**，而且变成了谁也清不掉的孤儿。这个区别很要紧 —— 所以脚本只关那个 issue，从不删它。

另外，**上传者自己带 token 去取**，永远拿得到 —— 哪怕附件对别人已经没了。判断附件还在不在，要用不带 token 的公开请求去看：活着是 302，死了是 404。

需要 token：`GH_TOKEN` 或 `GITHUB_TOKEN` 环境变量，或者 PATH 上有 `gh`（`gh auth token`）。token 需要能在这个仓库里建 issue 的权限。

**仓库里的 MP4 仍然保留。** 它是构建脚本的产物和基线：`--check` 靠它逐字节比对，`git clone` 之后不用连网也能拿到片子。README 里的链接现在都指向附件，但仓库里的文件还在 —— 想直接下载原始文件的人照样能从 `assets/video/` 拿。

## 生成

```bash
python3 scripts/build-intro-video.py --lang en
python3 scripts/build-intro-video.py --lang zh
```

脚本是**可复现**的：同一份输入（旁白脚本 + 截图 + 字体）渲染出同一个文件。`--check` 会重渲染一遍并逐字节比对已入库的 MP4，不一致就退出 1 —— 改了旁白或换了截图之后，用它确认要不要重新提交。

封面帧（poster）也是脚本生成的，取「发送之前」那一帧：左边是日志面板，右边是写着片段、模型和目的地的分析面板 —— 一眼能看出这东西在做什么。GitHub 会剥掉 `<video>` 上的 `poster` 属性，所以这一帧在 README 里不直接用；但它是构建脚本的产物之一，和 MP4 一起入库。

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
- **不要手抄附件地址。** 地址归 `scripts/upload-video-attachments.py` 管，它同时改三个文件和清单。手抄会漏掉其中一处 —— 而漏掉的那一处就是下次视频播不出来的那一处。
- **不要删掉承载附件的 issue。** 删了，附件就变成谁也清不掉的孤儿：它还在对外提供，而没有任何接口能收回来。脚本只**关**那个 issue。
- **不要在合并之前退役旧附件。** 旧的还活着，master 上的 README 就还能播；先退役再等 PR 合并，那段时间里 master 上点开就是 404。上传只把旧地址记进 `pending-retire.json`，退役留给合并之后的 `--retire`。
