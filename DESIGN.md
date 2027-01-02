---
name: Culprit
description: 一个会替你想事情的 Kubernetes 驾驶舱
colors:
  # —— 中性层：墨底 / 板面（216 色相，比中性灰多一层冷蓝）——
  # 这里的 HEX 是 main.css 渲染出的值（整数 HSL 无法精确命中任意 HEX，取最
  # 接近解，色差 ≤2/255，而对墨底的对比度与原目标完全一致）。
  #
  # 20 个值里 19 个与实现逐字相符；`cockpit-lamp` 曾是第 20 个例外（写的
  # #FFD9A8，实现是 33 100% 83% = #FFD8A8），已改成实现值。
  cockpit-dark: "#0B0E13"
  cockpit-card: "#151A23"
  cockpit-muted: "#222830"
  cockpit-ink: "#EEF1F6"
  cockpit-ink-dim: "#A6ADB9"
  cockpit-line: "#2B323B"
  cockpit-rail: "#10151E"
  cockpit-lamp: "#FFD8A8"
  # —— 信号层：状态色只在表达状态时出现 ——
  signal-ok: "#4ACF7B"
  signal-watch: "#F5B13D"
  signal-fault: "#EF6161"
  signal-info: "#5996F7"
  # —— 亮色主题下的同一套语义 ——
  daylight-ground: "#FAFAFA"
  daylight-panel: "#FFFFFF"
  daylight-ink: "#18181B"
  daylight-ink-dim: "#4E4E56"
  daylight-line: "#E4E4E7"
  daylight-ok: "#157E3C"
  daylight-watch: "#986206"
  daylight-fault: "#D32222"
  daylight-lamp: "#FFE7C2"
  # —— ANSI 前景色：pod 日志里自带的颜色（见 The Pod Color Rule）——
  # 亮 / 暗两套各自对 background / card / muted 三个表面过 4.5:1。
  # black / white 跟着主题翻转（终端默认前景的两端），所以它们不是固定 HEX。
  ansi-black: "{colors.cockpit-ink-dim}"
  ansi-red: "#E66565"
  ansi-green: "#2CA558"
  ansi-yellow: "#C7820A"
  ansi-blue: "#4B8DF7"
  ansi-magenta: "#D265D2"
  ansi-cyan: "#209DB6"
  ansi-white: "{colors.cockpit-ink}"
  daylight-ansi-black: "{colors.daylight-ink-dim}"
  daylight-ansi-red: "#D72323"
  daylight-ansi-green: "#217D43"
  daylight-ansi-yellow: "#8D5C07"
  daylight-ansi-blue: "#0B64F4"
  daylight-ansi-magenta: "#B635B6"
  daylight-ansi-cyan: "#18788B"
  daylight-ansi-white: "{colors.daylight-ink}"
typography:
  display:
    fontFamily: "Geist, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', sans-serif"
    fontSize: "3rem"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Geist, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', sans-serif"
    fontSize: "1.625rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Geist, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', sans-serif"
    fontSize: "0.875rem"
    fontWeight: 600
    lineHeight: 1.5
    letterSpacing: "0em"
  body:
    fontFamily: "Geist, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "0em"
  label:
    fontFamily: "Geist Mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.333
    letterSpacing: "0em"
rounded:
  sm: "6px"
  md: "8px"
  card: "12px"
spacing:
  "1": "4px"
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "5": "20px"
  "6": "24px"
  "8": "32px"
  "16": "64px"
components:
  button-primary:
    backgroundColor: "{colors.cockpit-ink}"
    textColor: "{colors.cockpit-dark}"
    rounded: "{rounded.md}"
    padding: "10px 16px"
  button-primary-hover:
    backgroundColor: "{colors.cockpit-ink-dim}"
  button-outline:
    backgroundColor: "{colors.cockpit-dark}"
    textColor: "{colors.cockpit-ink}"
    rounded: "{rounded.md}"
    padding: "8px 12px"
  chip-ok:
    backgroundColor: "{colors.cockpit-muted}"
    textColor: "{colors.signal-ok}"
    rounded: "{rounded.sm}"
    padding: "2px 8px"
  chip-watch:
    backgroundColor: "{colors.cockpit-muted}"
    textColor: "{colors.signal-watch}"
    rounded: "{rounded.sm}"
    padding: "2px 8px"
  chip-fault:
    backgroundColor: "{colors.cockpit-muted}"
    textColor: "{colors.signal-fault}"
    rounded: "{rounded.sm}"
    padding: "2px 8px"
  card:
    backgroundColor: "{colors.cockpit-card}"
    textColor: "{colors.cockpit-ink}"
    rounded: "{rounded.card}"
    padding: "20px"
  input:
    backgroundColor: "{colors.cockpit-dark}"
    textColor: "{colors.cockpit-ink}"
    rounded: "{rounded.md}"
    height: "40px"
---

# Design System: Culprit

## Overview

**Creative North Star: "机舱夜航" (The Night Cockpit)**

这个产品的主要场景是凌晨三点：一个人，一块屏，一堆正在出问题的 Pod。所以视觉系统是按「驾驶舱」而不是「控制台」建的——仪表盘不发��，但该亮的就亮；信息密度高，但每一处密度都换来了一个可扫读的判断。

机舱隐喻决定了三件事。其一，底色是石墨而非纯黑：纯黑在 OLED 上边缘发硬，216 色相的墨色（`#0B0E13`）给了眼睛一个可以停下来的面。其二，前景不是纯白：纯白在暗底上会发光，`#F5F5F5` 是灯照在仪表上的亮度，不是探照灯。其三，**颜色是信号，不是装饰**——石墨层只带一个极淡的冷色相（暗色 212–217°、亮色中性 zinc），没有任何一个表面携带「语义色相」；只有当某个东西需要被看见时，它才从石墨里亮起来：绿是就绪，琥珀是"需要人看一眼"，红是坏了。琥珀与红的分工尤其克制：琥珀表示"注意但没坏"，红表示"坏了"，两者不共用色相区间，所以扫一眼就分得清。

整个系统因此只有一种"响亮"的声音，而且它被留给了一件事：**屏幕上最该被看见的那一个**。分诊板把灯光色给第一行（现在该处理的那件事）并在它左缘贴一道光标；日志舞台把光标停在第一个 ERROR 上。其余全部让位——这不是失衡，这是刻意的：机舱里仪表和标签的亮度比是固定的，标签从来不跟仪表抢注意力。

**Key Characteristics:**
- **石墨底 + 极少量信号色**：99% 的像素不带语义色相，状态色只在表达状态时出现
- **密度优先**：表格、标签页、工具栏都按"每天用八小时"的疲劳度调校，而不是按"截图好看"
- **双语术语**：K8s 专有名词（Pod / Node / CrashLoopBackOff）保留原文，因为那是读者要拿去敲 kubectl 的词汇
- **克制的动效**：动效只在状态变化时发生（值变了、日志到了、面板开了），不做入场编排
- **明暗双主题是等价的**：暗色不是"降级模式"，on-call 才是首要场景

## Colors

整个调色板只有两个家族：石墨中性层和状态信号层。

### Primary

- **夜航墨** (`#F5F5F5` 暗色 / `#18181B` 亮色)：主色不是"品牌色"，是反色填充。亮色主题里它是近黑的按钮底，暗色主题里它反过来是亮的主按钮。同一份 `--primary` token 在两个主题里互换明暗，因为"主操作"在任何主题下都该是画面上最确定的东西。

### Neutral

- **墨底** (`#0B0E13` 暗色 / `#FAFAFA` 亮色)：页面背景。近黑但不纯黑，比原来的中性灰多一层冷蓝 —— 底与板的层级差因此读得出来。
- **板面** (`#151A23` 暗色 / `#FFFFFF` 亮色)：卡片、弹层、日志舞台。
- **石墨次级** (`#222830` 暗色 / `#F4F4F5` 亮色)：表格斑马纹、内嵌区域、芯片底。
- **石墨字** (`#EEF1F6` 暗色 / `#18181B` 亮色)：正文与标题。
- **石墨次字** (`#A6ADB9` 暗色 / `#4E4E56` 亮色)：次要文字。两边都在自己的表面上过 4.5:1。
- **石墨线** (`#2B323B` 暗色 / `#E4E4E7` 亮色)：所有边框。
- **悬停灰** (`#29313D` 暗色 / `#F4F4F5` 亮色)：`--accent`，outline 按钮 / 芯片 / 导航项的 hover 底（10 处 `hover:bg-accent`）。
- **交互态叠层** (`hsl(--foreground / 0.08)` 悬停 / `0.12` 按下)：`--state-hover-bg` / `--state-press-bg`，列表行与密集控件的 hover / focus-visible / active 底（48 + 11 + 5 处）。**不写死颜色** —— 见下面那条规则。
- **次级灰** (`#252C37` 暗色 / `#F4F4F5` 亮色)：`--secondary`，Dialog / Sheet 关闭按钮的 hover 底。**`variant="secondary"` 零调用** —— Button 组件有这个变体，全项目没有一处用它。
- **承诺色轨** (`#10151E` 暗色 / `#FFFFFF` 亮色)：侧边栏。**外壳必须有颜色，不能又一块灰** —— 导航在这里，产品的工作面在墨底上，两者一眼分得开。

**一个主题一套灰。** 暗色下 `--accent` / `--secondary` 曾经还是中性 zinc（`240 4%`），而同一屏的 `--muted` / `--card` / `--border` / `--sidebar-*` 已经是 216 冷色家族 —— 悬停时能看出那一块偏紫灰而不是偏蓝。收口后暗色的中性表面全部落在 212–217°，亮色全部是中性 zinc：两个主题各自一致，不互相混。

**The State-Layer Rule.** 交互态的底叠在**前景色**上（8% / 12%），不写死颜色降透明度。原来的 `hover:bg-muted/40` 在暗色板面上实测是 **1.06:1**、亮色板面上 **1.03:1** —— 311 行的 Pod 列表里鼠标划过，底色几乎不变。根因不是数值小，是它不相对底色：同一个 40% 落在地上、板上、内嵌区上得到三个不同的深浅（暗色 1.09 / 1.06 / 1.02），而交互态要回答的是「比它下面那一层亮多少」。换成前景色叠加后两个主题共用同一个 alpha（暗色下 `--foreground` 近白、亮色下近黑），落在哪个表面都是同一档（暗色 1.18–1.23，亮色 1.17）。`prefers-contrast: more` 抬到 14% / 20%。

### 状态信号

- **就绪绿** (`#4ACF7B` 暗色 / `#157E3C` 亮色)：Ready / Running / 成功。
- **警示琥珀** (`#F5B13D` 暗色 / `#986206` 亮色)：需要人看一眼。**注意**：它不表示"坏了"。琥珀与红的色相被刻意拉开（38° vs 0°），不撞色。
- **故障红** (`#EF6161` 暗色 / `#D32222` 亮色)：失败、被拒绝、需要行动。
- **信息蓝** (`#5996F7` 暗色 / `#0B60EA` 亮色)：中性信息，不带情绪。
- **灯光** (`#FFD8A8` 暗色 / `#FFE7C2` 亮色)：**只给「现在该处理的那一个」** —— 分诊板的第一行、日志里光标所在的那一行、以及光标本身。它不是第五个状态色：它标记的是「注意力该落在这里」，与红/琥珀/绿回答的是不同的问题。亮色下 `--lamp` 是 88% 亮度的淡桃色，而灯条本身用 `--lamp-ink`（亮色下是 warning 的深琥珀）—— 淡桃色叠在近白上只有 1.15:1，3px 的灯条同样看不见。

### Named Rules

**The Signal Rule.** 状态色只用于表达状态。一个装饰性的琥珀色边框、一块为了"有点颜色"而刷上去的底色，都会稀释信号的稀缺性——当琥珀色出现在不该出现的地方，真正的告警就不再刺眼。

**The Row Speaks First.** 列表行的底色跟着**判定**走，不跟 phase 走：坏了的行染红、起来但没就绪的行染琥珀、健康的行是平的。phase 会撒谎（CrashLoopBackOff 的 Pod phase 还是 Running），按 phase 染色的结果是真正坏掉的行没有任何标记。健康行悬停用中性色——绿色是就绪信号，拿去当悬停装饰等于把信号稀释掉。

**The Usage Is Not A Signal Rule.** 资源用量（CPU / 内存）**不是状态**，所以它不穿状态色：一条 CPU 用量条是信息蓝一族，与 `TimelineDensityStrip` 的三类事实同源。理由与 Signal Rule 一样，但更硬 —— 一个 CPU 跑满但一切正常的 Pod **不是故障**，把它染红就是报了一个不存在的告警，而真正红了的那一行会因此不再刺眼。

配套的一条：**用量条永远从 0 起**。从「最小值」起会让 0.5 核画得跟 5 核一样长，而读者要回答的问题是「它占了自己额度的多少」。

还有一条更硬的：**读不到不是 0**。metrics-server 没装时页面显示「读不到」并说明为什么，而不是画一根 0 高度的条 —— 那会让读者以为「这个 Pod 一点 CPU 都没用」。0% 是一句关于资源的**事实**，「读不到」是关于权限与部署的**事实**，两者混了就是一句假话（`metrics.unreadableHint`）。

**The One Bright Thing Rule.** 一屏里只有一个元素可以是最亮的：**「下一个」光标与它照亮的那一行**。分诊板把第一行（现在该处理的那一件事）用灯光色照亮并贴一道光标；日志舞台把光标停在当前视图第一个 ERROR 上。跳到错误（`g` / 点分布条）时其余行短暂压暗 2.6s —— 跳过去的那一下，读者要的是「这里」，不是整屏。

**The Acuity Cell Rule.** 严重度是**实心格子**，不是胶囊。一列格子扫视时读成一条色带；一列胶囊的圆角会把它打散成一颗颗糖豆。四个颜色只说四件事：立即处理（红）/ 需要看一眼（琥珀）/ 稳定（绿）/ 没有级别（灰）。格子旁边保留那个词，给需要确认的人。

**The Structured Log Rule.** 结构化日志行印的是**摘要**，不是原始载荷；而摘要是 `key=value` 的短字段。

一条 JSON 行有十几个字段，其中三四个是 UUID —— 每行都不同，读不出任何东西，却把真正有信号的 `event` / `result` / `status` 挤出视线。摘要只印**短值**（≤ 24 字符）且**不是标识符**（UUID / 长 hex）的字段，最多 6 个；其余收进 JSON 按钮（按钮上写着藏了几个字段）。**折叠的是显示，不是数据** —— 展开仍是完整的原始载荷。

两条派生规则：

- **惯例字段不印摘要**：`timestamp`（时间列已经说了，而且精确到毫秒）、`level`（左侧严重度列已经说了）。印两遍就是噪声。
- **JSON 的值是数据，不是信号** —— 展开块里**只有 key 染信息蓝**（key 是结构，读者靠它认出字段层级），值一律用前景色。这里以前是值绿 / 布尔红 / 数字琥珀：绿在这个产品里是「就绪」，于是每个 `status` 的值都在说「就绪」；红是「坏了」，于是每个 `false` 都在说「坏了」。违反 Signal Rule。

**The Field Filter Rule.** JSON 字段芯片是**取值**筛选器，不是「字段存在」筛选器。

「这个字段存在」（`"key":`）在结构化日志里是一个**死条件** —— 每行都含全部字段，筛完 500 行还是 500 行，而读者以为它筛了。所以芯片点开列出这个字段的**取值**（带计数），点一个值写进 `key=value`。`key=value` 比的是**解析后的值**而不是子串：`result=success` 不命中 `"result":"successful"`。

芯片上的数字是**值的种类数**，不是覆盖行数 —— 读者点开它是为了选一个值，而结构化日志里每个字段都覆盖全部行，那个数字永远不动。

排序按种类数：**能筛的在前**（种类数少的更具体），逐行唯一的 UUID 垫后。

高基数字段（种类数超过 24）没有值清单可列，退回「存在」语义 —— 500 个 uuid 列出来是噪声，那种字段手打更合适。

**一个字段条件对非 JSON 行不成立。** 读者写 `result=success` 是想看成功的行，而一行文字可能就是成功的 —— 只是这份日志不是 JSON。把它静默筛掉是在藏证据。

**The Trace Id Rule.** trace 是**跨行共享**的那个标识符，不是行里的第一个 UUID。

一行 JSON 里有好几个 UUID：`httpRequestId`（每请求唯一）、`requestId`、`applicationSessionId`（跨行共享）。取第一个的后果是每行颜色都不同（而颜色说的是「同一次请求」），而 trace 列表里 500 个「请求」每个 1 行。判据是频次：出现得越多次，它越是那个把行串起来的标识。

**竖条与过滤器必须用同一份 trace id** —— 不一致的话读者点了一行左缘的竖条，筛出来的却是另一批行。

**The Verdict Cell Rule.** 同一个对象的严重度格子在全局只有一种颜色：Pod 列表的行、总览的板、病历条、日志行 —— 都走 `lib/container.ts` 的判定与同一套四色。不允许某处用胶囊、另一处用圆点。

**The Phase Is Not The Verdict Rule.** 颜色跟着"这个对象现在怎么样"走，不跟着 Kubernetes 的字段值走。一个 phase 是 Running 但容器在 CrashLoopBackOff 的 Pod，必须显示成红色——phase 会撒谎，判定不会。

这条规则有更硬的一层：**判定本身也不能让位给一个快照**。`containerTone` 曾经第一行就 `if (c.ready) return 'success'`，于是 `ready` 这个 kubelet 异步上报的布尔值压过了 `reason` 这个状态机给出的结论。现在 reason 优先：state 是 `waiting` 就说明容器没在运行，`ready` 不可能比 reason 更权威。同一组事实（状态点、n/n、错误芯片、Pod 列表的判定）必须由同一个函数说出来，否则同一行里会出现两个答案。

**The Pod Color Rule.** pod 日志里自带的 ANSI 颜色是**信号，不是装饰**，而它必须跟着主题走。`utils/ansiToHtml.ts` 把 SGR 映射成八个语义类名 `text-ansi-*`，值在 `--ansi-*`，两个主题各一套。

这条规则是实测出来的：那张表以前写死成按**亮色卡片背景**标定的 Tailwind 色阶，而暗色主题是后来加的 —— 暗色日志舞台上 8 个颜色里 7 个不过 AA，默认白（码 37）只有 1.02:1，等于隐形。真实集群里 `agent-worker` 的 composer 进度点用了 621 次码 90（2.56:1）。后端**故意**保留 ANSI（`log_parser.py:27`），所以这不是理论风险。

标定方式：色相 / 饱和度固定，亮度取**能过 4.5:1 的最靠近阈值那一端**（暗色取最深、亮色取最浅），三个表面（background / card / muted）都要过 —— 实测最差的是 muted。写成变量而不是两套色阶：写死色阶意味着每加一个主题就要回来重标一次，而这次漂移正是因为没人回来。

两个推论：**black / white 不是色相**，是终端默认前景的两端，所以映射到 `--muted-foreground` / `--foreground` 跟着主题翻转（亮色下 white 比 black 暗，那是终端在浅色主题下的正常翻转）。**ANSI 背景色整体不渲染** —— 同一个 run 同时设 fg 和 bg 时（真实数据里有 `\x1b[37;44m`），任何 alpha 下 fg 落在自己的 bg 上都过不了 4.5:1（实测上限 3.98:1），而行级严重度已经有左缘那 3px 的轨在说，ANSI 的背景色块在日志面板里没有信息价值。

## Typography

**Display Font:** Geist（自托管可变字重 woff2，回退 PingFang SC / Microsoft YaHei）
**Body Font:** Geist（同上）
**Label/Mono Font:** Geist Mono（自托管可变字重）
**Wordmark Font:** DM Serif Display（自托管子集 woff2，回落 Songti SC / STSong）——**只给字标用**
**Menu Font:** Bodoni Moda（自托管子集 woff2，回落 Songti SC / STSong）——**只给侧栏菜单用**

**Character:** 界面文字由单一无衬线家族承担——这是产品界面，不是品牌页，不需要 display/body 的字体配对。中文回落 PingFang SC，而 PingFang 没有真正的 600 字重，所以 `font-synthesis: none` 关掉了合成粗体，否则中文标题会比同级的英文标题看着更重。等宽字体只给"是字面量"的场合：Pod 名、节点名、IP、容器名、重启次数——这些值在表格里要能上下对齐，而那是按 Geist Mono 的度量设计的。

**唯一的例外是字标。** 顶栏的 "Culprit" 和登录页的标题用 DM Serif Display，与 README 头图的字标同一张脸、同一字距（-0.008em）。在这之前，应用里的字标是 Geist 600 —— 于是同一个产品在 README 里是一副衬线字标、在应用里是另一副，和标志那两档是同一个毛病。

**为什么只有字标：** DM Serif Display 是 **display face，没有中文**（0 个 CJK 字形），而应用界面九成是中文（总览 / 节点 / 工作负载）。所以正文和标题换成它**没有任何可见变化**，只会把 Geist 的可变字重压成单字重、把中英混排割裂（"Pod 详情" 会变成衬线 Pod + 黑体 详情）。字标是唯一一处纯拉丁、且需要「像名字」的地方。

**第二处例外是侧栏菜单。** 菜单标签用 Bodoni Moda —— 一副 didone（高对比的粗细笔画、发丝衬线、带球形收笔的 r），正是参考实现 FreeHand 的字标那张脸。放在菜单而不是全局，理由和字标不同：**菜单是应用里唯一一个「读者最不常看、看了也最机械」的地方** —— 值班时眼睛扫的是日志，不是导航。一副 display face 放在这里既拿到了字面的性格，又不跟日志舞台抢注意力；同样的脸铺满正文只会碍事。

菜单这张脸**也**没有中文（0 个 CJK 字形），所以**中文界面整列走宋体** —— `:lang(zh) .font-menu` 那条规则。而**英文界面走 didone**（Tailwind 的 `font-menu` 默认值）。

这不是「字标那种处理」—— 字标是纯拉丁、回落一次就够了。菜单里**中英混排是常态**，而 didone 的拉丁字形和宋体的中文差得最远：同一列里「工作负载」是宋体、「Pod」是 didone，两副脸，夹在中间的那两个英文反而最扎眼。所以中文界面整列一副脸（宋体），英文界面整列一副脸（didone）。

两边都做到，缺一不可：**文案上**中文界面全译（`nav.pods` = 容器组、`nav.services` = 服务），**排版上**那条 `:lang(zh)` 规则保证即使有拉丁字漏进来（`AI 模型` 里的 AI）也不会凑出第二副脸。

**`opsz` 钉死在 11（不是留给浏览器自动算）。** Bodoni Moda 有 6–96 的光学尺寸轴。`auto` 会让浏览器按字号推算，14px 于是落到 `opsz 14` —— 那是给 14pt *展示字*切的发丝笔画，在 14 *像素*上只剩亚像素宽，暗色底上直接消失。实测 `opsz 11`（这张脸自己的正文字号）发丝才立得住。轴钉在**字体里**而不是样式里，所以要改只有一个地方，也不可能忘记 —— 闸门守的就是这个数（`MENU_OPSZ`）。`wght` 轴留着活的：菜单要 400（静置）与 600（当前项）两级，钉死一个轴不能把另一个也钉死。

参考实现 FreeHand 也是这么分的：它的界面是 `--sans`，衬线只作为输入框的**可选阅读模式**，而衬线字标在 README 头图里。

**为什么是 Geist 而不是 Inter：** Inter 是"每个 AI 生成的界面都用它"的那张脸；一个凌晨三点要被人记住的值班工具需要一点性格。Geist 是一副有棱角的新无衬线，Geist Mono 与它同源，等宽列的度量仍然对得上。

**用可变字重而不是四个静态档：** 字重是连续的（100–900），层级差可以细到 450 / 510 / 590 这种非整数档 —— 「只有 400 和 700」的界面读起来只有两级。

### Hierarchy

- **Display** (700, 3rem/48px)：**当前没有使用者**。分诊板把「最该管的一件事」的数字放在第一行，用 30px（`text-2xl md:text-3xl`）+ `tabular-nums` —— 那一行还要放判定、原因和「去看看」，48px 会把行撑成一张卡。
- **Headline** (700, 1.625rem/26px, 1.15)：页面标题（PageHeader 的 h1）与卡片主标题。
- **Title** (600, 0.875rem/14px, 1.5)：小节标题、表格列组标题。
- **Body** (400, 0.875rem/14px, 1.5)：正文、表格内容。
- **Event message** (400, 1rem/16px, 1.5)：事件原文（Events 页与 Pod 详情的事件页签，`text-lg`）。它是值班时真正要读的内容，比正文大一档。
- **Label** (500, 0.75rem/12px, mono)：元数据、时间戳、字面量标识。中文不使用 12px 以下的字号（11px 在中文上笔画粘连）。

**没有 13px 档（2026-12-12 决策 3-A）。** 实测分布曾经是 `text-xs`(12px) 205 处 / `text-sm`(13px) 89 处 / `text-base`(14px) 20 处 —— 12 / 13 / 14 相邻不到 2px，低于可觉察阈限，层级只能靠字重 + 颜色勉强区分。删掉中间档后 12 → 14 是一个看得见的台阶：元数据 12px，正文与身份 14px。`fontSize` 因此是**整体替换默认表**（不是 `extend`）：Tailwind 默认自带 `sm`（0.875rem = 14px），extend 会把它合并回来，于是 `text-sm` 与 `text-base` 又是同一个尺寸两个名字 —— 和 `borderRadius` 当年修过的反模式一模一样。

**触屏例外（`pointer: coarse`）：输入框、文本域、下拉一律 16px。** iOS Safari 对聚焦时字号 < 16px 的输入框会放大页面且失焦不还原，而上面的字阶里输入框在 12–14px —— 16px 是触屏平台下限，不是视觉改版，桌面一个像素不动。16px 装不进紧凑搜索框（h-7/h-8）时高度跟着放到 `coarse:h-9`；**不**用 `maximum-scale=1` 禁缩放（修字号，不修缩放）。

### Named Rules

**The Tabular Rule.** 所有会变的数字（重启次数、Pod 数、耗时）用 `tabular-nums`。等宽数字让"21,320 → 3,200"的变化不引起整行的重排。

**The Raw Term Rule.** K8s 专有名词按 kubectl 的拼写原样显示：`CrashLoopBackOff`、`ImagePullBackOff`、`OOMKilled`、`Running` / `Pending` / `Failed`。读者要能复制这些串去搜、去敲 kubectl，翻译会毁掉这个用途。但描述性文字（"失败"、"就绪"、"需要人看一眼"）用中文——`phase` 是 API 字段值，"就绪"是产品自己的判断。

## Layout

**容器：** `max-width: 1400px`，居中，水平 padding 1rem（`2xl` 断点起 1.5rem）。页面纵向 padding 是 1.5rem（移动）/ 2rem（`md` 起）。**Pod 详情页不套容器**（全出血）：日志要的是宽度和高度，不要上限也不要留白。

**外壳模型：** 顶栏固定高（`h-12` 桌面端，48px），内容区吃掉剩余高度。

**导航是一条 52px 的轨，默认如此。** 侧栏是「去哪里」，而值班时你几乎不换页 —— 184px 的常驻标签栏是在跟日志抢屏幕。轨态：40px 命中区、18px 图标、无文字（每个入口有 `aria-label`）；**hover 时浮出一块 184px 的面板**（`absolute`，盖在内容之上，不推挤布局），标签、徽标数字、⌘J 提示都在面板里。**没有「钉住」**：hover 已经给了标签，第二种机制做同一件事只是在轨里多一个没人点的按钮（`249fdadf` 删掉了它）；触屏走抽屉，渲染同一个带文字的侧栏。当前项 = 一枚填充药丸 + 左缘一道灯（`.lamp-edge`，与日志的「下一个」光标同一道光）。

**语言在轨里，主题不在。** 换语言是**每天**的事（中文工程师读英文界面，或者反过来，一列标签一半看得懂一半看不懂，每翻一次页面都要在脑子里翻译一遍），换主题是偶尔的事。原先语言切换器只在抽屉和设置页里，而桌面侧栏恒为轨态 —— 于是桌面用户要换语言，得先点「设置」再往下翻。设置页是配置页，语言不是配置项。轨态里那枚按钮只留一枚图标（40px 命中区），图标上标着当前这一门（中 / EN）—— 按钮本身就是状态，不用展开就知道现在读的是哪种语言。

**外壳锁在一屏，滚动的是 main。** 外壳是 `h-dvh overflow-hidden`，不是 `min-h-dvh`：后者让壳跟着内容长，于是整个**文档**滚动 —— 侧栏也跟着长（它是 `absolute inset-y-0`），底部的项被推到视口之外（实测 900px 视口下轨高 1214px，「设置」落在 y=1211，读者看不见也点不到）。`main` 自己滚（`overflow-y-auto`），侧栏恒等于视口高。

**顶栏只放「范围」：** 字标 + 集群/命名空间并成一枚两段控件（共享中缝）。偏好不在顶栏，导航不在顶栏。

**Pod 详情是 log-first 的舞台：** 页面只有两行 chrome —— **病历条**（返回 / Pod 名 h1 / 一枚严重度格子 / 判定 / 页签 / 收藏·刷新·AI）与**事实条**（重启 / 存在时间 / IP / 属主 / 容器 / Pod 级 reason）。其余全部给日志：1440×900 下日志舞台 **1372×694px（视口的 77%）**。日志舞台右缘有一条严重度分布条（点击/拖拽/方向键跳转，与滚动位置同一套像素坐标）。**AI 分析停靠在右侧**（无遮罩、非模态），打开时日志让出 360px 但仍可滚动 —— 「看着日志问问题」不是弹层。

**总览是分诊板：** 一块板回答「先看谁」。第一个动作在最上面（光标 + 灯光行 + 它的数字 + 去看看），其余动作按严重度排在下面，阶段分布收成板底一条。

**The Name-Your-Culprit Rule.** 行动行不只给「有多少」，还要给「是谁」。主位上那个 284 是**单个** Pod 的重启次数（桶里的最高值），不是 284 个 Pod —— 而这一行如果不说名字，读者第一眼就把它读成「284 个 Pod」。这一屏回答的是「先看谁」：**给了量却省了身份，等于把这个问题又推回给读者。** 真正的答案在同一页往下 300px 的「现在在跑」清单第一行，中间只隔一个折叠。

所以副行点名那个最该看的对象（`ActionSubline`），用前景色 + mono（Pod 名在列表里也是 mono）—— 它是这一行的**内容**，不是注释；注释用 `text-muted-foreground`，内容用 `text-foreground`。

点名**不说次数**：主位上那个数字就是它的次数（同一个桶的最高值），副行再说一遍「284 次重启」就是同一页出现两次 284，第二遍没有信息量。副行只补身份（谁），次数留在主位（多少）。

选谁在 `lib/podVerdict.ts` 的 `podCulpritOf`，两条：**判定轴优先**（容器坏了比重启多更该先看 —— 前者有直接原因，后者是症状，原因还得再挖一层；判定轴读后端给的 `verdict_kind`，前端不重排严重度），**同轴内按重启次数降序**，次数相同按名字（结果稳定，数组顺序不该决定谁被点名）。

副行原来只有跳转说明（「按重启次数倒序，罪魁在前」），那说的是「点了会看到什么」，占的是内容的位子。点名之后它变成废话（罪魁就在前面写着），而链接本来就带 `sort=restarts&dir=desc`，列表打开时已经是罪魁在前 —— 于是整句删掉。

**断点：** `sm: 640px` · `md: 768px` · `lg: 1024px` · `xl: 1280px`。`2xl`（1400px）**不是响应式变体** —— 源码里零处 `2xl:`，它只作为 `container` 的 `screens` 生效，即容器在 1400px 封顶。窄屏（<640px）病历条折成两行：名字那行保住身份串，页签那行保住导航。

**密度：** 表格有三档行密度（紧凑 / 标准 / 宽松），读者可以按当天的工作时长切换，而不是由产品替他决定。

## Responsive

**移动优先的降级，不是另一套设计。** 390px 的手机是明确要支持的场景（值班路上不在工位前），而密度优先是写死的取舍 —— 所以窄屏降级的是**排列**，不是信息。

### 断点行为

| 断点 | 发生什么 |
|---|---|
| `< 768px`（`isMobile`，`useMediaQuery('(max-width: 767px)')`） | 侧栏收进左侧抽屉（顶栏汉堡按钮打开，抽屉里带文字与偏好，第一个元素是「问 AI」）；Pod 表格从表格变成卡片列表；顶栏是 grid 两行（第 1 行菜单 + logo，第 2 行集群 + 命名空间）；第二个 skip link 不渲染（`#sidebar-nav` 在窄屏不存在，不留死锚点） |
| `< 640px`（`max-sm:`） | 病历条折成两行：名字那行保住身份串，页签那行保住导航。分诊板首行拆成两行：判定句独占一行（**不截断**，宁可换行也不少字），数字 + 单位 + 动作在第二行 —— 390 上那一行原来被挤成三行、支撑句截成「Sorted b…」，而截掉的恰恰是数字的含义 |
| `≥ 768px` | 侧栏是一条 52px 的轨（hover 浮出 184px 面板）；Pod 表格是表格；顶栏一行 |

### Named Rules

**The dvh Rule.** 高度用 `100dvh`，不用 `100vh`。`100vh` 在 iOS Safari 上是「地址栏收起时」的高度，于是页面比可视区域高出一截，底部状态栏（实时 / 自动跟随 / 本地时间）被推出屏幕外。`body`、Pod 列表、Pod 详情、AI 面板、外壳、登录页都走 dvh（`min-h-dvh` 由 `tailwind.config.js` 的 `minHeight` 扩展提供 —— Tailwind 3.4 的 `minHeight` 里**没有** dvh，它只在 `height` / `maxHeight` / `inset` 里）。

**The Touch-Target Rule.** 触屏（`pointer: coarse`，**不是**宽度 —— iPad ≥768px 也是触屏，而 `isMobile` 只看宽度）上，密集控件的命中区靠 `::after` 伪元素向外扩到 44×44，**视觉一个像素不动**。直接抬 `min-height` 会让日志工具栏在 390px 上从 3 行变 4 行，日志舞台少掉 ~28px。三个变体：`.touch-target`（四边）/ `.touch-target-y`（只上下，给左右紧挨着别的控件、间距为 0 的场合）/ `.touch-target-x`（上下 + 左右各 8px，给宽度只有 26–31px 的控件 —— WCAG 2.5.8 和 Apple HIG 的 44 都是**双向**的）。

伪元素**不**用在行内：外扩的盒子会计入滚动容器的溢出区域，`.log-scroll` 是 nowrap 的横向滚动区，行内每行左右各外扩 10px 会凭空多出滚动条。行内密集控件（trace 竖条、JSON 展开、截断展开、表格里的 ReasonChip）维持 24px —— 那是 WCAG 2.5.8 的下限，也是这个密度下能达到的上限。

**The No-Horizontal-Overflow Rule.** 页面本身永远不横向滚。溢出的只有明确可滚的容器：日志区（`log-scroll`，nowrap 模式下长行靠它）、Pod 表格（自己的容器里滚）、日志工具栏的容器芯片行。macOS 的 overlay 滚动条默认隐藏，所以 `scrollbar-width: thin` 之外，Pod 列表页还有一条按需出现的右侧渐变提示溢出。

**The Rail-Is-Not-Hover-Only Rule.** 轨的 hover 展开被门禁在 `(hover: hover) and (pointer: fine)` 里 —— `hover:` 在触屏上语义是错的（iOS 把点一下当成 sticky hover，点完侧栏收不回去；Android 上完全不触发）。触屏上的轨就是一条只有图标的轨：每个图标都有 `aria-label`，可点可读，只是不浮出文字。

## Elevation & Depth

**色调分层，阴影仅作响应。** 表面在静止时靠底色深浅差分层：页面底（`#0B0E13`）→ 板面（`#151A23`）→ 内嵌区（`#222830`）。阴影只在两种时刻出现：浮层离开页面平面时（弹窗、下拉、AI 侧滑面板、移动抽屉），以及元素响应交互时（悬停）。静止的卡片没有阴影——一张永远浮着的卡片会让整个界面看起来像贴纸。

### Shadow Vocabulary

- **xs** (`0 1px 2px 0 rgba(0,0,0,0.04)`)：几乎不可见，用于表头、输入框。
- **sm** (`0 2px 6px -1px rgba(0,0,0,0.05), 0 1px 3px rgba(0,0,0,0.04)`)：常规浮层（Popover、Dropdown）。
- **md** (`0 6px 16px -2px rgba(0,0,0,0.06), 0 2px 6px -2px rgba(0,0,0,0.04)`)：对话框与侧滑面板。
- **lg** (`0 12px 24px -4px rgba(0,0,0,0.08)`)：Toast。

### Named Rules

**The Flat-By-Default Rule.** 表面在静止时是平的。阴影是状态，不是装饰——它回答"这个东西离开了页面平面吗"。

## Motion & Interaction

**一句话：动效只解释状态变化、页面连续性与手势反馈。** 这个产品是每天用八小时的工具，不是落地页 —— 逐列表的入场编排、瀑布错峰、常驻循环都是噪音。但页面切换、卡片悬停、数字变化、登录页指针光斑与新事件到达都要有清晰、可感知的反馈：全站只有一条进场曲线和三个基准时长（另有两个登记在案的例外，见下）。

### Tokens

- **`--ease`** = `cubic-bezier(0.16, 1, 0.3, 1)`（expo-out）：**全站唯一的进场曲线**。悬停、按下、浮层入场都走它。
- **`--ease-exit`** = `cubic-bezier(0.32, 0.72, 0, 1)`：退场专用。进场是「到位」，退场是「撤掉」，同一条曲线会让关闭显得拖。**曾经是 `cubic-bezier(0.4, 0, 1, 1)`** —— 那条曲线 y1=0 起始斜率为 0，是 ease-in 的形状（起步慢、越走越快），与「撤掉要干脆」正好相反；而「退场比进场快」靠的是**时长**（150ms vs 200ms），不是曲线（`main.css` 的实现注释记着这次纠正）。
- **`--dur-fast`** 120ms：颜色 / 背景 / 边框。
- **`--dur-base`** 200ms：浮层、面板、值变化。
- **按下反馈：即时生效，不过渡。** `active:scale-[0.98]` 不配 transition —— 触屏上 `active` 只在手指按着的期间成立，一次点击只有 60–100ms，任何过渡（包括曾经登记过的 60ms）都只跑得完一半，读者看到的是「按下去之后才慢慢缩回去」。按下要的就是那一下即时的缩。
- **两个登记的字面值例外**：浮层**退场** 150ms（比进场 200ms 快 —— 「撤掉要干脆」的那半句；`DialogContent` / `SheetContent` 的 `data-[state=closed]:duration-150`）与 tooltip 进场 125ms（`main.css` 的 `tooltip-in`）。它们不进 token 档位：退场时长是 exit 曲线的一部分，tooltip 是一条自己的小动画 —— 但它们被点名在这里，不再是游离值。

浮层的入场 / 退场由 `tailwindcss-animate` 的 `animate-in` / `animate-out` 提供时长，而曲线被 `main.css` 的 `[class*="animate-in"]` / `[class*="animate-out"]` 接到上面两个 token 上（用属性包含匹配，因为 DOM 上的类名其实是 `data-[state=open]:animate-in` 这样的变体形式）。

### 允许的动效（实现里真的存在）

| 动效 | 用在哪 | 为什么它有信息量 |
|---|---|---|
| 数值滚动（`@number-flow/vue`）+ `number-pulse`（720ms） | 仪表盘主位数字、Pod 详情的重启次数、阶段图例 | 数字变化时原地滚动并短暂放大/提亮；首次渲染不播，值变化才播；reduced-motion 下只保留透明度提示 |
| 页面切换（`page-enter/leave`，220–280ms） | AppLayout 的 RouterView | 换页保留空间连续性；只做淡入 + 8px 位移，退场更快；reduced-motion 下只淡入淡出 |
| 卡片悬停弹簧（`motion-v` `whileHover`） | 仪表盘分诊板/卡片、Pods 列表卡、Services 表格卡 | 指针悬停时 2–3px 上浮 + 边框/阴影抬升；只在 `(hover: hover) and (pointer: fine)` 且未要求 reduced-motion 时启用 |
| 阶段条光泽（`PhaseBar` `phase-bar--pulse`） | 仪表盘阶段分布条 | 首次出现 560ms `scaleX` 增长；数据变化时 420ms 宽度过渡 + 760ms 扫光；让阶段占比变化看得见；reduced-motion 下关闭增长、过渡与扫光 |
| 新事件到达（`event-arrive`，900ms） | 事件页刷新后新增的行 | 只对刷新后新出现的 event identity 做 10px 滑入 + 暖色闪一下；首次加载不播；reduced-motion 下退化为淡入/底色变化 |
| AI 分析扫描线（`motion-v`，只走 transform） | AI 面板等待首字期间 | 请求在飞、第一个字还没到；`prefers-reduced-motion: reduce` 下不渲染 |
| 悬停图标（`@animateicons/vue`） | AI 面板标题 | 指针悬停的微反馈；系统开启 reduced-motion 时静止 |
| 标志扫描（`motion-v` `pathLength` / `pathOffset` + `scale`） | 顶栏与登录页的 `LogoMark` | 悬停时环暗下去、一道光扫完控制台一圈、方块弹一下。控制台扫了一遍，然后点了名。一次，不循环；触屏与 reduced-motion 下不挂载。 |
| 登录页交互网格（Inspira UI `InteractiveGridPattern`，MIT，已本地化） | 登录页背景 + 卡片入场 | 指针跟随的径向光斑与所在格点亮；卡片一次 520ms 淡入上浮；无常驻循环动画，reduced-motion 下只保留静态网格与淡入 |
| `animate-log-flash`（400ms） | 新到达的 ERROR 行 | SSE 推来的新错误和历史行长得一模一样，读者不知道自己错过了什么 |
| `animate-pulse` | 日志「实时」圆点、行首「最新一行」的点、AI 流式光标 | **只有三处**，全部是「此刻有数据在流动」 |
| **品牌层循环**（`glass-ambient-drift` 40s / `glass-panel-beam` 7s） | 登录页与外壳的环境光斑、面板顶边的那道光 | **登记在案的例外**（见下方「品牌层的循环」一节）——它们只出现在登录页与外壳这类「背后没有数据」的地方 |
| `animate-spin` | 刷新按钮、按钮 loading 态、LoadingState | 「正在等」 |
| **灯点亮**（`igniteLamp`，200ms `scaleY` 0→1 + 淡入） | 「下一个」光标跳到新行（`g` / `G` / 点分布条 / 点「下一个」/ 引用跳转） | 那道光是全产品唯一的签名动作，而它跳过去的时候原本是两次硬切（旧行那根瞬间消失、新行那根瞬间出现）。点亮给了它一个落下的瞬间 |
| 浮层 enter/exit | Dialog / Popover / Sheet 四个基座 | 面板出现与消失。命令面板、AI 侧滑、移动抽屉自己**没有**动画类，它们分别走 `CommandDialog` / `Sheet` / `Sheet`，动画来自基座 |

### Named Rules

**Motion libraries.** 根组件用 `motion-v` 的 `<MotionConfig reduced-motion="user">` 兜底；全局动效库采用 MIT 组合：`motion-v`（悬停弹簧 / AI 扫描线 / 标志扫描）、`@number-flow/vue`（数字滚动）、`@animateicons/vue`（悬停图标）、`thegw/liquidglass-vue`（液态玻璃卡），以及改写自 Inspira UI（MIT）的登录页交互网格。它们不改变产品边界：不做逐列表的入场编排、核心密集界面不加装饰性 WebGL。`prefers-reduced-motion` 下 Motion 的 transform/layout 动画关闭，NumberFlow 由自身开关退化为静态数字；页面切换与事件到达只保留 opacity/color 的淡入。

**标志的扫描不走 WAAPI。** `motion-v` 的 `opacity` 在 motion-dom 的 `acceleratedValues` 里，于是走 WAAPI 加速路径，而 happy-dom 21 的 WAAPI 垫片在动画结束时会抛（`onNativeFinish` 读一个已经清空的 `native.tracks`）。这不是 motion-v 的 bug，但会落到本仓库头上：顶栏与登录页都挂着 `LogoMark`，于是每个渲染它们的测试都会多一条 unhandled error。所以标志的**环变暗**走 CSS 过渡（一个 200ms 的颜色变化，不需要 WAAPI），而**扫描线**与**方块弹起**仍然走 motion——`pathLength` 与 `scale` 不在加速集里，而那里需要的是弧长归一化与关键帧数组，CSS 做不了。

**品牌层的循环（登记在案的例外）。** 两处常驻循环：`glass-ambient-drift`（40s，环境光斑缓缓漂）、`glass-panel-beam`（7s，面板顶边那道光扫过）。

**外壳的指针环境光（2027-01-01 放宽）。** `ShellPointerAmbient`：一团低饱和冷光贴着指针走（40vmax 的径向渐变，`transform` 位移 400ms，由 rAF 合批写 `--ambient-x/y`）。它**不是**常驻循环 —— 有输入才动、没输入就停；整层 `z-0`，被所有不透明数据表面盖住；只在 `(hover: hover) and (pointer: fine)` 且未要求 reduced-motion 时挂载。放宽的边界只到这一层：**数据表面背后的循环禁令不变**（见「The Glass Boundary Rule」与禁令清单）。

（`glass-ribbon-drift` 原来登记在这里，但它**没有任何 `animation` 引用** —— 彩带改成了静态的 1px 细线，keyframes 留着是纯死代码，已删。删掉的还有 `value-in` 与 `culpritGlassOptics`：前者零引用，后者是「仪表盘那张卡」的光学参数，而仪表盘早已改成显式实心底。）

它们与「不要常驻循环动效」那条禁令不矛盾，因为**它们只出现在背后没有数据的地方** —— 登录页背景、外壳背景、浮层面板的顶边。禁令的理由是「一屏几百行的时候，背后透上来一层会动的东西，等于给每行字加一层底噪」；而这三处的背后要么是登录页的渐变，要么是外壳的空底，要么是浮层自己。数据表面（表格 / 日志）背后**没有**这三样东西。

三条约束：

1. **只在品牌层出现。** 任何表格、日志行、Pod 列表的数据表面上不得有循环动效 —— 那正是禁令要防的事。
2. **周期很长（7s 起）。** 短周期的循环读成「闪烁」，长周期的读成「环境」。7s 的扫光、26s 的动线，慢到不会被注意到，但余光里能看出「这层是活的」。
3. **reduced-motion 下全部关掉**（`animation: none`）—— 已在 `main.css` 的 reduced-motion 块里逐条写明（`.glass-ambient__glow` / `.glass-ribbon` / `.glass-panel::before`）。

这条登记是 2026-12-21 补的：实现早于文档，而「文档与实现互相指控」的代价是下一个人按文档「修回归」，推翻的正是实测验证过的取舍。

**The Glass Boundary Rule.** 界面分两层表面，边界按**读字**划，不按好看划。

| 层 | 表面 | 为什么 |
|---|---|---|
| **玻璃**（控件层） | 顶栏、侧栏轨、移动抽屉、筛选器组、搜索框、工具栏、状态板（空 / 错 / 加载 / 没权限）、对话框、弹出菜单、气泡、吐司 | 这些块背后没有密集数据。玻璃让它们读起来像产品的一部分，而不是「内容还没来」 |
| **不透明**（数据层） | 所有表格（Checks / Access / Workloads / Timeline / AggregatedLogs / Services / Events / Pods）、日志面板与日志行、Pod 详情页的事件条目、每页的发现清单 | 一屏几百行的时候，背后透上来一层会动的东西，等于给每行字加一层底噪 —— 读者要穿过两层内容才读到字 |

判据是**这块表面背后有没有几百行字**，不是「这一块好不好看」。把表格改成玻璃在截图上是更好看的，而值班的人在一屏 500 行日志里多花的那点力气没人会写进 PR。

具体做法：玻璃类（`glass-toolbar` / `glass-overlay` / `glass-state` / `glass-chip` / `glass-field` / `glass-bubble`）定义在 `@layer components` 里 —— 层外的规则压过 Tailwind 工具类，`hover:bg-state-hover` 会失效，读起来就是按不动的控件。数据表面**必须自带** `bg-card` 或 `bg-background`（不靠祖先的底色，祖先随时会变）。这两条由 `frontend/src/__tests__/glassBoundary.spec.ts` 守着。

三条降级路径都不是可选项：`@supports not (backdrop-filter)` 与 `prefers-reduced-transparency: reduce` 下所有玻璃退成实心表面（玻璃就是透明度）；没有 `backdrop-filter` 的浏览器上那块底必须还在，否则字没有底。

**依赖版本下限（Dependency Floors）。** 前端依赖逐年升级，但两条下限不能退：

- **`vue >= 3.5.22`。** `reka-ui` 2.13+ 的 peer 要求。低于这个版本升级 `reka-ui` 会装不上（peer 冲突），而 `reka-ui` 是对话框 / 弹层 / 命令面板的地基 —— 卡住它等于卡住所有浮层。已升到 `^3.5.42`。
- **玻璃的降级口径。** `@thegw/liquidglass-vue` 是依赖栈里唯一的单人维护包（128★ / 周下载 ~2.3k / WebGL2）。**不把它当不可替换的地基**：`LoginView.vue` 的液态玻璃是唯一使用处，`lib/glassOptics.ts` 是它的光学参数。若哪天它停止维护或被移出依赖，那一处**退回 Tailwind 的 `backdrop-blur`**（`glass-toolbar` / `glass-overlay` 类已经是纯 CSS，不需要它），登录页的观感变化是「少一层折射」，不是「没有玻璃」。这条写在 `DESIGN.md` 里，不是靠记性。
- **虚拟滚动不引库（`@tanstack/vue-virtual` 试过，退回）。** 日志面板的虚拟滚动是自己那 52 行（`lib/logVirtual.ts`）+ 一张偏移表（`lib/logVirtualModel.ts`）。评估过换成 `@tanstack/vue-virtual`（3.14.7，`virtual-core` 3.22.5），它的 API 覆盖得住（`shouldAdjustScrollPositionOnItemSizeChange` / `scrollToIndex` / `measureElement` / `getTotalSize`），**退回来的理由是测试与成本**：项目里 6 个日志测试文件（`LogViewerModel` / `AnchorYield` / `Restore` / `Cite` 等）都在**模拟布局**（happy-dom 没有 layout，它们用 `Object.defineProperty(el, 'clientHeight', …)` 与 `getBoundingClientRect` 的 spy 造出可预测的几何），而 tanstack 的窗口由「它自己观察到的 rect / offset + 每项实测」驱动 —— 换过去等于把那批有意的布局桩改写成「喂给 tanstack 的 rect」，而这些桩守的正是「窗口外的像素由占位条代表」那句承诺。同时它也有 4 项自己的行为要覆盖我们现成的三条保护（跟随尾巴含最后一组、读者在跟随时锚点要钉住、换折行模式时全表作废）。**判定：不换。** 那条偏移表的算术是真复杂，而它已经在 `lib/logVirtualModel.ts` 里单独可测（9 条）。

- **`uplot >= 1.6.32`（仅监控面板）。** 资源用量那张图用它。**它不是地基**：`UsageChart.vue` 是唯一使用处，而那处画的是「多个类目 × 两个维度」的条形图 —— 读者要读**刻度**（0.5 核与 1.2 核的差别是一个比例，不是两个高度）。手绘给不出刻度，所以图表库在这里是真需要的，与 `TimelineDensityStrip` / `PhaseBar` / `RestartList` 拒绝图表库的理由不同：那三处画的是「一堆矩形 + 语义色」，读者要比较的是**形状**，而它们要比较的恰好是「哪个矩形更高」。若哪天 uplot 停止维护，那一处退回 SVG 条形图，代价是**轴上的刻度数字要自己算** —— 而用量面板**不能因此退化成没有刻度的矩形**：读者要的是「它占了自己额度的多少」。

**Tailwind 4 升级的条件（现在是 3，不迁）。** 三个条件全部满足才评估，缺一条都不迁：

1. `reka-ui`、`@thegw/liquidglass-vue`、`tailwindcss-animate` 都有与 Tailwind 4 兼容的版本（第三个包是 Tailwind 3 的插件，Tailwind 4 用 CSS `@plugin` 语法）；
2. `DESIGN.md` 的 token 层（`colors` / `typography` / 间距）能一一映射成 Tailwind 4 的 `@theme`，不丢任何一条 —— token 是这份文档的唯一权威；
3. 单独一批做，不塞进任何功能 PR。

**The Transform-Only Rule.** 动效主体只走 `transform` 与 `opacity`。日志行里的 trace 竖条在一屏 500 行里最多有 500 个实例，所以它每帧的代价不是一次而是五百次 —— 那根竖条的 hover 加宽走 `scale-x-150`（`transform-origin: left`，左缘钉住不动），不走 `width`。单个主位数字的 `number-pulse` 额外允许一次性、共 720ms 的 `filter: brightness` 提亮，只作用在一个元素上；页面切换与事件到达同时过渡颜色/透明度，表达的是状态变化而不是装饰。

**The Lamp-Ignites-Once Rule.** 灯的展开动画由**跳转**触发，不由**那一行存在**触发 —— 所以它是 Web Animations API（`LogViewer` 的 `igniteLamp`），不是 `.next-cursor` 上的一条 CSS `animation`。CSS 动画在每次挂载时重播，而日志行是虚拟滚动的：光标指向的那一行滚出缓冲区再滚回来就要重新挂载一次，于是每滚回来一次灯都再亮一遍 —— 那不是动效，是闪烁。首次挂载时 `focusKey` 由 `watch(groups)` 选定，那条路径不经过 `flashFocus`，所以开面板时灯是静的；与 `PhaseBar` 同一条取舍：**进场不播，数据变化才播**（`PhaseBar` 的首次增长是页面切换的一部分，单列在允许动效表里）。

**灯不做位移。** 真正的前后一致是「旧行那根滑到新行那根的位置」，而光标跳过去的同时视口在滚动飞行中，起点终点都在变，两段动画叠在一起是抖的。原地展开不依赖任何位置，谁也带不歪它。

**允许的例外（布局属性过渡）** —— 这三处过渡的是真实尺寸，而它们的语义就是尺寸变化，不是装饰：

- 侧边栏轨的展开（`w-[52px]` → 184px，`AppLayout.vue`）—— 它是一个浮出面板，宽度就是它的状态。
- 总览的阶段分布条与节点容量条（`PhaseBar.vue`、`NodesView.vue`）—— 宽度就是数据。

**The No-List-Choreography Rule.** 列表行与表格行不做逐项入场编排；页面切换和登录页卡片各保留一次轻量入场（页面 220–280ms 淡入位移，登录卡片一次 520ms 淡入上浮），让读者知道「换了一个页面 / 进入了登录页」，而不是让屏幕硬切。数据变化用状态反馈（数字脉冲、阶段条扫光、新事件到达）表达，不重新进场。日志面板的折叠行展开**没有动画**，而这是实测的结果：那里原来有一套 `.fade-fast-*`（opacity + max-height + transform），而它包的那个元素是 `class="contents"`，而 `display: contents` 不生成盒子 —— 三个声明全部无效（`max-height: 0` 下包装器高度不变、`transform` 解析成 `none`、`opacity: 0` 下子行照旧画出）。它从来没生效过，所以连同 `<Transition>` 一起删了，而不是留一套不生效的声明。

**浮层动画：`transition` 进场 + keyframes 退场（2026-12-22 最终修正）。** 早先浮层用 `tailwindcss-animate` 的 `animate-in` / `animate-out`（keyframes）。keyframes 的 `enter` 只有 `from`、`exit` 只有 `to`，另一端取 underlying 值 —— 所以浮层在**进场的头一帧**就已经是最终态（opacity 1、scale 1），动画只是从 from 播到那个终态。

后果是「打断会跳」：打开中按 Esc（200ms 窗口内），Presence 立刻卸载元素，而 exit 的 `to` 之外没有 `from`，浏览器取当前计算样式 —— 元素先跳到完全态再走退场。

**进场**走 `transition` + `@starting-style`（Chrome 117 / Firefox 129 / Safari 17.5 / iOS 17.5，实测 MDN BCD）：`@starting-style` 让全新挂载的元素从透明度 0、缩放 0.95 过渡到常态值。两条规则都已在 `main.css` 修正：

- 整个浮层动画段放在 `@layer utilities` **外面** —— 在同层里 Tailwind 自己的工具类按顺序覆盖透明度与过渡属性，动画实际不会跑。
- `@starting-style` **不限定 `[data-state='open']`** —— reka-ui 2.12 把 PopoverContent 拆成异步组件，首次挂载时状态可能还是 `closed`；加这个限定等于让首次渲染拿不到起点。

**退场走 keyframes，`from` 保持隐式。** reka 的 Presence 在关闭时读 `animationName`，`none` 就立即卸载，因此纯 transition 退场根本没机会跑。隐式 `from` 取打断时的当前计算样式，所以从进场中退出不会先跳到完全打开。

**浮层 Root 保持默认卸载语义，不设 `unmountOnHide: false`。** 曾经为了 `@starting-style` 让关闭内容常驻 DOM，实测导致 Popover 关闭后仍留着 `data-state=closed` 的元素，AIPanelDock 的外点关闭回归测试因此失败。默认卸载与首次挂载使用 `@starting-style` 才是配套的。

**遮罩与浮层内容用不同的类**（`overlay-scrim-enter/exit` vs `overlay-enter/exit`）：遮罩只淡入淡出；它是全屏的，一旦带 transform 就是整页缩放。

**The Reduced-Motion Rule.** `prefers-reduced-motion: reduce` 下做**三件事**（`main.css` 的实现）：① 过渡白名单只保留颜色与透明度（位移 / 缩放 / 变形一律去掉）；② 浮层的 `enter` / `exit` 在这个媒体查询里重定义为 opacity-only（状态反馈不消失，只去掉动的部分）；页面切换、数字脉冲、新事件到达和阶段条扫光同样有 opacity/color-only 的替代；③ `animation-iteration-count` 压到 1 —— 只压时长不压迭代次数的话，无限动画会变成一圈的空转：画面不动，CPU 照转。**曾经的方案是全局压到 0.01ms**，它把新 ERROR 行的到达闪光这类状态反馈一起砍没了（回归过一次）；「更少、更温和、不是零」才是这条规则要的。JS 侧也有对应判断：日志滚动与 ERROR 行闪烁在 reduced motion 下改走瞬时 / 静态底色。

**The Tooltip-Intent Rule.** 纯图标按钮的说明走 `components/ui/tooltip` 的 `<Tooltip>`，**不用原生 `title=`** —— 原生 title 延迟固定（约 700ms 起）、不可样式化、触屏上完全不出现，而工具栏上密集的小图标按钮恰恰都是这三种毛病。

两条派生规则：

- **同一组控件共用一个 Provider。** 首枚 400ms 延迟（鼠标掠过不该弹出一排说明），后续在 300ms 窗口内零延迟出现。**共用是瞬开成立的前提**：`isOpenDelayed` 是 Provider 的**实例级 ref**（reka-ui `TooltipProvider.js:51`），而 `TooltipRoot.onTriggerEnter` 读的正是它（`TooltipRoot.js:99`）—— 每枚 `<Tooltip>` 自带 Provider 时，9 枚按钮 = 9 个互不相干的 `isOpenDelayed`，而 `skipDelayDuration` 只在同一个 Provider 内生效。`Tooltip.vue` 因此有 `standalone` prop：默认 `true`（零散使用与直接 `mount()` 的测试能自给自足 —— reka 的 inject 无 fallback，缺 Provider 直接抛），**同一组控件传 `:standalone="false"` 并在外层包一个 `<TooltipProvider>`**（日志工具栏 9 枚、密度三档、主题三档）。

  这条曾经是反的：文档与 `Tooltip.vue` 的文件头都说「首枚延迟、后续瞬开」成立，而实现里它从未生效过 —— 直到把 Provider 提出来。

- **行内密集控件不走 Tooltip。** 日志行里的 trace 竖条、JSON 展开、截断展开在一屏 500 行里各有 500 个实例，每个 `<Tooltip>` 都要挂 Provider + Portal；它们的说明在 `aria-label` 里已经有。原生 `title` 在那里是**溢出提示**，不是控件说明 —— 与工具栏上「纯图标按钮没有可读文字」不是同一个问题。

  判据是**有没有可见文字**：有文字的元素（芯片、时间窗口、筛选器）上的 `title` 是补充说明，不是缺失的可供性；纯图标按钮上的 `title` 才是。

## Shapes

**圆角三档，组件按体量选档，不按装饰选档：** `rounded-sm` 6px（徽章、kbd、芯片的 xs 档）、`rounded-md` 8px（按钮、输入框、下拉、标签页、侧边栏导航项、芯片的 sm 档）、`rounded-card` 12px（卡片、面板、浮层）。

**一个尺寸一个名字。** `tailwind.config.js` 的 `borderRadius` 以前有六个名字、三个值（`rounded`/`md` 同为 8px，`lg`/`xl`/`2xl`/`card` 同为 12px），而源码里 57 处 `rounded-md`、37 处 `rounded-sm`、17 处裸 `rounded`、8 处 `rounded-card`、5 处 `rounded-lg` —— 写的人以为每个名字不一样，读的人要查配置才知道多大。现在只留 `sm` / `md` / `card` 三个名字（`rounded-full` 是 Tailwind 自带的药丸/圆点，不在这个体系里）。导航项属于控件，所以是 `rounded-md`（8px），不是 `rounded-card`。

**边框 1px。分隔线取 `--border`，控件边界取 `--input`。** 两者是不同性质的边界：

- **`--border`**（亮色 `#E4E4E7` / 暗色 `#2B323B`）是**分隔线**：表格行、卡片边、页头下的线。它只把内容分开，不是「这是一个可以点的东西」的唯一线索，所以 WCAG 1.4.11 的 3:1 不适用于它 —— 抬到 3:1 会让 60 处 `border-border` 把整个界面变成一张网格。
- **`--input`**（亮色 `#8A8A93` / 暗色 `#657286`）是**控件的边界**：输入框、outline 按钮、下拉、日志工具栏的分段控件。实测它们的**填充色与底色完全相同**（`bg-background` 落在 `background` 上是 1.00:1），所以这条 1px 边框是识别「这是一个控件」的唯一视觉线索 —— 1.4.11 适用于它，而它以前只有 1.15–1.49:1（等于没有边框）。现在亮色 3.11:1 / 暗色 3.04:1，刚好过线而不过头。

卡片和列表项上不使用 >1px 的彩色左边框——3px 的彩色边撞上 12px 圆角会读成"贴了根胶条"，而且它和圆角在几何上互相别扭。告警的身份由**严重度格子 + 词 + 一层极淡的暖底**承担（一个对象只说一次）。日志行的 severity 轨是例外：那一列编码的是每一行的严重度，不是一个可点的卡片。

**圆形指示点按角色选尺寸，不是都一个尺寸。** 实测有四种，各自对应一种角色：

| 尺寸 | 用在哪 | 为什么 |
|---|---|---|
| **4px** | 状态芯片**内部**的点（`StatusChip` 的 `dot`，配 12px 文字） | 芯片自己已经有底色和描边，点只是里面的一个成分；6px 放在 20px 高的芯片里会把字挤开 |
| **6px** | **状态点**：容器圆点、流状态圆点、导航轨上的告警灯点 | 默认档。在表格、事实条、状态栏里独立出现，要自己看得见 |
| **8px** | 日志「最新一行」的呼吸点 | 它是**动**的（`animate-pulse`）且叠在行左缘上，6px 在一屏 500 行里会被当成噪声 |
| **10px** | trace 列表里的 trace 色块 | 一列色块要在扫视时读成色带（和严重度格子同一个理由），4/6px 读不成带 |

**为什么不是「所有圆形指示点用同一个尺寸」。** 这句原来写的是「同一个尺寸（状态点 6px、图标 12/14/16/20px）」，而实现里一直是四种 —— 文档说「统一」而实现分档，两边互相指控。`src/__tests__/strokeWidth.spec.ts` 守描边宽度时已经点过同一个坑（「文档不能再说一句实现没有做到的话」）；这句也一样。真正的规则是**按角色**：和描边宽度那条同一个形状 —— 同一个 14px 既是 1.75 也是 2，区别在它是不是「方向/动作指示」。

**描边宽度三个值，按图标承担的角色选，不按尺寸机械分档：**

| 值 | 用在哪 | 为什么 |
|---|---|---|
| **1.75** | 常规图标（16–20px），以及**内容图标**（14px 的搜索、刷新、复制、下载…） | 默认档。14px 上它读得清 |
| **2** | **方向 / 动作指示**（12–14px 的 chevron、关闭 X、勾选、排序箭头） | 这些图标的线条就是它全部的意义，1.75 在 12px 上会读成一道痕 |
| **1.5** | **≥32px 的空态 / 错误态大图标** | 大尺寸下 1.75 显得笨重 |

实测分布（源码里 120 处）：32px 全部是 1.5（10 处）；16–20px 全部是 1.75（18 处）；14px 是 1.75 占 52、2 占 5；12px 是 2 占 20、1.75 占 12。

**所以不是按尺寸分档**：同一个 14px 既是 1.75 也是 2，区别在它是不是“方向/动作指示”。这句以前写的是「描边宽度统一 1.75」——那句话与实现不符（1.5 和 2 一直存在），而我一度把它改写成「按尺寸分三档」，**那也是错的**：实测 14px 上 1.75 是 2 的十倍。

`src/__tests__/strokeWidth.spec.ts` 守的是这两件事：不出现 1.5 / 1.75 / 2 之外的孤值（上一轮有 7 处 2.5），以及文档不再声称「统一 1.75」。

（`LogoMark` 是手绘 SVG 标志，不走 Lucide 的描边体系——它是纯色块，没有描边。标志只有**一套**：**同一套 256 单位构造**（`scripts/gen-brand-assets.py` 的 `MARK_VB` / `RING_R` / `RING_W` / `CUT_X` / `CELL`）加**同一套颜料**。环戴品牌渐变（朱红 → 品红 → 紫 → 蓝），方块是渐变起点的朱红。README 头图、lockup、头像板、favicon、应用内（顶栏 26px / 登录页 36px）——每一处都是同一个标志，只是尺寸不同。

**为什么整个界面只有标志带彩色：** Signal Rule 管的是**状态色**（就绪绿 / 警示琥珀 / 故障红 / 信息蓝），不是品牌色。标志不表达状态，它标的是「这是 Culprit」——而一个产品只有一处身份标记，彩色反而比素色更像标志。状态色一个都没被花掉：渐变的四个色相（红/品红/紫/蓝）里没有绿、没有琥珀，与状态色不撞。

渐变画在**形状自己的包围盒**上（`objectBoundingBox`），不是 256 单位 viewBox 上：路径在一个缩放过的 `<g>` 里，用户空间渐变会按组的坐标量，四段色标就落到错的位置。顶栏 26px 上四段色标仍然读得清——这是实测，不是推断。

**渐变的 id 必须每处唯一：** SVG 渐变靠 id 寻址，两个 `LogoMark` 撞了 id，第二个的 `url(#…)` 就会解析到第一个的渐变。今天顶栏和登录卡不会同时在场（`/login` 是绕过 `AppLayout` 的裸路由），所以现在撞不上 —— 但组件不该靠这个巧合活着：`useId`（Vue 3.5）给每个实例自己的 id，跨渲染稳定。

### 标志的那一个手势：扫一遍，然后点名

标志是整个产品里唯一**会动**的品牌元素。平时它是静的（每天看八小时的东西不该自己动）；悬停时它做一件事：

1. 环暗下去（暗到 0.55）；
2. 一道光沿环带**中线**跑完一整圈（900ms），从缺口的上唇回到下唇；
3. 光回到缺口时，方块弹一下（`scale` 1 → 1.26 → 1）。

控制台扫了一遍，然后点了名。**一次，不循环**（见 Motion 的「不做常驻循环动效」）。

**为什么扫描线画在环的中线上：** 环是一条 40 单位宽的带（外半径 112 到内半径 72），中线是 92。光于是**在带子里**跑，不骑到外沿上、也不掉进内圈的空白里——否则它读起来是浮在标志旁边的一根线，而不是环自己被照亮的那一段。

**扫描线的渐变用 `userSpaceOnUse`，画在与环同一段 y 上**（`MARK_CENTER ± RING_R`）：环的包围盒正好是那一段，而环自己的渐变是竖直的 `objectBoundingBox`——于是环上任意一点 y 的颜色是确定的。扫描线用同一段 y、同一套色标，那道光与它底下的环**逐点同色**。它不是「另一条彩色的线压在环上」，它就是环被照亮的那一段。环自己的渐变**不能**改成 `userSpaceOnUse`——品牌资产里的标志画在一个缩放过的 `<g>` 里，用户空间渐变会按组的坐标量，四段色标就落到错的位置。那套构造是 `scripts/gen-brand-assets.py` 的地基，不动。

**三个部件，三种做法**（因为要的东西不同）：

| 部件 | 做法 | 为什么 |
|---|---|---|
| 环变暗 | **CSS 过渡**（`opacity`） | `opacity` 在 motion-dom 的 `acceleratedValues` 里（与 `transform` / `clipPath` / `filter` 并列），于是走 WAAPI 加速路径——而 happy-dom 21 的 WAAPI 垫片在动画**结束**时抛 `TypeError: Cannot read properties of undefined (reading 'tracks')`。实测任何走加速路径的 motion 动画在 happy-dom 下都这样（`motion.div` 的 `opacity` 也崩，而 `scale` 与 `pathLength` 不崩）。它会落到每个渲染顶栏的测试头上。一个 200ms 的颜色变化不需要 WAAPI。 |
| 扫描线 | motion 的 `pathLength` / `pathOffset` | 弧长是运行时才知道的数（`getTotalLength()`），而 motion-dom 的 SVG 归一化把它变成 0–1 的比例：它把路径的 `pathLength` 属性写成 1，`pathLength` / `pathSpacing` / `pathOffset` 就都是归一化数，浏览器自己算弧长。实测写出的属性是 `pathLength="1" stroke-dasharray="0.13 1" stroke-dashoffset="…"`。 |
| 方块弹起 | motion 的 `scale` | transform-only，不触发重排、不抖周围的字（见 Transform-Only Rule）。 |

**扫描线不在 DOM 里，直到你悬停它。** 挂一个 `opacity: 0` 的元素在那儿等着，等于每天在顶栏放一条看不见的路径——而顶栏是全站每一次滚动都会经过的地方。

**触屏上永远不挂，reduced-motion 下也永远不挂：** 触屏的点按会留下一个粘住的 `:hover`，标志会自己扫一遍然后停住，而读者没要求过任何东西（与 `useLiftMotion` 同一个理由）。触屏与 reduced-motion 由 `(hover: hover) and (pointer: fine)` 与 `prefers-reduced-motion` 两个查询共同把关，两者任一不满足，扫描线连 DOM 都不进。

**扫描线走完一圈就自己摘下来**，不是等鼠标离开。读者悬停着不动，看到的是一次扫描，而不是一段停在半路的动画。

几何镜像了 `scripts/gen-brand-assets.py` 那套 256 单位构造（`frontend/src/lib/logoMotion.ts`），而 `frontend/src/__tests__/logoMotion.spec.ts` 读生成器源码照着算一遍——与 `brandMark.spec.ts` 同一个形状：生成器改了测试就红，两边不会漂。

## Components

### Buttons

- **Shape:** 圆角 `md`（8px）。高度三档：`xs` 28px / `sm` 36px / `default` 40px / `icon` 40×40 / `icon-sm` 36×36 / `icon-xs` 28×28。
- **Primary:** 反色填充（暗色下 `bg-primary` = 浅色文字底）。用于每屏至多一个主操作。
- **Hover / Focus:** 悬停变主色 90% 透明度；焦点是 2px `--ring` 环 + 2px 偏移。过渡只走颜色、背景、边框**三项**（`transition-[color,background-color,border-color]`），120ms。按下反馈不走过渡 —— 它是独立的 `scale` 属性、即时生效（见 Motion 的 Tokens）。
- **按下:** `active:scale-[0.98)`——触觉反馈，但不位移。
- **Secondary / Ghost / Outline:** outline 是描边按钮（工具栏、卡片里），ghost 无描边（图标按钮），secondary 是次级填充。

### Chips

**筛选芯片是另一回事，也有自己的组件。** `FilterChip.vue` 是**可切换的筛选按钮**（`aria-pressed`），不是状态徽章 —— 两者的语义不同：状态徽章描述事实，筛选芯片是读者按下去的条件。它跑在三个日志界面（实时面板 / 聚合日志 / 历史检索）的筛选条上，此前那三处各自把同一串 class 抄了 **15 遍**，差异只在 `gap-1` 与 `gap-1.5`、`py-0.5` 与不写、有没有 `font-medium` —— 那些不是设计决定，是抄写误差（同一个控件在两个页面上差 2px 行高）。现在两态由 `pressed` 决定，调用方只传状态与额外布局类（`max-w-[180px] truncate` 这种）。

**它不能和 `lib/chip.ts` 合并。** 那个的三种变体（soft / solid / bare）说的是「这条信息有多重」，这个的两态说的是「这个条件现在生效吗」。合起来会得到一个既有 `variant` 又有 `pressed` 的组件，而每个调用方只用到其中一半 —— 那是把两个概念压进一个 API。

**三个日志界面（实时面板 / 聚合日志 / 历史检索）的级别芯片是同一件事，用同一份规则。** 档位顺序一样（从轻到重：INFO+ → WARN+ → ERROR+），计数语义一样（「点这枚会看到几行」，不是该档位自己的行数），可见性规则也一样：

- **计数为 0 的不渲染**（它没有行可筛，摆在那里只会让人以为「可筛但没筛」）；
- **与「全部」同数的不渲染**（两枚芯片写着同一个数字却像两个状态，点了列表一动不动）；
- **选中态的那枚始终保留**（选中态从面板上消失，屏幕被筛成什么就没人说得出了）；
- **「未识别」是单独一个筛选，不是第四个档位** —— 未识别的行没有级别可比，所以它不走「≥ 某档」那套下限语义（历史检索把它送给后端的 `level=unknown`），并与档位芯片**互斥**。

这四条曾经各写在三个地方、写成了三种答案：「计数为 0」只有聚合日志那处管（另两处只比了「与全部同数」），「未识别」只有历史检索那处没有，条件还拆在 computed 与模板的 `v-show` 两处各做一半。现在它们是 `useLogSeverityCounts.ts` 里的两个函数，三个界面调同一份。

- **Style:** 芯片是一个组件系统（`lib/chip.ts`），不是各处手写的样式。四种语气（success / warning / error / neutral）× 三种变体（soft 淡底 / solid 实底 / bare 纯文字）× 两种尺寸。圆角跟着尺寸走：sm 档 8px（`rounded-md`），xs 档 6px（`rounded-sm`）——更小的芯片配更紧的圆角，否则它读成一颗糖豆而不是徽章。
- **状态:** soft 是默认；bare 保留语气色但去掉底色（用于表格里的密集行）；solid 用于需要强分隔的地方。
- **永不折行**（`whitespace-nowrap`）：状态列被挤窄时，徽章折行会读成两个标签。

### Cards / Containers

- **Corner Style:** 12px（`rounded-card`）。
- **Background:** 暗色下 `#151A23`，亮色下 `#FFFFFF`。
- **Shadow Strategy:** 无阴影（见 Elevation）。深度来自与页面底的色差。
- **Border:** 1px `--border`。
- **Internal Padding:** 表格类卡片是 `p-0`（内容自己排版，53 处）；内容型卡片 16px（`p-4`）到 20px（`p-5`）。

### Inputs / Fields

- **Style:** 1px `--input` 描边 + `--background` 底 + 8px 圆角。高度 40px（`h-10`）。
- **Focus:** 2px `--ring` 环 + 2px 偏移。
- **Error / Disabled:** 禁用态改成中性表面色（`bg-muted`），不靠降透明度——"按不了"这件事用形状说。

### Navigation

- **Style:** 一条 52px 的轨，hover 浮出 184px 面板（不推挤布局）。图标 18px，文字 14px。轨态没有文字，靠 `aria-label` 保留名字。
- **Default / Hover / Active:** 默认次字色，悬停是极淡的 `--sidebar-accent` 底，激活是一枚填充药丸（不反色 —— 夜里 3 点，一块纯黑药丸比一段文字重得多）+ 左缘一道 `.lamp-edge`。
- **Badge:** 轨态放不下数字，改成图标角上一颗 6px 琥珀点（hover 浮出时变回计数）。
- **Mobile:** 侧栏收进左侧抽屉（展开态，带文字与偏好）。抽屉里第一个元素是"问 AI"按钮——它是产品最重要的能力，不该藏在两个和弦键后面。
- **侧栏分三层，主导航 / 次要项 / 偏好:** 成熟侧栏的标准分层（shadcn-vue 的 `SidebarContent` / `SidebarSeparator` / `SidebarFooter`，Linear / Vercel 同形）。主导航是每天干活的面（总览到收藏夹）；**设置在底部那一块**，与偏好（主题 / 语言）同层 —— 它是配置，不是目的地。而它**不能同时出现在主列表里**：同一个目的地出现两次，读者会以为是两个不同的东西。
- **偏好是「标签在左、控件在右」的两行:** 主题一行，语言一行。原来的两组分段控件并排挤在一个 `h-8` 的行里 —— 抽屉 280px 减去两侧 padding 剩 256px，纸面上放得下，**实际放不下**：语言分段按钮被压掉一个选项，只剩一个孤零零的「中」字，读者不知道那是**当前语言**还是**一个待选项**。不写标签的话，三枚主题图标要靠图标猜（太阳 / 月亮 / 显示器）。
- **一列标签，一种语言，一副脸:** 中文界面全译（容器组 / 服务 / 工作负载），英文界面统一成资源名（Overview / Pods / Nodes / Services / Workloads / Ingress / Checks / Changes）。原来两边各有一种混排：中文界面夹着「Pod」「Service」，英文界面混着三种命名法（复数资源名 / 「Ingress & Storage」那种复合 / 「What changed」那种描述）——读者得先猜每个标签是「一个东西」还是「一件事」。排版上跟着语言走：`:lang(zh) .font-menu` 让中文整列走宋体，英文走 didone。`__tests__/navLanguage.spec.ts` 守着这件事。

### Login First-Run Guidance

登录页要回答**第一次来的人**的三个问题：**我该登录吗？** / **这一框填什么？** / **填不了怎么办？**

- **答案不能只待在仓库里。** DEPLOY.md 里写着这些，但读代码仓库不是读者此刻能做的事 —— 他刚拿到一个地址，浏览器里一张登录页。界面必须自己回答。
- **分两层，两类读者要的东西不同:**
  - **「你现在该做什么」**（卡片上）：当前这台部署的情况、卡住了找谁。读者要的是「我现在按哪个」。
  - **「全部登录方式」**（弹窗里）：每种方式的部署 / 集群 / 登录三段。这是给**要部署这台机器的人**看的 —— 他在自己的终端里，不在登录页上。
- **长文档进弹窗，不进登录卡片。** 六种方式摊在卡片里就是两屏纸 —— 读者要滚过它们才够得到**自己要填的那两个框**，主线被埋了。长文档进弹窗是项目自己的范式（命令面板的快捷键说明就是这么做的）：它有标题、有 Esc、有自己的滚动区，不与主线抢位置。
- **卡片上那一块不带自己的盒子。** 登录卡片本身是玻璃的，里面再套一个带边框的灰块，读起来是**框中框**。它承载的是指引不是数据 —— 一个图标、一句话、一个入口，其余靠留白分隔。
- **引导在动作之前。** 开放模式里它在「直接进入」按钮**上面**，要登录时它在用户名框**上面** —— 填完再去读说明的人，已经把一个空表单发了出去。
- **三种处境各说各的:** 不用登录（并说清「要登录怎么开」）/ 要登录且有插件 / 要登录但没插件（读者要找的是管理员，不是表单）。第三种最容易被漏 —— 它既不是「开放」也不是「有表单」。
- **「这一框填什么」由字段自己说（后端的 \`FormField.hint\`），不写在引导里。** 写死在前端会坏在两处：每加一种登录方式就要改一次文案，而漏改的那一种会给读者一句**关于他自己部署的假话**（“用你的 Teleport 账号登录”出现在一个用共享令牌的部署上）；而插件增删字段时，前端的说明就与表单对不上了。插件最清楚自己要什么凭据、那东西从哪来。
- **i18n 里那套 \`guide*\` 文案一直都在，模板里一个都没用。** 这不是「新写文案」，是「接上已有的文案」—— 写好的东西不接上，读者就当它不存在。

### Login Mode Badge

- **它只说一件事，而且只在需要鉴权时出现:** 这台部署**要凭据**。开放模式下不挂 —— 卡片里已经写着「此部署未启用登录，无需凭据即可进入」，徽标是重复信息，而第一眼看到的偏偏是那个孤零零的词。
- **不说「开放」:** 在 K8s 与安全的语境里，「开放」的第一联想是**对外开放端口** —— 而它真正说的是「本部署不要求登录」。一个安全相关的误解，代价太大。所以开放模式干脆不出现这个徽标；需要鉴权时说的是「需要登录」（不是「鉴权」—— 前者是术语，后者是读者要回答的那个问题，而徽标上只有这几个字，它得自己站得住）。
- **不滚动:** `GlassBadge` 的 fallback 层里有**四份**同样的文字副本（marquee 是为滚动的长文字准备的），靠 mask 裁出中间那一段。而它的宿主是**固定宽度** `w-16`（64px）——「需要登录」几个字加一颗点大约 60px，落在 mask 的可见区（中间 64%）里，于是**四份副本里有两份同时可见**：徽标读成「鉴权 · 鉴权」。同一个词出现两次是实打实的假事实（读者会以为那是一个复合状态）。所以宽度跟着内容走，并且只留第一份副本。
- **一句话只说一件事:** 「不能登录」时那段说明拆成三段 —— **为什么不能登录**（处境）/ **怎么改**（管理员）/ **怎么调**（脚本与 CLI）。原来是一整句，把现状、机制、配置项三件事挤在一起，而读者此刻只问一个：**我为什么在这儿登录不了？** 答案在第一句，后面两句是给两种不同的人看的 —— 混在一句话里就把那一句淹了。与开放模式那句（先说是什么，再说怎么改）是同一个形状。

### Shell Ambient Ribbons

- **彩带从顶栏下边缘开始:** 外壳的背景彩带原来从外壳顶部开始（\`top: 1.2%\`），而顶栏是 48px —— 于是彩带被顶栏盖住大半，只从它的下边缘露出 14px 里的一小截。屏幕上读成「顶栏下面挂了一道被切掉的彩虹」：装饰元素露出的那一角不是装饰，是噪点。
- **用 \`--app-header-h\` 而不是百分比:** 那个高度由 AppHeader 用 ResizeObserver 写成顶栏的**真实**高度（移动端顶栏是两行 grid，桌面是一行），所以偏移跟着顶栏走。百分比是相对外壳高度（视口高）的，而顶栏高度与视口高无关 —— 移动端顶栏 110px 时百分比就错位了。

### Login Ambient Ribbons

- **它们是路径，不是贴图。** 前两版都败在同一件事上：**形状永远不变，只有位置在动**。第一版是 22px 细线（读作渲染瑕疵），第二版是 44px 厚彩带（读作塑料管）。调厚度治不了这个病 —— 一根平移的胶囊永远是塑料管。
- **光带必须是 SVG 路径，且形状自己在动。** 现在是两条蜿蜒的 SVG 路径，用 CSS 的 `d: path()` 做关键帧插值（18s / 26s）—— 光带在起伏，不只是平移。
- **网格不能切它。** 第一版被背景的 `InteractiveGridPattern` 网格线切成一段段方块 —— 那读作「方块」，不读作「光」。现在光带画在网格**上面**（z-1），用 `mix-blend-mode: screen` 与网格相加，两层叠起来才是一道连续的光扫过网格。
- **要有光在跑。** 一段高光（`stroke-dasharray` + `stroke-dashoffset`，9s / 13s）沿着同一条路径流动。路径自己在动、光也在跑 —— 这两件事合起来才是「活」的；只有形状在动，读作「一张图在飘」。
- **三层叠出体积:** 粗辉光（blur 17）+ 主干（blur 7）+ 细芯（不模糊）。只有一层就平了。
- **品牌渐变，不用状态色:** 朱红 → 品红 → 紫 → 蓝（与标志同一套颜料）。旧版的青→紫→info→success→warning 在深底上读作一根塑料管，而且状态色当装饰违反 Signal Rule。
- **高光不用纯白:** `#f4ecff` —— 带一点紫的亮白。纯白做前景是 DESIGN.md 的禁令（designBans 会拦）。
- **浅色主题换混合模式:** 暗色下 `screen`，浅色下 `normal` + 更高不透明度。白底上 `screen` 推成白雾，`plus-lighter` 几乎不可见（加色的前提是底色暗），`multiply` 把彩色压成灰影 —— 所以浅色下直接画，让颜色自己透出来。

### Status Dot

- **Shape:** 6px 圆点，无边框。
- **语义:** 绿 = 容器就绪；琥珀 = **起来了但不提供服务**（就绪探针没过）；红 = 容器坏了（CrashLoopBackOff / ImagePullBackOff / OOMKilled 等）；灰 = 还在调度或拉镜像（正常，不是信号）。
- **琥珀不是「还在起步」:** 早期版本把每个 waiting 的容器都染成琥珀，于是琥珀同时意味着「正常，还在启动」和「需要注意」——和旁边的琥珀色行动卡撞了意思。现在琥珀专供「在跑但没就绪」：真实集群里有一个 Pod 的就绪探针挂了 62 天，phase 还是 Running，它以前是灰的，而灰在这套颜色里意味着「正常，不是信号」——一个假阴性。
- **判定优先于 phase:** 状态胶囊（`PodStatusPill`）的**色调**跟着容器的判定走，标签仍然是 phase。phase=Running 的 Pod 可能一塌糊涂——phase 只说「至少一个容器在跑」。凌晨三点扫这一列是最高频的动作，它必须承载判定。
- **健康的不出声（列表）:** Pod 列表里，**健康且在跑**的 Pod 不显示状态胶囊——290 行里 273 行都是它，每行一枚描边绿胶囊就是一面绿墙，把真正坏掉的那几个埋在几页之外。胶囊只在有话可说时出现：判定偏离健康（坏了/要人看一眼），或 phase 不是 Running（等待中、已成功同样是读者要读的事实）。判定从不下场：读不到容器状态时显示胶囊，不装作一切正常。Pod 详情页相反——那里只有一个对象，胶囊就是标题区唯一的状态元素。
- **可访问性:** 一组状态点必须带一个能说清状态的名字（`role="img"` + `aria-label`，例如 `redis: waiting (ImagePullBackOff)`）。纯靠颜色传达的状态对读屏用户等于没有。

### Acuity Cell

- **Shape:** 8×8px 实心方块，`border-radius: 2px`，无边框。旁边的词保留（`ERROR` / `WARN` / `INFO` / `[D]`）。
- **语义（只有四件事）:** 红 = 立即处理；琥珀 = 需要看一眼；绿 = 稳定；灰 = 没有级别可看（未识别 / debug / trace）。
- **为什么不是胶囊:** 一列格子扫视时读成一条色带；一列胶囊的圆角把它打散成一颗颗糖豆。未识别的行以前印一个 `?`，316 行的 `?` 列比 17 个 ERROR 还抢眼，而它说的恰恰是「这行没有级别」——现在它只是一颗暗灰格。
- **一致性:** 同一个对象在全局只有一种颜色：Pod 列表的行、总览的板、病历条、日志行，都走同一套四色与同一份判定。

### The Next Cursor

- **Shape:** 贴在行左缘的 3px 暖光（`--lamp`）+ 该行 7% 的灯光底。分布条上有同一个光标的刻度。
- **语义:** 全界面**只有一个**。它标记「现在该处理的那一个」：分诊板的第一行；日志舞台里当前视图的第一个 ERROR。
- **聚焦压暗:** 跳到错误（`g` / 点分布条）时，其余行压到 50% 持续 2.6s，然后恢复 —— 跳过去的那一下，读者要的是「这里」，不是整屏。
- **不在屏幕里也要看得见:** 光标指向的行可能在屏幕外（跟随尾部时第一个 ERROR 在很上面），所以分布条上永远有它的刻度。

### Term Explanation Chip

- **Style:** K8s 的 `reason` 芯片**本身可点**（`ReasonChip.vue`）。收录了的词点开是一张弹层：是什么 + 怎么办。没收录的词照常显示，不假装解释得了。
- **为什么不另加一个 ⓘ:** Pod 详情页的标题区只剩 111px 宽（判定芯片本身 127px），再放一个图标就没地方放标题了——而标题是读者正在读的那个标识符。让芯片自己可点，不占额外宽度。
- **解释挂在芯片上，不挂在芯片旁边:** 同一个词出现在几个地方，解释入口必须在同一个相对位置（WCAG 2.2 A 对重复出现的帮助机制的要求）。统一是「这个词的芯片」，不是「芯片旁边的图标」。
- **按钮就是芯片:** `ReasonChip` 直接用 `chipClasses` 渲染那枚按钮，不套一层 `StatusChip`。套一层的话 `class` 只能落在其中一层（落在芯片上时颜色不生效于 trigger，落在 trigger 上时又不生效于芯片），而且按钮的行盒会把芯片自己的外边距算进去，无声地多出一截宽度。
- **可访问性:** 触发器是 `<button>`，`aria-label` 带三段：这个词属于谁 · 这个词是什么 · 「点击看这个术语的含义」。**前两段不能省**——列表里几十行都可能是 `OOMKilled`，按钮名全一样的话读屏用户没法分辨是哪一条。
- **弹层里不放可点的链接:** 放进去的话弹层一打开焦点就落在那个链接上，读者按 Enter（习惯性的确认键）会直接跳走——他点芯片是为了读解释，结果解释没读到就被丢到另一个页面去了。弹层只放解释文字。
- **清单在代码里，文案在 i18n 里:** `lib/k8sTerms.ts` 只列收录了哪些词（41 个），解释的文案在 `i18n/locales/{zh-CN,en}.ts` 的 `term.explain.<Term>`。**界面语言跟着浏览器走，英文界面下弹出来的解释也必须是英文**——否则这个解释对一半的用户等于没有。有一个测试守着这个：每个词在两种语言下都必须有解释，英文文案里不许混进中文。
- **K8s 自己的大小写不统一**（`OOMKilled` / `CrashLoopBackOff`），按原样匹配、不归一化。
- **收录标准是「这个集群真的会出现什么」，不是「K8s 发了什么」。** 清单原本只有 K8s 核心 reason，于是 `FindingPod`（CloudNativePG 的 Backup 对象发的，**本集群 500 条事件里 10 条、仪表盘「最近活动」8 行里 7 行**）点不开 —— 仪表盘上最显眼的那个词恰恰是没解释的那一个。现在它收录了，而解释写的是**核对过真实事件之后**的语义（正文是「Couldn't find target pod pg-main-2」，对象是 `Backup/pg-main-daily-*`），不是猜一个听起来合理的意思。没核对过的词仍然不收 —— 猜一个解释比不解释更糟。
- **词典里只有 reason，没有 phase**——phase 由 `PodStatusPill` 显示成「运行中 Running」，本来就双语；而且 `Failed` 一词两义，作为 phase 和作为事件 reason 是两句完全不同的话，混在一起会给读者一个错的解释，而错的解释比没有解释更糟。

### Data Flow Disclosure

- **位置:** AI 面板的标题正下方、输入框之上。读者点「提问」之前就该看到内容要去哪，而不是答完才知道。
- **按配置说话:** 模型部署位置没有硬约束（内网自托管或外部 SaaS 都可能），所以这句话分三种：本机 / 内网、外部地址（**要带上地址本身**）、LiteLLM 默认路由。写死「第三方」在自托管场景下是假的，写死「都在内网」在 SaaS 场景下是危险的。
- **判定的是地址的形状，不是事实:** split-horizon DNS、跨网段的私网 IP 都是反例。所以措辞是「看起来在……」，不是断言。
- **按 provider 的类型判定，不按使用者给它起的名字:** 名字是随便写的——一个叫「本地模型」的 openai provider 照样连的是厂商 API。
- **两种模式说不同的话:** 日志分析模式发的是日志原文（敏感的那一半），提问模式发的是你的问题和集群概况。文案要区分。
- **语气:** 告知，不是警告。产品承诺是「你的集群、你的数据、你的模型」——模型是使用者自己配的，界面要告诉他它在哪，而不是替他做安全判断。
- **后端也要拦:** `extra` 是透传项，它在调用参数里最后合并，所以一个 `extra={"model": "openai/gpt-4o"}` 就能改掉目的地，让内容发到厂商那边而界面还显示着内网地址。`model` 和 `api_base` 一样是保留键。

### Query Semantics Disclosure

**The Same Language Rule.** 同一个查询在实时面板、聚合日志与历史检索里必须选中**同一批行**。这门语言的唯一权威是后端 `log_match.py` —— 前端不做「回落成文本匹配」这类宽松解释：`pod:` 只看归属字段（没有归属的行不满足，既不命中也不因此被排除的仍是 `-pod:` 的常客）、JSON 字段条件是三态 **match / miss / unknown**（非 JSON 行、读不出这个字段的行都是 unknown —— 保留，不构成排除），字段名逐段不区分大小写。曾经的 `pod:` 前端回落与 `jsonFieldMatchResult` 缺字段判 `miss` 都和聚合同一门查询给出的行集不同，同一个查询两块屏幕两个答案。

这条契约由共享 fixture `backend/tests/fixtures/log_query_parity.json` 钉住：前端 vitest 与后端 pytest 各读一遍，断言自己命中的行下标等于 `expect`，任何一侧悄悄改语义都会红。`regex` / `caseSensitive` 不在对拍范围 —— 后端这门语言没有这两个维度。

**粗筛不是判定，读者要能核对。** 级别是 Culprit 的分类器算出来的，历史日志后端只能近似（候选字段名 OR + 正文级别词 + OTel 数值区间）。所以带级别条件时后端**超取**（×4，上限 `MAX_HISTORY_LINES`）、读回来用分类器精筛、再按精筛后的位置裁页（`offset` 指精筛后的第几行），并如实返回 `level_read` / `level_dropped` —— 「读入 N 行、筛掉 M 行」是读者能当场核对的两个数。界面在 `HistorySearch.vue` 常驻显示这条说明（`<details>` 展开解释为什么两段），只在这次真的带级别条件时出现 —— 不藏在 hover 里，不只在有被筛掉的行时才说。

**图与列表口径不同，就得说出来。** 时间直方图是**整个范围**的分桶统计（后端 `/select/logsql/hits`）—— 要用分类器精确判定，就得把整个范围读回来逐行分类，那正是「廉价统计整个范围」要避免的。所以带级别条件时，直方图按后端**近似**口径统计，与列表的精确判定**可能不一致**。接口用 `level_approximate` 把这件事说出来（`level_exact` 恒为 False —— 分布不做后置精筛），界面在图旁常驻一行说明。不说的话，读者拿图上的峰与列表里的行数对账，对不上却不知道差在哪 —— 那是「数据有问题」的样子，不是「口径有差别」的样子。判定「有没有带级别条件」用**同一个函数**（`_level_terms_of`）：图上说近似、列表上说精确，说的一定是同一批条件。

**报 0 与没算，是两件事。** 后端分桶统计**数不出错误数** —— 按级别分组就得知道每个集群把级别写在哪个字段里，而级别字段名没有统一约定（很多集群只把它写在正文里）。所以那张图**一个字都不提错误数**：报「错误 0 行」不是「没有错误」，是「没算」。页面级的两张图（实时面板、聚合页）自己数当前可见的行，错误数是真的，照旧报。`TimeHistogram.errorsKnown` 记着这件事，摘要按它选词。

**芯片上的数字与筛选的范围不一定相同。** 历史检索的级别筛选是**后端条件**，在整个时间范围上做；而芯片上的数字数的是**这一页**（≤500 行）的行 —— 后端不给总数，而编一个数就是编一句关于集群的假事实。于是「全部 500」很容易被读成「整个范围就 500 行」。所以级别芯片行里常驻一句「芯片上的数字是这一页的计数；筛选在整个范围上做」，每枚芯片的 `title` 里也有一份。**两个范围都要说** —— 实时面板的芯片数是「点这枚会看到几行」（筛选在前端，那个承诺做得到）；历史检索做不到，只能把两个范围并排摆出来。

字段值芯片上的**行数**同理（「result=fail（3 行）」最容易被读成「筛出来有 3 行」），所以它的 `title` 说「这一页 3 行」。但字段芯片上的**取值种数**是另一回事（读者点开它是为了选一个值），那句话不适用于它 —— 所以那句常驻说明放在**级别芯片行内**，不放整个筛选行。

**每一行的芯片计数都要回答「点这枚会看到几行」。** 实时面板的芯片行是同一个筛选的**几个维度**，每行的计数都在**当前上下文**上数 —— 搜索条件、级别筛选与容器筛选都算进去，而每枚芯片算的是「点了它会看到的那批行」：级别芯片数的是「当前容器 + 当前搜索」里的行，容器芯片数的是「当前级别 + 当前搜索」里的行，JSON 字段芯片与取值清单数的是「当前上下文」（搜索 + 级别 + 当前容器）里的行。于是搜过之后，只在被筛掉的行里出现的字段不再列出来：那个字段没有行可筛，列着它就是一枚死控件。

**字段芯片自己也受搜索里的字段条件影响** —— 读者点了 `result=fail` 之后，`event` 芯片说的是「在 fail 的那些行里，event 有几种值」，而 `result` 芯片自己变成 1 种。那是自洽的（当前上下文里确实只剩 fail 一种），级别芯片也是同样的做法（搜索框里的 `level:` 条件会改级别芯片的数字）。要紧的是**点取值不会得到 0 行**：芯片说几种，点下去就有几种可取。

**自动补全的候选是另一回事**：它给的是**可以写什么**，不是「现在能筛什么」。读者输入 `res` 时，搜索条件已经变成 `res`，而带 `result` 字段的那两行不含 `res` —— 若候选按当前上下文算，读者打得越对候选越少（`result` 会在他打出 `res` 的那一刻消失）。所以补全看的是**整批日志**，芯片看的是当前上下文。

### Log Stream Status

- **三态，不是两态:** 绿色圆点 + 「实时」= 流开着；琥珀色「已暂停」= 读者自己按了暂停；红色圆点 + 「连接已断开」= 流断了。
- **为什么是三态:** 「已暂停」暗示读者按了暂停，而流断的时候他没按。事故时读者正是靠这行字判断「是我暂停的」还是「工具断了」——把两者混为一谈，等于让读者在错误的分支上继续排查。
- **同一块面板不能同时说两种状态:** 底部状态、正文消息、工具栏的播放/暂停图标三者必须说同一件事。

### AI Answer Scroll Follow

AI 面板那块滚动区跟随答案的尾部：答案流式长出来时，视线跟着走。

- **为什么必须跟随:** 答案是一段几十秒里不断变长的文本，常常比面板高好几倍。不滚到底就等于没读 —— 而面板原来完全没有跟随逻辑，`scrollTop` 一动不动，模型写出来的每一段都堆在折线以下。
- **断开的判据是「位置变小了」，不是「离底部多远」:** 内容长高时浏览器把 `scrollTop` 留在原处，于是离底部的距离会自己变大 —— 那是内容在长，不是读者在读历史。用距离判据，内容一长就把跟随断开，于是跟随活不过第一段。
- **读者往上滚才断开:** 越过一条阈值（32px）才断开 —— 读者在同一段话里往上翻一小段不该被拽回底部。
- **断开后给出口:** 「跳到最新」按钮（只在跟随断开时出现）。读者在读上面某一段时，内容继续长但不抢他的位置；这个按钮是回到正在写的那一段的路。
- **与日志面板的差别:** 日志面板的尾部是**新日志到达**（另一批数据），所以它有「N 条新」的计数。这里的尾部是**同一段流的增量** —— 内容一直在屏上，读者知道还有多少，只是位置被拉上去了。所以这里只有「跳到最新」，没有计数。
- **还回来的上一条答案不跟随:** 一打开就滚到它的末尾，那行「这是上一次提问的答案」反而被顶到屏幕外去了。

### Phase Bar
- **Style:** 总览页的 Pod 阶段分布条。分段的填充色是状态色，轨道是 `--muted`。
- **可访问性:** 每个分段的颜色必须有非颜色的区分（数字标签），不能只靠色块。

## Do's and Don'ts

### Do:

- **Do** 用语义 token（`--error`、`--warning`、`--muted-foreground`），不要写死颜色值。
- **Do** 让状态色出现在"这个对象怎么样"的场合，且**只**出现在那里。
- **Do** 用 `tabular-nums` 渲染会变的数字。
- **Do** 用 `lib/chip.ts` 的芯片，不要手写状态徽章——五个调用点各写一遍时，radius、padding、描边和边框色都漂过。
- **Do** 用 `lib/container.ts` 判定容器状态，不要在组件里另写一套 `reason` 判断。
- **Do** 让显示 phase 的地方，**色调**跟着判定走（`PodStatusPill` 的 `toneOverride`）。phase 只当标签。
- **Do** 让列表里的健康项保持沉默：状态胶囊只在有话可说时出现（`podNeedsStatusChip`），别让常态把自己的信号稀释掉。
- **Do** 让每个交互元素都有 hover / focus-visible / active / disabled 四态，键盘焦点必须可见（2px `--ring` 环）。
- **Do** 在中文界面里把 K8s 字段值（`CrashLoopBackOff`、`Running`）按原文显示，把自己的判断（"失败"、"就绪"）用中文。
- **Do** 让可访问性状态和视觉状态一致：颜色变了，读屏读到的事实也得变。
- **Do** 用 `text-wrap: balance` 处理标题，用 `tabular-nums` 处理数字。
- **Do** 让 K8s 术语在出现的地方可点开看解释（`ReasonChip`），解释给两句话：是什么、怎么办。
- **Do** 给同一页里同词的多个入口不同的无障碍名称——带上那个词属于谁（容器名、Pod 名、事件的对象）。
- **Do** 在把内容发给模型之前说清发去了哪里，并按当前配置动态说（`modelEndpoint`）。

### Don't:

- **Don't** 让点不动的控件占位。计数为 0 的筛选项（"ERROR+ 0"）不渲染：它没有行可筛，摆在那里只会让人以为"可筛但没筛"。**没有错误行这件事，日志正文里本来就看得见。**
- **Don't** 在卡片、列表项上用 >1px 的彩色左边框（`border-l-[3px]`）。它撞圆角、读成胶条，并且稀释真正的告警信号。告警身份交给严重度格子 + 词 + 背景色。（日志行的 severity 轨是另一回事：它编码的是每一行的严重度，靠 3px 的粗细和颜色一起说，且行不是圆角卡片。）
- **Don't** 给同一件事两个严重度指示器（图标 + 胶囊、圆点 + 胶囊）。一个对象一枚格子 + 一个词。
- **Don't** 用 `opacity` 做文字层级。透明度会把对比度一起拉下去——曾经 `opacity-60` 的"×4 次"在暗色下只有 3.2:1，低于 AA 的 4.5:1。层级用颜色深浅表达。（整块容器在刷新时降透明度是另一回事：那是"这份数据是旧的"的提示，不是文字层级。）
- **Don't** 用状态色做装饰。琥珀色出现在不该出现的地方，真正的告警就不刺眼了。
- **Don't** 把"读不到"渲染成"没有"。节点列表被访问控制裁掉时，界面必须说"没有权限"，不能说"这个集群尚未注册任何 Node"——后者是关于集群的假事实。同一条规则适用于 Pod 列表、事件页、日志面板和 AI 面板：403 有它自己的样子（`PermissionDenied`），副标题不说「0 个」，也不给「重试」按钮——重试不会授予权限。
- **Don't** 给权限类错误配"重试"按钮。重试不会授予权限。
- **Don't** 让同一块面板同时说两种状态。日志流断了的时候，底部不能还写着"实时"；也不能写"已暂停"——"暂停"是读者自己按的，而这里是他没按但流断了。三种状态（实时 / 已暂停 / 连接已断开）要分得清。**同一个「答案可能不全」的事实也要说**：流被代理掐断（`truncated`）与读者自己按了「停止」（`stoppedWithPartialAnswer`）都是半截答案，两种都要给一句 `role="status"` 的边界声明 —— 「不是故障」不等于「不用说」。
- **Don't** 让标题层级跳级（h1 直接到 h3）。页面标题是 h1，下一级内容是 h2，列表项的名字不是标题。**嵌套的面板要把自己的内容降一级**：AI 面板的标题是 reka `DialogTitle`（`as` 默认 `h2`），面板小节是 h3，而答案正文在「答案」那个小节**里面** —— 它必须比 h3 更深（`MarkdownAnswer` 映射 h4 / h5），否则模型写的章节标题与面板小节同级，读屏用户按标题导航时分不清哪个是面板的、哪个是答案里的。层级链是 h1（Pod 名）→ h2（面板标题）→ h3（面板小节）→ h4/h5（答案正文），由 `src/__tests__/headingLevels.spec.ts` 守着。
- **Don't** 给纯黑（`#000`）或纯白（`#fff`）做表面与前景：纯黑在 OLED 上边缘发硬，纯白在暗底上会发光。
- **Don't** 做入场编排动画。产品是每天用八小时的工具，动效只该在状态变化时发生。
- **Don't** 把一个 `reason` 塞进灰色正文里。故障原因要成为一枚芯片。
- **Don't** 用 `role="tab"` 描述一个不是标签页的控件。三个过滤按钮挂着 `role="tab"` 而页面里没有 `role="tabpanel"`，读屏于是承诺了不存在的方向键导航。过滤按钮用 `aria-pressed`。
- **Don't** 让一排链接念起来一模一样。列表里三个"查看详情"，读屏用户不知道各自指向谁——每个链接要带上目标的名字。
- **Don't** 让帮助面板教不存在的操作。快捷键面板是这个产品唯一的帮助界面，它列的键必须真的能按：只在日志面板内生效的键要分组标注。
- **Don't** 界面上只留一个英文术语串就完事。主要用户是 SRE，但只读账号会分发给不熟 K8s 的同事——他们看到的 `CrashLoopBackOff` 需要一句解释。
- **Don't** 把数据流向写死成「第三方」或「都在内网」。模型是使用者自己配的，界面按当前配置说他自己的话。
- **Don't** 在解释弹层里放可点的链接。弹层一打开焦点就落在那个链接上，读者按 Enter（习惯性的确认键）就被弹到别的页面去了——他点芯片是为了读解释。
- **Don't** 按使用者给 provider 起的名字判断模型在哪儿。名字是随便写的：一个叫「本地模型」的 openai provider 照样连的是厂商 API。

## Anti-Patterns (Banned)

**这一节是禁令清单，不是审美偏好。** 每一条都对应一个具体的失败方式，而下面标「实测零命中」的都是在 `frontend/src` 里扫过一遍确认不存在的。

### 视觉

- **不要 emoji。** 实测零命中。唯一的例外是日志内容里 pod 自己吐出来的（`ansiToHtml` 只处理 SGR，emoji 属于原文字符）。
- **不要 Inter。** 实测零命中。Geist + Geist Mono 自托管（`main.css` 的 `@font-face`）。
- **不要通用衬线体**（Times New Roman / Georgia / Garamond / Palatino）。实测零命中 —— 产品界面里衬线体一律不要。**例外有两处，都是品牌自己的脸**：DM Serif Display（字标专用，见 Typography）与 Bodoni Moda（侧栏菜单专用，见 Typography）—— 它们不在这个名单里；名单上的是「随手挑一副系统衬线」——那是没想过的字体，不是品牌。
- **不要纯黑（`#000`）或纯白（`#fff`）做表面与前景。** 实测零命中。纯黑在 OLED 上边缘发硬，纯白在暗底上会发光。
- **不要霓虹 / 外发光阴影。** 实测零命中。唯一的发光是 `--lamp-glow`（暗色下 `0 0 10px hsl(var(--lamp) / 0.55)`），而它是「下一个」光标的一部分 —— 它不是装饰，它**就是**那个光标。
- **不要渐变文字。** 实测零命中。`PodListView.vue` 里那一条 `bg-gradient-to-l` 是表格横向溢出的渐隐提示，不是文字。
- **不要自定义鼠标光标。** 实测零命中。
- **不要 >1px 的彩色左边框做卡片装饰**（`border-l-[3px]`）。它撞圆角、读成胶条，并稀释真正的告警信号。日志行的 severity 轨是例外：它编码每一行的严重度，行不是圆角卡片。
- **不要用 `opacity` 做文字层级。** 透明度会把对比度一起拉下去。层级用颜色深浅。

### 布局

- **不要三列等宽卡片做卖点展示。** 收藏夹的 `lg:grid-cols-3` 是**数据列表的响应式网格**（卡片数量由收藏数决定，1–2 个时是一列 / 两列），不是「三个特性」那种套路 —— 这是有意识的例外。
- **不要重叠元素。** 每个元素占自己的空间；没有绝对定位堆叠。
- **不要居中 hero。** 这个产品没有 hero —— 首屏是分诊板，一块回答「先看谁」的板。
- **不要 flexbox 百分比计算。** `calc()` 全项目 18 处，**没有一处是百分比口算布局**：token 定义与顶栏偏移（`--app-header-h` / `--app-chrome-h`）、四处 `100dvh` 减外壳高度（AI 面板、Pod 详情、Pod 列表、登录页 —— 那是 dvh Rule 的实现）、一处日志行缩进参考线的 `background-image`（`1.2em`，用 em 所以跟字号缩放）、以及 `--hit-slop` 的居中扩边 `(44px - 100%) / 2`。
- **不要 `h-screen` / `100vh`。** 用 `100dvh`（见 Responsive 的 dvh Rule）。
- **不要在移动端横向溢出。** 见 Responsive 的 No-Horizontal-Overflow Rule。

### 文案

- **不要 AI 套话**（Elevate / Seamless / Unleash / Next-Gen / 无缝 / 赋能 / 下一代）。实测零命中。
- **不要通用占位名**（John Doe / Acme / Nexus）。实测零命中。表单里的 `gpt-4o-mini` / `sk-...` / `https://api.openai.com/v1` 是**真实格式示例**，不是占位名。
- **不要假圆整数字**（99.99% / 50%）。实测零命中。界面上的数字全部来自真实集群。
- **不要填充 UI 文案**（Scroll to explore / Swipe down / 向下滚动 / 滚动箭头）。实测零命中。
- **不要坏图链接。** 实测零命中 —— 界面里没有 `<img>`，唯一的图形是手绘 SVG 的 `LogoMark` 与 Lucide 图标。

### 行为

- **不要入场编排动画**（见 Motion 的 No-Entrance-Choreography Rule）。
- **不要常驻循环动效**，除了三处真正表示「此刻有数据在流动」的 `animate-pulse`（见 Motion 的允许动效表），以及**登记在案的品牌层循环**（登录页与外壳的背景彩带与光斑，见 Motion 的「品牌层的循环」一节）—— 后者只在背后没有数据的地方出现。
- **品牌层的指针环境光可以跟指针走，但不循环、不落在数据表面。** `ShellPointerAmbient` 是这条的唯一实现（2027-01-01 放宽）：`z-0`、`(hover: hover) and (pointer: fine)`、reduced-motion 下不挂载。新的品牌层动效要按同一张约束表登记，不能只凭「在登录页」就加。
- **不要给权限类错误配「重试」。** 重试不会授予权限。
- **不要把「读不到」渲染成「没有」。**
- **不要让点不动的控件占位。** 计数为 0 的筛选项不渲染。
- **不要让同一块面板同时说两种状态。**

---

本文件记的是**当前实现**（它现在长什么样）。方向决策（这个界面为什么往这个方向走）不进版本库——`docs/` 整个被 `.gitignore` 排除，克隆下来的仓库里没有那些文件，所以这里不指向它们。

当实现漂移时，先改实现，再回来更新这份文件——不要反过来用文档去覆盖已经验证过的实现。而文档里每一个能算的数（术语数、覆盖率闸门、门禁页数、权限码数）都有测试对着代码核，漂了 CI 会红。
