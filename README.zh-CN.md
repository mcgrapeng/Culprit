<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme-header-dark.svg">
    <img src="assets/readme-header-light.svg" alt="Culprit —— 指名道姓。" width="640">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/mcgrapeng/Culprit/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/mcgrapeng/Culprit?style=for-the-badge&labelColor=0B0E13&color=E5482C"></a>
  <a href="https://github.com/mcgrapeng/Culprit/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/mcgrapeng/Culprit/ci.yml?branch=master&style=for-the-badge&labelColor=0B0E13&color=2EA043"></a>
  <a href=".github/workflows/ci.yml"><img alt="Python 3.13+" src="https://img.shields.io/badge/python-3.13%2B-3A78FF?style=for-the-badge&logo=python&logoColor=white&labelColor=0B0E13"></a>
  <a href="frontend/package.json"><img alt="Node 22" src="https://img.shields.io/badge/node-22-5FA04E?style=for-the-badge&logo=nodedotjs&logoColor=white&labelColor=0B0E13"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/mcgrapeng/Culprit?style=for-the-badge&labelColor=0B0E13&color=0E9FD8"></a>
</p>

<p align="center"><a href="README.md">English</a> · <b>简体中文</b></p>

# Culprit

**一个自托管的 Kubernetes 控制台：指名道姓，并告诉你为什么。**

<div align="center">

https://github.com/user-attachments/assets/aa631f3b-85cb-4eb4-b756-c0f85f0878e7

</div>

<sub>▶ **[看 2 分 47 秒介绍视频（中文旁白）](https://github.com/user-attachments/assets/aa631f3b-85cb-4eb4-b756-c0f85f0878e7)** —— 中文旁白，屏幕上有中英双语字幕。覆盖整个产品：判定层、实时日志与查询语法、历史检索、聚合日志、38 条确定性检查、变更时间线、证据包、AI 模型与发送内容、只读 MCP 端点、登录、会话、双语、可访问性与架构。**[英文旁白版](https://github.com/user-attachments/assets/1bfa7f89-30ad-4d43-8534-96967ced885d)**是同一份片子，换成英文旁白。 [60 秒演示视频](https://github.com/user-attachments/assets/ec167289-e925-4b80-aafe-7f2e3f0845d6)保留为短版。</sub>

`kubectl` 告诉你正在发生什么，仪表盘告诉你它在哪里。Culprit 负责找出是哪个 Pod 出的问题、它坏在哪里，并把支撑这个结论的日志行摆出来。

它跑在你自己的机器上，读的是 `kubectl` 已经在用的那份 kubeconfig：集群里不部署任何组件，本机也不用装桌面客户端。它只读：不重启、不扩缩容、不删除。没有 SaaS、没有账号、没有遥测。

[安装](#安装) · [快速开始](#快速开始) · [界面](#界面) · [它要解决的问题](#它要解决的问题) · [AI](#ai-端到端) · [横向对比](#横向对比) · [安全](#安全) · [部署](DEPLOY.md) · [MCP](MCP.md) · [参与贡献](CONTRIBUTING.md)

> **日志分析会把日志文本发给你配置的模型**，而那个端点可能是公网 API。发送之前，面板会写明模型和端点；服务端会先把疑似凭据替换成 `***`。没有配置模型时，Culprit 就是一个普通的只读控制台。

<p align="center">
  <img src="assets/screenshots/diagnosis-dark.jpeg" width="100%" alt="暗色主题的 Pod 详情页。左侧是日志查看器，带严重度芯片、JSON 字段筛选和 8 行日志；右侧是 AI 日志分析面板，一份根因分析引用了 L3、L4、L5 三行，并给出修复建议。">
</p>

## 动态

- **[未发布]** 三个日志界面现在对级别芯片的意思达成一致：顺序一样（从轻到重）、计数一样（「点这枚会看到几行」）、出现规则也一样 —— 没有行可筛的芯片不渲染，与「全部」写着同一个数字的芯片也不渲染。历史检索还补上了另两个界面早就有的**「未识别」**芯片：级别认不出来的行是单独一个筛选，不是第四个档位，后端为此认 `level=unknown`。
- **[未发布]** 历史检索现在有了另外两个日志界面已有的三件读法辅助：时间直方图、模式聚类（跳转 / 只看这一类 / 排除这一类）、查询框自动补全。直方图由后端按时间桶统计**整个范围**（`/logs/history/hits`），所以即使尖峰落在你还没翻到的那一页也会出现；模式聚类仍然只覆盖后端返回的那一页，页面上写明两者的区别。带级别条件时，直方图按后端的**近似**口径统计级别 —— 整个范围的分桶计数没法逐行精筛 —— 所以图旁边写明这一点：下面的列表是精确判定，两者的口径可能不同。这张图也**不报错误数**：后端分桶计数不知道级别写在哪个字段里（很多集群只把它写在正文里），报「错误 0 行」是说谎 —— 那不是「没有错误」，是「没算」。页面级的两张图自己数当前可见的行，照旧报错误数。
- **[未发布]** 回答「谁最忙」的那些页面现在用数字回答：总览页从 Kubernetes 的 `metrics.k8s.io` 画出各节点的用量图，节点卡片与 Pod 详情页显示各自此刻的 CPU 与内存 —— 各自对着自己的限额。指标 API 读不到时（没装 metrics-server、没有权限），页面写明**读不到**，而不是画一张空图：用量为 0 与读不到用量是两件事。
- **[未发布]** 三个日志界面现在共用同一套芯片与同一组键盘：级别 / 容器 / Pod / 字段筛选收成一个 `FilterChip` 组件，而不是十五份手写同一串 class；历史检索也会高亮查询词，并像实时面板与聚合页那样响应 `/`、`n`/`N`、`j`/`k`。聚合日志页可以导出、复制屏幕上的内容。
- **[未发布]** 三个日志界面现在都能回答「这个工作负载在反复说什么」：实时面板补上了**模式聚类** —— 把当前可见的行压成十几条模板，每条带次数、错误数与样例，一次点击跳到这一类的第一行、只看这一类、或排除这一类。它读的是**屏幕上那些行**（筛选之后），与直方图同一个口径。
- **[未发布]** 日志面板的虚拟滚动收成**一份可单独测的模型**：高度记账（每组的实测值、按种类的估算、前缀和偏移表）与严重度分布条的刻度、指针处理，从 5000 行的组件里挪进了三个纯模块（`lib/logVirtualModel.ts`、`lib/logSeverityStrip.ts`、`lib/logSeverityStripInteraction.ts`）—— 那三条此前只有注释在守的保护（6px 滞回阈值，免得手指碰到 24px 宽的分布条就把上万行瞬移走；多指按 `pointerId` 认主；`pointercancel` 不算点击）现在各自有测试。评估过 `@tanstack/vue-virtual` 并**放弃**：六个日志测试文件靠桩出布局来驱动面板，换引擎等于把这些桩改写成喂 rect，同时还得把已经有的跟随尾巴与锚点保护重新表达一遍。
- **[未发布]** 变更时间线现在画出**时间密度**：一条手绘的密度条显示哪一段时间挤，事件、发布、容器启动分色 —— 列表告诉你「发生了什么」，密度条告诉你「什么时候堆起来了」。
- **[未发布]** AI 回答里的 Markdown **表格**渲染成真正的表格——表头、列对齐、单元格里的行内格式都在，仍然由节点树建元素，整条路径没有 `v-html`。
- **[未发布]** 历史检索的筛选挪到了**服务端**：级别芯片、JSON 字段芯片、正则与大小写都是后端执行的条件，导出当前页时归属不丢（哪一行是哪个副本打的）。
- **[未发布]** 同一个查询，同一个答案：实时面板、聚合日志页与历史检索现在选中同一批行（`pod:` 不再回落成文本匹配，缺字段的 JSON 行判 `unknown` 而不是排除），由一份前后端共享的对拍 fixture 守着。级别条件由 Culprit 的分类器精确判定，页面上写明读入多少行、筛掉多少行。
- **[未发布]** 聚合日志页的筛选挪到了**服务端**：你输入的查询由后端用与日志面板同一门查询语法执行，屏幕上那个数字是「符合条件且读到的行数」。
- **[未发布]** 单 Pod 的日志面板现在把时间窗的**上界**也告诉模型：窗口是闭合的（`since` + `until`）时，模型会知道证据到哪里为止，而不只是知道从哪里开始 —— 一个几小时前就结束掉的窗口，不再被读成一直延续到此刻的窗口。
- **[未发布]** AI 能自己取证：给出查询条件与时间窗，后端自己去集群读——可以跨 Pod——并如实告诉模型「找过什么、找到多少、什么读不到」。
- **[未发布]** 历史检索接上了查询语法、分页和窗口上限（收窄时会说清是从哪里收窄的）；AI 新增证据预算、粘贴片段分析，以及日志面板里按 trace 提问的入口。
- **[未发布]** 登录前置检查改成一张清单，并且能自动补好它有权补的项；所有已配置的登录方式（含 JumpServer）在登录页并列可选。
- **[未发布]** 实时面板的 JSON 字段芯片现在数的是**读者眼前那些行**：字段芯片与取值清单都按当前上下文算 —— 搜索、级别筛选与选中的容器 —— 与旁边的级别、容器芯片同一套。于是只出现在被搜索筛掉的行里的字段不再列出来（那样就没有行可筛了），清单里的取值也不再承诺搜索已经拿走的行。自动补全的候选**故意**仍然来自整批缓冲：候选列表跟着读者打字正确而缩小，对读者毫无帮助。
- **[未发布]** 历史检索的级别芯片现在说清**它的数字数的是哪些行**：筛选在服务端、覆盖整个时间范围，而芯片上的数字数的是屏幕上这一页 —— 于是「全部 500」不再被读成「整个范围就 500 行」。这句话把两个范围都点明，放在级别芯片那一行里（不放整个筛选行 —— 字段芯片上的数字是「值的种类数」），每枚芯片的悬停提示里也有一份；字段值芯片也点明页内范围（「result=fail（这一页 3 行）」）。
- **[2026.12.21]** v3.3.2 让徽标动起来，把登录指引收进弹层，并修掉 Teleport 插件在 Windows 上的一处 Unix-only 导入。
- **[2026.12.21]** v3.3.1 修掉说错话的登录徽标，以及被顶栏切掉的飘带。
- **[2026.12.21]** v3.3.0 带来玻璃外壳、看得见的动效反馈、加固过的 Teleport 与会话范围流程，以及 CI 里扫全历史的密钥扫描。
- **[2026.12.20]** 登录限流改为只数**失败**，不再数尝试：正常登录不再占用额度，一次成功登录会把之前的失败一笔勾销，被拒的那次尝试也不会把锁定期往后推。
- **[2026.12.20]** 登出再登录不再丢集群信息了：范围会重新载入，而且是为**刚登录的这个人**载入，不是为上一个用这台电脑的人。
- **[2026.12.18]** v3.2.7 新增只读 MCP 端点（13 个工具）、变更时间线、整个工作负载的聚合日志、证据去重和证据包导出。
- **[2026.12.16]** v3.2.0 让每份 AI 答案都带上证据，给节点加上判定，并提供同时包含 API 与前端的单个 Docker 镜像。

## 安装

需要 Python 3.13 或 3.14（CI 测试的版本）、Node 22 与 pnpm 9（前端），或者 Docker 20.10+ 与 Compose v2（镜像）。脚本是 bash，请在 macOS 或 Linux 上运行。

从源码启动，开发形态是两个进程：

```bash
git clone https://github.com/mcgrapeng/Culprit.git && cd Culprit
bash scripts/start.sh
```

脚本会创建 `backend/.venv`、安装依赖、在缺少时写出 `backend/.env` 和 `frontend/.env`，然后在 `http://127.0.0.1:8002` 启动后端，并启动 Vite 开发服务器。打开 Vite 打印的地址：默认端口被占用时，它会换到下一个空闲端口。

已经跑起来了、只想重启（比如换了代码）：

```bash
bash scripts/dev-up.sh
```

`dev-up.sh` 会停掉旧进程再起新的，并打印后端的 preflight 结果。

> **不要在 agent 沙箱里跑后端。** Kubernetes 客户端走裸 TCP socket（urllib3 的
> PoolManager 不读 `HTTPS_PROXY`），而沙箱只放行到本地 HTTP 代理的连接 ——
> 后端会启动、会报健康，却连不上 API Server，登录页的前置检查则说「解析器不可用」，
> 把矛头指向 DNS。`dev-up.sh` 会先检测这一点并拒绝启动。

单进程，前端已构建：

```bash
bash scripts/start.sh --prod
# 打开 http://127.0.0.1:8002
```

容器：

```bash
cp .env.example .env      # 填 API_TOKEN 与 KUBECONFIG_HOST_PATH
docker compose up -d
```

`bash scripts/up.sh ~/deploy/kubeconfig` 把同样的事收成一条命令：`.env` 里没有令牌时生成 `API_TOKEN`，端口被占用就拒绝启动，并等到容器健康。容器只绑 `127.0.0.1`，只读挂载 kubeconfig，并丢弃全部 Linux capabilities。现场步骤见 [DEPLOY.md](DEPLOY.md)，其中包括要在集群里创建的只读 ServiceAccount。

## 快速开始

1. 启动 Culprit，打开它打印的地址。`scripts/start.sh` 会为本地开发打开开放模式（`ALLOW_OPEN_MODE=true`）：不需要登录，启动时会有一条警告。`AUTH_PROVIDER`、`API_TOKEN`、`ALLOW_OPEN_MODE` 都没设时，服务端会拒绝每个 API 请求（401），并在启动日志里说清该配什么 —— 忘了配不会再变成裸奔。
2. 在集群切换器里选一个 context。kubeconfig 里的每个 context 都在列表里，切换不需要重启。
3. 打开一个 Pod 的 **日志** 页签。日志流是实时的，过滤框支持 `level:err container:app -healthz "connection refused"` 这样的查询。
4. 可选：在 **AI 模型** 页添加一个模型，然后点日志工具栏里的机器人按钮。发送之前，面板会显示将要发出的片段和它的去向。

## 界面

<p align="center">
  <img src="assets/screenshots/dashboard-dark.jpeg" width="100%" alt="暗色主题的总览页：287 个 Pod，3 个节点全部就绪，25 条告警事件；Pod 阶段分布为 258 运行中、17 等待中、12 已完成；当前运行的两个 Pod；以及重启最多的三个 Pod，次数为 21,320、21,320 和 21,302。侧栏是一条 52px 的轨，悬停展开；字标用衬线体，徽标与 README 头图是同一个彩色徽标。">
</p>

<sub>总览页直接点名重启最多的 Pod，而不是把所有东西一次性列出来。</sub>

<details>
<summary>更多界面</summary>

<img src="assets/screenshots/disclosure-dark.jpeg" width="100%" alt="打开 AI 面板、尚未发送时的 Pod 详情页：告知那一行写明模型是 gpt-4o-mini，走 LiteLLM 默认路由；日志片段显示最后 8 行、258 个字符；问题框里是默认的根因分析提示。">

<sub>发送之前：确切的片段、它的行数和字符数、模型，以及它的端点在不在你的网络里。</sub>

<img src="assets/screenshots/palette-dark.jpeg" width="100%" alt="总览页上打开的命令面板。这张图是英文界面：列出 Overview、Pods、Nodes、Services、Workloads、Ingress、Checks、Changes、Events、Favorites、AI Models 和 Settings —— 一列标签一种命名法，都是它指向的那个资源。">

<sub>每个页面都在 ⌘K 里：面板和侧栏读的是同一份清单，所以一个页面不会只出现在其中一处。</sub>

<img src="assets/screenshots/checks-dark.jpeg" width="100%" alt="检查器页面：检查了 12 个对象，0 个错误、1 个警告、0 个提示；一条发现属于容器 app，内容是「镜像 nginx:latest 没有固定标签」；规则目录列出 38 条规则。">

<sub>38 条确定性检查。每条规则都是一份集群快照的纯函数，不经过模型。</sub>

<img src="assets/screenshots/timeline-dark.jpeg" width="100%" alt="变更时间线页面，共 3 条变更：一条出现 3 次的 BackOff 事件、webapp 第 7 版的发布，以及 webapp-001 的 api 容器启动。">

<sub>变更时间线：事件、发布版本和容器启动放在同一条时间轴上。</sub>

<img src="assets/screenshots/aggregate-logs-dark.jpeg" width="100%" alt="webapp Deployment 的聚合日志页面：2 个 Pod 都有日志，两行日志在同一条时间轴上，各自标出所属的 Pod 和容器。">

<sub>一个工作负载，一条时间轴。每行都带着自己的 Pod 和容器，因为解释故障的那一行，常常来自你正在看的那个副本之外的另一个副本。</sub>

<img src="assets/screenshots/dashboard-light.jpeg" width="100%" alt="亮色主题的总览页，内容与暗色主题相同。">

<sub>亮色主题是第二套 token，不是把颜色反过来。</sub>

</details>

<details>
<summary>中文界面</summary>

中文界面不是英文界面的翻译：侧栏标签是中文，于是回落宋体；命名读的是「它指向的东西」，不是 API 里的字段名。

<p align="center">
  <img src="assets/screenshots/dashboard-zh-dark.jpeg" width="100%" alt="暗色主题的中文总览页：287 个 Pod，3 个节点全部就绪，25 条告警事件；Pod 阶段分布为 258 运行中、17 等待中、12 已完成；当前运行的两个 Pod；以及重启最多的三个 Pod，次数为 21,320、21,320 和 21,302。侧栏是一条 52px 的轨，悬停展开，底部有语言切换按钮。">
</p>

<sub>中文界面：侧栏那一列标签是中文，于是回落宋体；`:lang(zh) .font-menu` 那条规则让**整列**用这一副脸。</sub>

<img src="assets/screenshots/palette-zh-dark.jpeg" width="100%" alt="总览页上打开的命令面板，中文界面：每一项都是一个中文标签，写的是它指向的东西，而不是 API 里的名字。">

<sub>同一份清单，两种语言。英文那一列是资源名（Pods、Ingress、Changes），中文这一列是它们指的东西。</sub>

<img src="assets/screenshots/diagnosis-zh-dark.jpeg" width="100%" alt="中文界面下的 AI 日志分析面板：左侧是 8 行日志，右侧的回答分根因、证据和建议三段，证据里的三行（connection refused、retry failed、giving up）标着 L3、L4、L5 的行号引用。">

<sub>回答也用中文 —— 只有被引用的日志行保持原文，因为那是日志里的字面内容，改写了引用就对不上了。</sub>

<img src="assets/screenshots/timeline-zh-dark.jpeg" width="100%" alt="中文界面的变更时间线页面，共 3 条变更：一条出现 3 次的 BackOff 事件、webapp 第 7 版的发布，以及 webapp-001 的 api 容器启动。">

<img src="assets/screenshots/dashboard-zh-light.jpeg" width="100%" alt="亮色主题的中文总览页，内容与暗色主题相同。">

<img src="assets/screenshots/disclosure-zh-dark.jpeg" width="100%" alt="中文界面的 Pod 详情页，打开 AI 面板、尚未发送：告知那一行写明模型是 gpt-4o-mini，走 LiteLLM 默认路由；日志片段显示最后 8 行、258 个字符；问题框里是默认的根因分析提示。">

<img src="assets/screenshots/checks-zh-dark.jpeg" width="100%" alt="中文界面的检查器页面：检查了 12 个对象，0 个错误、1 个警告、0 个提示；一条发现属于容器 app，内容是「镜像 nginx:latest 没有固定标签」；规则目录列出 38 条规则。">

<img src="assets/screenshots/aggregate-logs-zh-dark.jpeg" width="100%" alt="中文界面的聚合日志页面：webapp Deployment 的 2 个 Pod 都有日志，两行日志在同一条时间轴上，各自标出所属的 Pod 和容器。">

</details>

## 它要解决的问题

Kubernetes 自己的字段，对你要问的问题来说可能是错的。容器的状态是 `CrashLoopBackOff` 时，`status.phase` 仍然报 `Running`，因为 phase 描述的是 Pod，不是容器。一个照着字段打印的仪表盘，会在你最需要它的那个场景里打印出错误答案。

Culprit 从容器状态、状态原因和重启次数算出一个判定，并在所有地方显示这个判定：列表里、详情页上、节点页上，以及发给模型的那份事实清单里。判定只由一个函数给出，所以同一行不会说出两件事。一个重启了 21,320 次的 Pod 仍然是 `Running`；Culprit 把它标成「需要人看一眼」而不是「坏了」，因为它并没有失败。

第二条规则：拒绝不等于空列表。「这里没有东西」「你没有权限读」「读取失败」是三件不同的事，只有一件是关于集群的。凡是会被权限过滤的页面，都会说明自己显示的是哪一种。

第三条规则：控制台只读。它从不写你的集群，写的只有自己的收藏夹和设置。

| 问题 | API 字段怎么说 | Culprit 怎么说 |
|---|---|---|
| 这个 Pod 还好吗？ | `status.phase: Running`，容器处于 `CrashLoopBackOff` 时也是 | 由容器状态、原因和重启次数算出的判定：坏了、需要人看一眼，或者没什么可说 |
| 这个 Service 为什么不通？ | `spec.selector`、`spec.ports` | 选择器后面有多少个就绪的端点，或者 Endpoints 读不到 |
| 这次发布完成了吗？ | `status.replicas`、`status.updatedReplicas` | 就绪数对期望数，以及更新批次是否卡住 |
| 从昨天到现在变了什么？ | 当前的副本数，没有历史 | 事件、ReplicaSet 版本和容器启动在同一条时间轴上 |
| 我们没看到什么？ | 一个空列表 | 「读不到」，并写明是哪一项 |

## 功能

| 方面 | 内容 |
|---|---|
| 分诊 | 总览页点名重启最多的 Pod、告警数量和阶段分布。表格行密度三档。 |
| 判定 | 一个函数决定 Pod 是坏了、需要人看一眼，还是没什么可说。节点、Service、工作负载、Ingress、PVC、HPA 各有一个针对自己那个问题的判定。 |
| 日志 | 一个 Pod 全部容器的实时 SSE 流，包含 init 容器；保留 ANSI 颜色；重复行折叠；可下载；时间窗口从 5 分钟到 24 小时，或不限。每个会话 4 条流，每 15 秒一次心跳。 |
| 找一行 | 过滤框里的查询语言（`level:err container:app -healthz "connection refused"`），**自动补全**从屏幕上的行里学（字段、取值、容器、副本、trace id）；正则与区分大小写开关（两者也都下推到服务端）；逐个走命中的 n/N 计数器；日志量**时间直方图**（尖峰在哪一分钟）；trace 面板与严重度分布条。 |
| 历史检索 | 同一门查询语法对着你已有的日志后端查，支持分页。时间窗超过 30 天会被收窄，响应里会写明是从哪里收窄的。没配后端显示的是「不可用」，而不是 0 行。**筛选在后端做**：级别芯片、JSON 字段芯片、正则与大小写都是后端执行的条件——不是对屏幕上那一页的前端谓词，因为这条轴是整个命名空间。**级别条件在日志后端侧只是近似**：后端会超取，再由 Culprit 的分类器精确判定，并如实报出读入多少行、筛掉多少行——就显示在结果旁边，不藏在悬停里。这门查询语法与实时面板是**同一门**（一份共享的对拍 fixture 同时守着两侧）。导出当前页时归属不丢（哪一行是哪个副本打的）。 |
| 检查器 | 38 条确定性规则跑在一份集群快照上：没有探针、`latest` 标签、单副本且没有 PDB、选择器什么都没匹配到、仍在提供已弃用的 API。不经过模型。 |
| 变更时间线 | 事件、发布版本和容器启动在同一条时间轴上。 |
| 聚合日志 | 一个工作负载的 Pod 放在一条时间轴上，每行标出所属的 Pod 和容器；窗口化渲染最多 5000 行、40 个 Pod，支持 `pod:`、`trace:`（跨行共享 UUID）、级别与 JSON 字段查询、时间窗 `since`、trace 色轨与链路列表、多选行一键交给 AI。**日志模式**：把可见行聚成模板并带上次数与错误数，一键只看或排除某一类。**行详情**给出相邻行（grep -C），并可按字段加/排除条件。**时间直方图**点一下就跳到那一刻。查询在**服务端**执行：后端用同一门查询语法（含正则与大小写）筛，并如实报出「符合条件且读到的行数」。**实时跟读**（`GET /logs/aggregate/stream`，默认关的开关）：每个匹配到的 Pod 新增的行持续推过来，并进同一条轴按时间重排；selector、级别/查询/容器语义与遮蔽与快照同一条。 |
| 证据包 | 一次排查导出成一个可离线打开的 HTML 文件。 |
| AI | 通过 LiteLLM 接入模型（含自定义 OpenAI 兼容网关），分析 Pod 日志/事件、聚合日志与选中片段、粘贴的片段，也能分析节点以及 Service、Ingress、工作负载副本、PVC、HPA（这些资源由后端实时读取集群组装证据）；**服务端取证**：给出查询条件与时间窗，后端自己去集群取证据——可以跨 Pod，取回来的行走与屏幕上的日志**同一条**遮蔽与预算链路；答案带行号引用，发送前有告知，遮蔽、去重和预算都在服务端完成。；**所有分析路由都是流式的**（Pod 事实、节点、资源、粘贴片段、日志行），共用同一套 SSE 帧协议。 |
| MCP | `POST /mcp` 提供 13 个只读工具，能读到什么由集群自己决定。 |
| 权限 | 没有自己的权限系统：能读什么由集群的 kubeconfig / Teleport 角色决定。三种登录方式。 |
| 语言 | 界面跟随浏览器，可选英文或中文，侧栏轨里就能切。41 个 K8s 术语在界面上带解释，两种语言都有。 |
| 无障碍 | axe-core 扫描 8 个页面，明暗两种主题，桌面与移动两种视口；任何 `critical` 或 `serious` 违规让构建失败。另有一条规格用真实键盘实测焦点不会被吸顶表头盖住。 |

### 两种语言，以及由此而来的一件事

英文和中文在这里是平等的，不是谁翻译谁。界面跟着你选的语言走 —— **数字和日期也是**。中文界面把同一个日期渲染成中文的月和日、同一批计数用中文的分隔符；英文界面按它自己的规矩渲染。两者都**不跟**这台机器的 locale 设置走。

切语言会把词、数字和日期一起换掉：日志按天分的分隔条、日志表里的时间戳、界面上每一个计数，都是用界面当前的语言渲染的。这是有意的 —— 整个界面是同一个声音 —— 而且是立刻生效，不用刷新。

### 快捷键

| 按键 | 作用 |
|---|---|
| `⌘K` / `Ctrl+K` | 命令面板：所有页面、Pod、动作 |
| `g` 然后 `d` `p` `n` `e` `f` | 总览、Pods、节点、事件、收藏 |
| `?` | 快捷键面板 |
| 日志面板内：`f` `/` | 聚焦搜索框 |
| `e` | 只看需要留意的 |
| `n` `N` | 下一个、上一个搜索命中 |
| `g` `G` | 下一个、上一个错误 |
| `j` `k` | 逐行上下 |
| `p` `c` | 暂停日志流、清空 |

## AI 端到端

在 **AI 模型** 页添加模型。可选的 provider 是 OpenAI、Anthropic、Azure、Gemini、Ollama 和 DeepSeek，Base URL 可以填任何 OpenAI 兼容的端点。切换模型是界面操作，不需要重启。API Key 加密存储，密钥来自 `SECRET_KEY`，或者自动生成在 `data/.secret_key` 里。

面板从 Pod 上的机器人按钮或节点卡片打开，问题总是带着证据：

- Pod 的日志：最后 100、200 或 500 行，发多少由你选。
- Pod 的事件：原因、消息、次数和时间，按事件而不是按日志行发送。
- 节点：它的事实，包括状态、为什么没就绪、资源压力、CPU 和内存余量、Pod 密度。后端用的是节点页显示的同一个判定。
- 粘贴进来的片段 —— 当这段文本不属于任何 Pod 时。提示词会写明这一点，免得模型去猜它是哪个 Pod 的输出。

发出去的内容是你打开面板时的那份筛选结果。筛选条件变了，片段跟着变；选中了行，就只发选中的行；筛到某一条 trace，面板会问要不要分析这条 trace。问题留空就是默认的根因分析，也可以问某个时间窗口、某条错误、某个 trace。

请求离开之前，服务端对片段做三件事，并把计数都报给读者：

1. 遮蔽。已知前缀的凭据、JWT、URL 里的口令、`password=` / `token=` 这样的键值对和 PEM 块会被替换成 `***`。规则刻意收得很窄：一次误判会把整行变成 `***`，模型就再也说不出这一行的事。
2. 去重。相邻的重复行折叠成一行并带上次数。在一个真实集群上，这把 518 行变成了 197 行。
3. 预算。把片段从前面裁到 token 预算之内（预算由模型的上下文窗口算出：窗口减去留给输出的余量与提示词开销，封顶 8,000 token），保留最新的行，面板会说明裁掉了多少行。token 按字符保守估算 —— 一个汉字算一个 token，三个拉丁字符算一个 —— 因为同样的字符数在中文日志上要贵两到三倍。一行本身就超预算时，截断并留下可见标记，而不是整行丢掉。每个 provider 各自带窗口：可手工填写，留空则由服务端在随包分发的模型目录里查（查不到按 8,192 算）。

答案边生成边流式显示，面板按「有没有动静」判断流是否超时，而不是按总时长 —— 一次几百行的分析只要还在写，就不算超时。模型逐字引用的每一行日志都会变成角标（`L42`），点一下日志面板就跳到那一行。匹配是精确的：被引用的行要么在片段里，要么就不是角标。答案下方会写明模型、耗时，以及这份上下文是什么时候采样的。

## 横向对比

| | `kubectl` | Kubernetes Dashboard | Headlamp | Lens | k9s | Culprit |
|---|---|---|---|---|---|---|
| 运行在哪里 | 你的终端 | 集群内部 | 集群内，或桌面应用 | 桌面应用 | 你的终端 | 你的机器，浏览器里 |
| 需要往集群里装什么 | 无 | 它展示的每个集群都要部署一份 | 部署一份，或者桌面端什么都不用 | 基本访问不需要 | 无 | 无 |
| 会写集群吗 | 会 | 会 | 会 | 会 | 会 | 不会 |
| 需要账号吗 | 不需要 | 不需要 | 不需要 | 需要 Lens ID | 不需要 | 不需要 |
| 许可 | Apache-2.0 | Apache-2.0 | Apache-2.0 | 商业许可；开源版已停止 | Apache-2.0 | Apache-2.0 |

Culprit 不替代 `kubectl`，它读的是同一份 kubeconfig。k9s 是终端里最快的工具，Headlamp 和 Lens 除了展示资源还能管理资源。区别在诊断这一层：用判定代替原始的 `phase`，用拒绝代替空列表，AI 的答案引用它所依据的日志行。

Kubernetes Dashboard 已于 2026 年 1 月归档，Kubernetes 项目发布了迁移到 Headlamp 的指南。Culprit 刻意不用它那种形态：它必须部署到它展示的每个集群里，所以想看一个别人管理的集群里的一行日志，先得提一个变更请求。

## 鉴权

登录只支持三种方式：

| 方式 | 设置 | 含义 |
|---|---|---|
| 集群原生凭据 | `AUTH_PROVIDER=credentials` | 用集群自己认的凭据登录：粘贴 kubeconfig（证书 / Token / exec 凭据插件 / 账号密码都行），或填 API Server + Bearer Token、API Server + 账号密码。按会话隔离，不写日志，也不会回落到运维自己的 kubeconfig。 |
| Teleport | `TELEPORT_PROXY`、`TELEPORT_AUTH`、`AUTH_PROVIDER=teleport` | 每个浏览器会话自己跑一次 `tsh login`，拿到自己的 kubeconfig。真正的按用户 RBAC。集群走 OIDC / SAML / GitHub 登录时，`TELEPORT_AUTH` 不用改，改粘一份 **identity file** 代替密码（在「高级设置」里展开）：在你自己的机器上跑 `tsh login --format=file -o identity.tar`，把那个文件的内容整份粘进来。Culprit 就不跑 `tsh login` —— 浏览器仪式一次都不发生。这份文件以 0600 写进会话目录，随会话一起删除。 |
| JumpServer | `AUTH_PROVIDER=jumpserver` | 插件包 [`plugins/culprit-auth-jumpserver`](plugins/culprit-auth-jumpserver)：账号密码（+ 一次性码）登录 JumpServer，用**连接令牌**经 KoKo 进入该 k8s 资产的会话，ServiceAccount token 不出 JumpServer。只读，桥只放行 GET。登录页与其他登录方式并列可选。 |

两种部署形态不算登录方式：**开放模式**（`AUTH_PROVIDER` 与 `API_TOKEN` 都留空**并且**设 `ALLOW_OPEN_MODE=true`，不登录，读服务端 kubeconfig；没这个开关时服务端拒绝每个请求）与 **`API_TOKEN`**（脚本用的 `Authorization: Bearer` 访问闸，它决定谁能进来，不决定谁能看到什么）。开放模式和服务端 kubeconfig 是同一个 Kubernetes 身份；需要按用户区分 RBAC 时，用上面三种之一。

要接自己的认证方式，把 `AUTH_PLUGIN_FILE` 指到一个实现 `AuthPlugin` 的文件（不用打包、不用 `pip install` —— 加进 `AUTH_PROVIDERS` 就会出现在登录页），或装一个声明了 `culprit.auth` 入口点的 pip 包：示例见 [`backend/examples/auth_plugin_example.py`](backend/examples/auth_plugin_example.py)。文件加载失败只记日志并跳过 —— 不会拖垮登录页，其它已配置的登录方式照常可用。

### 登录前置检查

登录之前，登录页会检查你选的那种方式并说清缺什么：API Server 能不能到、明文 http 允不允许、kubeconfig 里用到的 exec 凭据插件在不在服务端。没通过的那一项写清事实和下一步，通过的折叠成一行灰字。

服务端能自己补的项，面板会问要不要补：Teleport 补上缺的代理地址或 `tsh` 路径，绝不覆盖运维已经设过的值；集群凭据打开私网与明文 http 开关，并放行一个**已经存在**的 exec 插件目录。只有白名单里的键写得进去，凭据类永远写不进去。

`POST /auth/preflight/prepare` 在登录之前就能调用，而它会改服务端配置，所以只对本机（loopback）或已登录的调用者放行。请求经过反向代理时一律 403，并说明原因。

### JumpServer 插件（`AUTH_PROVIDER=jumpserver`）

它是一个独立的 pip 包，走 `culprit.auth` 入口点，不进主仓的插件注册表：

```bash
cd backend && source .venv/bin/activate
pip install ../plugins/culprit-auth-jumpserver     # 或在插件目录里 pip install .
# 然后 .env：AUTH_PROVIDER=jumpserver
```

登录时填 JumpServer 地址、账号密码（开了 MFA 再填一次性码），选集群时插件会：

1. 用 `GET /api/v1/perms/users/my/assets/?protocols=k8s` 列出你有权限的 Kubernetes 资产；
2. 在该资产上挑一个有 `connect` 权限、带凭据的账号，创建 **k8s 协议的连接令牌**（`connect_method=web_cli`），并按 JumpServer 的要求逐步走完连接 ACL（理由 / MFA / 登录复核）；
3. 用连接令牌（SSH 用户名 `JMS-<令牌 id>`、密码 `<令牌 value>`）登录 KoKo，进入这个 k8s 资产的会话；
4. 把这个会话里的 `kubectl` 代理接成一个**只通本机**的 HTTP 桥，kubeconfig 指向 `http://127.0.0.1:<随机端口>`。

因此 ServiceAccount token 从头到尾留在 JumpServer / KoKo 手里：Culprit 不读取它、不写盘、不经它发请求。桥只转发 `GET`，其它方法在本机就是 405。KoKo 主机密钥默认校验（填 `known_hosts` 行或显式勾选跳过）。

**已知边界**：连接 ACL 里的「人脸 / 在线人脸 / 自动创建账号」步骤不支持，会如实报错；JumpServer 的登录复核与连接复核要在 JumpServer 网页上批准（登录请求最多等 45 秒，前端整条请求预算是 90 秒）。

**Culprit 没有自己的权限系统。** 它是纯自托管单用户：登录进来的人就是这台机器的主人，能读到集群里的什么由集群自己决定（kubeconfig 凭证、Teleport 角色的 `kubernetes_resources`、bearer token 背后的 ServiceAccount）。集群拒绝就是唯一的拒绝 —— 它如实报出来，不会把权限问题说成「集群里没有节点」。

带 exec 凭据插件的云厂商 kubeconfig（EKS、GKE、AKS、Teleport）可以通过自带凭据插件使用。插件的二进制必须在运行 Culprit 的那台机器上，并且只接受允许列表里的插件名；shell 永远不会被当作凭据插件执行。

### 一个会话持有什么

会话不只是 Cookie。它持有一个 `0700` 的私有目录（里面是那个用户的 kubeconfig）、Kubernetes 客户端池里一个握着活凭证的条目，以及一组以会话 token 为键的缓存读。**这三样都随会话一起死** —— 无论是被登出、被 TTL 过期，还是会话数达到 `MAX_SESSIONS`（256）时被挤出去。

这一点对一台放着不管的笔记本很重要：Culprit 是要在个人电脑上自托管、连着跑上几周的工具，而会话整天来来去去；一个活得比主人久的会话，会在磁盘上留下 kubeconfig，在连接池里留下活凭证。

由此有两条规则，代码里都守着：

- **第二次登录会撤销第一次。** 浏览器重新登录时还带着上一个会话的 Cookie。新 Cookie 落地后旧 Cookie 只是「够不着」，会话本身却还在：kubeconfig 在磁盘上，缓存读还热着，会活到 12 小时的 TTL。Culprit 会把它撤销掉。撤销发生在**新登录成功之后** —— 一次打错的密码不该把读者正在用的会话也打死。
- **集群选择属于身份，不属于浏览器。** 选中的集群按身份存放，所以下一个用同一台电脑的人不会继承一个他自己的会话根本打不开的集群。这里用的身份是**鉴权插件认出来的**那个（事实），不是输入框里填的那个（声明）。

登出时范围也会一起清掉：屏幕上的集群列表和命名空间属于正在结束的那个会话，所以浏览器走开之前先把它们抹掉。一个活过登出的选择，会把下一个读者留在一个他的会话打不开的集群上（每个请求都 409）。

### 登录限流数的是失败，不是尝试

限流器数的是**失败**的次数，不是尝试的次数。这一点和直觉相反，所以单独说清楚。

它存在的目的是拖慢**猜密码**的人。一次成功的登录不是猜测，把它算进预算里，正常使用产品的人反而会被自己的正常使用挡在门外：五分钟内第十次正常登录拿到一个 429，而部署里的任何地方都不会说明为什么。

现在的行为：

- **先问额度，再动手。** 请求进来先看这个 IP 是否已经超预算；超了直接 429，不进鉴权流程。
- **只在真的失败时记一笔。** 密码不对、插件报错才算数。
- **成功一次，前账一笔勾销。** 之前打错的那几次不再计入额度。
- **被拒的那次不计数。** 否则每敲一次就把自己往后推五分钟 —— 那不是限流，是永封。

数字本身：每个客户端 IP 五分钟内 10 次**失败**，第 11 次尝试被拒。

限流按客户端 IP 计，所以放在反向代理后面时要把 `TRUSTED_PROXY_IPS` 设成代理的地址（见下面「安全」一节）；否则所有用户共用一个桶，而谁都还不到自己的额度。

## 安全

- 只读。`backend/app` 里没有任何一条路径调用会改动集群的 Kubernetes API，出现一条测试就会让构建失败。另一条测试扫描 MCP 工具清单里的写动词。收藏夹和设置写在 Culprit 自己的 SQLite 文件里。
- 没有遥测。出站流量去向：kubeconfig 里的 API Server、kubeconfig 指明的凭据插件、你配置的模型，以及你设置的历史日志后端。Culprit 自己的代码不发出其它请求：字体自托管，没有 CDN、没有分析统计、没有更新检查。
- 模型端点。模型的 Base URL 必须是 HTTPS。明文 HTTP 只接受回环地址，除非运维显式设置 `AI_ALLOW_INSECURE_API_BASE`。元数据地址和链路本地地址一律拒绝。
- 请求体。请求体在 ASGI 层就限流，在路由开始读之前：登录前就能调的 `/api/v1/auth/*` 是 256 KiB，其余是 128 MiB。请求体从不解压，所以不存在解压炸弹。
- 会话。Cookie 是 `HttpOnly` 和 `SameSite=Strict`，请求是 HTTPS 时带 `Secure`。每个会话的凭据放在 `0700` 目录里，不写数据库、不写日志，退出登录时删除。会话持有的一切都随它一起走：那个目录、它在 Kubernetes 客户端池里的条目、它的缓存读 —— 无论是登出、TTL 过期（12 小时），还是会话数达到 `MAX_SESSIONS`（256）时被挤出去。
- 登录限流。每个客户端 IP 五分钟内 10 次**失败**。登录成功不计入额度，并且会把之前的失败一笔勾销。放在反向代理后面时，把 `TRUSTED_PROXY_IPS` 设成代理的地址，否则所有用户共用一个桶。绝不要写 `*`：那样任何客户端都能伪造 `X-Forwarded-For`。
- 镜像。以非 root 用户运行，根文件系统只读，只读挂载 kubeconfig，SQLite 放在卷上，声明了健康检查，收到 SIGTERM 时正常退出。唯一可写的是那个卷和 tmpfs 的 `/tmp`。Compose 绑 `127.0.0.1`、丢弃全部 Linux capabilities，没有 `API_TOKEN` 时拒绝启动。

报告漏洞请看 [SECURITY.md](SECURITY.md)。

## 架构

六边形架构。`domain/` 和 `application/` 不导入 `kubernetes` 或 `litellm`，一切都经过 `application/ports/` 里声明的端口。要加一种鉴权方式、一个模型或一个日志来源，就在 `infrastructure/` 里实现适配器并注册。这条导入规则由测试守着。

```mermaid
flowchart TB
  subgraph Browser["浏览器 · Vue 3"]
    UI["shadcn-vue · Pinia · Router"]
  end

  subgraph Edge["接口层 · HTTP + SSE"]
    API["FastAPI 路由 · DTO · 鉴权"]
    SSE["SSE 路由 · 日志流"]
    MCP["MCP · 13 个只读工具"]
  end

  subgraph App["应用层 · 用例"]
    UC["命令 · 查询"]
    PK["端口：Kubernetes"]
    PL["端口：AI provider"]
    PS["端口：收藏夹"]
  end

  subgraph Dom["领域层 · 纯函数"]
    ENT["实体 · 值对象 · 判定 · 检查器"]
  end

  subgraph Infra["基础设施层 · 适配器"]
    K8S["多 context 的 Kubernetes 连接池"]
    LLM["LiteLLM · 任意 provider"]
    DB[("SQLite")]
    AUTH["鉴权插件 · 每会话 kubeconfig"]
  end

  UI <-->|"axios · 由 OpenAPI 生成的类型"| API
  UI <-->|SSE| SSE
  API --> UC
  SSE --> UC
  MCP --> UC
  API --> AUTH
  UC --> ENT
  UC --> PK & PL & PS
  PK -. 实现 .-> K8S
  PL -. 实现 .-> LLM & DB
  PS -. 实现 .-> DB
```

后端：FastAPI、Pydantic v2、kubernetes-python、LiteLLM、SQLAlchemy（异步，aiosqlite）、structlog。前端：Vue 3、Vite、Tailwind CSS、shadcn-vue、Pinia、axios。测试：pytest、Vitest、Playwright、axe-core。

## 开发

```bash
git clone https://github.com/mcgrapeng/Culprit.git && cd Culprit

cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q

cd ../frontend
pnpm install
pnpm test
```

每次推送和每个 Pull Request 都会跑四个任务：

| 任务 | 命令 | 闸门 |
|---|---|---|
| 后端测试 | `pytest -q --cov=app` | Python 3.13 和 3.14 |
| 前端 | `pnpm exec vitest run --coverage`，再 `pnpm exec vue-tsc --noEmit` | 覆盖率阈值（68/71/57/55），类型无错误 |
| 密钥扫描 | `gitleaks git` 扫全历史 | 白名单（测试夹具）之外不许有 |
| 端到端 | `pnpm exec playwright test` | Chromium 对着真实后端和两个假 API Server；生成的 OpenAPI 类型必须与运行中的规范一致 |

这份 README 里的截图是**生成**的，不是手拍的：`cd frontend && pnpm build && pnpm exec playwright test --config=playwright.shot.config.ts` 用 e2e 那套 mock 数据拍出来（用 `pnpm preview` serve 构建产物，再用 `SHOOT_BASE` 指过去），然后 `sips -Z 1440 -s format jpeg -s formatOptions 80` 转成 `assets/screenshots/` 里的 JPEG。它两种语言都拍；`SHOT_LOCALES=en-US` 可以只拍一种。界面改了就跑一次，否则 README 会开始描述一个已经不存在的产品。

<details>
<summary>目录结构</summary>

```text
Culprit/
├── backend/                   FastAPI · 六边形架构
│   ├── app/
│   │   ├── application/       用例 + 端口
│   │   ├── domain/            实体 · 值对象 · 判定 · 检查器
│   │   ├── infrastructure/    适配器：ai · auth · crypto · k8s · logs · persistence
│   │   └── interface/         api/v1 路由 · mcp
│   ├── tests/                 pytest —— 单元 + 集成
│   └── requirements.txt
├── frontend/                  Vue 3 · Vite · Tailwind CSS · shadcn-vue
│   ├── src/
│   │   ├── components/        ui/ · layout/ · common/ · log/ · ai/
│   │   ├── views/             16 个页面
│   │   ├── composables/       数据获取 · 日志流 · 键盘
│   │   ├── domain/            纯服务
│   │   ├── i18n/              en-US · zh-CN
│   │   └── api/               axios 端点 + 生成的 OpenAPI 类型
│   └── e2e/                   Playwright —— mock 界面的规格 + 真实后端的规格
├── assets/                    品牌 SVG（生成）· 品牌字体 · README 截图 · 演示视频
├── scripts/                   start.sh · up.sh · gen-brand-assets.py
├── Dockerfile · docker-compose.yml · DEPLOY.md
├── DESIGN.md · PRODUCT.md     设计系统与产品定位
├── MCP.md · SECURITY.md · CONTRIBUTING.md
└── LICENSE                    Apache-2.0
```

</details>

## 参与贡献

Culprit 目前只有一位维护者。任何规模的 Issue 和 Pull Request 都欢迎：一条缺陷报告、一处文档修正、一个测试、一个 provider 适配器。

[CONTRIBUTING.md](CONTRIBUTING.md) 写了环境搭建、CI 会跑什么，以及代码依赖的规则。`master` 是受保护分支，所以改动通过 Pull Request 合入。安全相关的问题请读 [SECURITY.md](SECURITY.md)，不要开 Issue。

各包的说明：[backend/README.md](backend/README.md) · [frontend/README.md](frontend/README.md) · [frontend/e2e/README.md](frontend/e2e/README.md) · [MCP.md](MCP.md) · [DEPLOY.md](DEPLOY.md)

## 商标

Kubernetes® 是 The Linux Foundation 的商标，见 [LF 商标列表](https://www.linuxfoundation.org/legal/trademarks)。

Culprit 与 The Linux Foundation、Mirantis、k9s 项目以及本文提到的任何模型厂商没有关联，也没有得到它们的认可。Kubernetes、Headlamp、Lens、k9s、OpenAI、Anthropic、Azure、Gemini、Ollama 和 DeepSeek 在这里出现，只是为了说明兼容性和对比。

## 许可

Apache License 2.0，见 [LICENSE](LICENSE)。

`assets/fonts/` 里的三款字体是独立作品，按 SIL Open Font License 1.1 授权：[DM Serif Display](assets/fonts/OFL-DMSerifDisplay.txt)、[Kaushan Script](assets/fonts/OFL-KaushanScript.txt) 与 [Bodoni Moda](assets/fonts/OFL-BodoniModa.txt)。前两款只用来把字标和标语画成轮廓，SVG 本身不依赖任何字体。

应用自托管它自己用的那几款脸：侧栏菜单用 Bodoni Moda，字标用 DM Serif Display，其余用 Geist。全部以 woff2 子集从 `frontend/public/fonts/` 提供 —— 内网离线部署不会去 CDN 拉字体。

Bodoni Moda 和 DM Serif Display 都只有拉丁字形 —— 一个 CJK 字形都没有。菜单是这件事露出来的地方：中文界面里菜单标签是中文，于是回落宋体，而 `:lang(zh) .font-menu` 那条规则让**整列**用这一副脸，不至于一个漏进来的拉丁词把 didone 留在中文旁边。
