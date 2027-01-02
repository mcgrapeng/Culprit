<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme-header-dark.svg">
    <img src="assets/readme-header-light.svg" alt="Culprit. Name the culprit." width="640">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/mcgrapeng/Culprit/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/mcgrapeng/Culprit?style=for-the-badge&labelColor=0B0E13&color=E5482C"></a>
  <a href="https://github.com/mcgrapeng/Culprit/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/mcgrapeng/Culprit/ci.yml?branch=master&style=for-the-badge&labelColor=0B0E13&color=2EA043"></a>
  <a href=".github/workflows/ci.yml"><img alt="Python 3.13+" src="https://img.shields.io/badge/python-3.13%2B-3A78FF?style=for-the-badge&logo=python&logoColor=white&labelColor=0B0E13"></a>
  <a href="frontend/package.json"><img alt="Node 22" src="https://img.shields.io/badge/node-22-5FA04E?style=for-the-badge&logo=nodedotjs&logoColor=white&labelColor=0B0E13"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/mcgrapeng/Culprit?style=for-the-badge&labelColor=0B0E13&color=0E9FD8"></a>
</p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">Chinese (Simplified)</a></p>

# Culprit

**A self-hosted Kubernetes console that names the culprit, and tells you why.**

<div align="center">

https://github.com/user-attachments/assets/1bfa7f89-30ad-4d43-8534-96967ced885d

</div>

<sub>▶ **[Watch the 2-minute-47-second intro](https://github.com/user-attachments/assets/1bfa7f89-30ad-4d43-8534-96967ced885d)** — narrated in English with Chinese and English subtitles on screen. It covers the whole product: the verdict layer, live logs and the query language, history search, aggregated logs, the 38 deterministic checks, the change timeline, the evidence pack, AI models and what gets sent, the read-only MCP endpoint, sign-in, sessions, the two languages, accessibility and the architecture. **[中文旁白版 / Chinese-narration version](https://github.com/user-attachments/assets/aa631f3b-85cb-4eb4-b756-c0f85f0878e7)** is the same cut with a Chinese voice. [The 60-second demo](https://github.com/user-attachments/assets/ec167289-e925-4b80-aafe-7f2e3f0845d6) stays for the short version.</sub>

`kubectl` tells you what is happening. A dashboard tells you where it is. Culprit works out which pod is at fault, says what is wrong with it, and shows the log lines behind that claim.

It runs on your own machine and reads the kubeconfig `kubectl` already uses, so nothing is deployed into the cluster and there is no desktop client to install. It is read-only: no restart, no scale, no delete. There is no SaaS, no account and no telemetry.

[Install](#install) · [Quick start](#quick-start) · [Screens](#screens) · [The idea](#the-idea) · [AI](#ai-end-to-end) · [Comparison](#how-it-compares) · [Security](#security) · [Deploy](DEPLOY.md) · [MCP](MCP.md) · [Contributing](CONTRIBUTING.md)

> **Log analysis sends log text to the model you configure**, and that endpoint may be a public API. The panel names the model and its endpoint before anything is sent, and the server replaces suspected credentials with `***` first. Without a model configured, Culprit is a plain read-only console.

<p align="center">
  <img src="assets/screenshots/diagnosis-dark.jpeg" width="100%" alt="The pod detail page in the dark theme. On the left, the log viewer with severity chips, a JSON field filter and eight log lines. On the right, the AI log analysis panel with a root-cause answer that cites lines L3, L4 and L5, and a suggested fix.">
</p>

## News

- **[Unreleased]** The three log surfaces now agree on what their level chips mean: the same order (light to heavy), the same counts ("how many lines you will see"), and the same rule about which chips appear — a chip with no lines behind it is not rendered, and neither is one that would say the same number as "all". History search also gets the **unclassified** chip the other two surfaces had: lines whose level nobody could name are a filter of their own, not a fourth severity, and the backend now takes `level=unknown` for it.
- **[Unreleased]** The pages that answer "who is busy" now say it in numbers: the Overview draws a per-node usage chart from the Kubernetes `metrics.k8s.io` API, and the node cards and the pod detail page show what each one is using right now — CPU and memory, against their own limits. When the metrics API is not there (no metrics-server, no permission), the page says **it could not be read** instead of drawing an empty chart: zero usage and unreadable usage are two different facts.
- **[Unreleased]** All three log surfaces now answer "what does this workload keep saying?": the live panel gained **pattern clustering** — the visible lines folded into a dozen templates, each with a count, an error count and a sample, and one click to jump to the first one, show only that pattern or exclude it. It reads the **lines on screen** (after the filter), the same scope the histogram uses.
- **[Unreleased]** The log panel's virtual scrolling is **one model, separately tested**: the height bookkeeping (per-group measurements, per-kind estimates, the prefix-sum offset table) and the severity map's marks and pointer handling moved out of the 5,000-line component into pure modules (`lib/logVirtualModel.ts`, `lib/logSeverityStrip.ts`, `lib/logSeverityStripInteraction.ts`) — the three protections that only had comments guarding them (a 6px drag threshold so touching the 24px-wide map does not teleport 10,000 rows, multi-touch ownership by `pointerId`, and `pointercancel` not counting as a click) now have tests of their own. `@tanstack/vue-virtual` was evaluated and **declined**: six test files drive the panel by stubbing layout, and swapping the engine would rewrite those stubs into rect feeds while still having to re-express the follow-tail and anchor protections we already have.
- **[Unreleased]** The change timeline draws its **time density** now: a hand-drawn strip shows which stretch of time was busy, with events, rollouts and container starts in separate colours — the list tells you *what* happened, the strip tells you *when* it piled up.
- **[Unreleased]** The AI answer renders Markdown **tables** as real tables — header, column alignment and inline formatting — still built from a node tree with no `v-html` on the path.
- **[Unreleased]** History search now has the same three reading aids as the other two log surfaces: a time histogram, pattern clustering (jump / include / exclude) and query autocomplete. The histogram comes from a **server-side bucket count over the whole range** (`/logs/history/hits`), so a spike on a page you have not paged to still shows up; pattern clustering still describes the page the backend returned, and the page says which is which. With a level condition the histogram counts levels by the backend's **approximate** rules — a whole-range bucketed count cannot be refined line by line — so the page says so next to the chart, because the list below decides levels exactly. The chart also **does not report an error count**: a backend bucket count cannot know which field carries the level (many clusters only put it in the message body), so "0 errors" would be a lie — that is not "no errors", it is "not counted". The two page-level histograms count their own visible lines and keep reporting errors as before.
- **[Unreleased]** The three log surfaces now share their chips and their keyboard: the level / container / pod / field filters are one `FilterChip` component instead of fifteen copies of the same class string, and history search highlights the query and answers `/`, `n`/`N`, `j`/`k` like the live panel and the aggregated page do. The aggregated log page can export and copy what is on screen.
- **[Unreleased]** History search filters **on the server** now: level chips, JSON field chips, regular expressions and case sensitivity are conditions the backend applies, and the page can download the current page with its pod attribution intact.
- **[Unreleased]** One query, one answer: the live panel, the aggregated log page and history search now select exactly the same lines for the same query (`pod:` no longer falls back to text matching, a missing JSON field is `unknown` rather than excluded), guarded by a shared frontend/backend parity fixture. Level conditions are decided exactly by Culprit's classifier, and the page says how many lines were read and how many dropped.
- **[Unreleased]** The aggregated log page filters **on the server** now: the query you type is applied by the backend with the same query language as the log panel, and the count on screen is the number of matching lines it actually read.
- **[Unreleased]** The single-Pod log viewer now declares the **upper bound** of its time window to the model: with a closed window (`since` + `until`), the AI is told where the evidence ends instead of being told only where it starts — it no longer reads a window that ended hours ago as one that runs to now.
- **[Unreleased]** AI can fetch its own evidence: give the backend a query and a time window and it reads the cluster itself — across pods — and tells the model exactly what it searched for, what it found and what it could not read.
- **[Unreleased]** Log search gets a query language, pagination and a time-window cap that says when it narrowed the window; AI gets an evidence budget, pasted-snippet analysis and a trace-scoped entry in the log viewer.
- **[Unreleased]** A login preflight that reads as a checklist and can repair what it is allowed to repair, with every configured sign-in method selectable, including JumpServer.
- **[Unreleased]** The live panel's JSON field chips now count the **lines in front of the reader**: the field chips and the value list are computed from the current context — the search, the level filter and the selected container — like the level and container chips beside them. So a field that only appeared on rows the search removed is no longer offered (there would be nothing left to filter), and a value in the list no longer promises rows that the search had already taken away. The autocomplete suggestions deliberately still come from the whole buffer: a candidate list that shrank as you typed correctly would be no help at all.
- **[Unreleased]** The history page's level chips now say **which rows their numbers count**: the filtering runs on the server over the whole time range, while the numbers count the page on screen — so "All 500" no longer reads as "the whole range has 500 lines". The sentence names both spans and sits in the level chip row (not the whole filter row, because a field chip's number is the count of distinct values); every chip repeats it in its tooltip, and the field-value chips name the page too ("result=fail (3 lines on this page)").
- **[2026.12.21]** v3.3.2 animates the mark, moves the sign-in guide into a dialog, and guards a Unix-only import in the Teleport plugin on Windows.
- **[2026.12.21]** v3.3.1 fixes a sign-in badge that said the wrong thing and ribbons sliced by the header.
- **[2026.12.21]** v3.3.0 brings the glass shell, visible motion feedback, a hardened Teleport and session-scope flow, and a secret scan over the whole history in CI.
- **[2026.12.20]** The login limiter now counts **failed** attempts instead of attempts: a normal sign-in costs nothing, one success clears the failures before it, and a refused attempt no longer pushes the lockout further out.
- **[2026.12.20]** Signing out and signing back in no longer loses the cluster: the scope reloads, and it reloads for the person who just signed in rather than for whoever used the browser last.
- **[2026.12.18]** v3.2.7 adds a read-only MCP endpoint (13 tools), a what-changed timeline, aggregated logs for a whole workload, evidence denoising and evidence pack export.
- **[2026.12.16]** v3.2.0 makes every AI answer carry its evidence, gives nodes a verdict, and ships one Docker image for the API and the frontend.

## Install

Requirements: Python 3.13 or 3.14 (the versions CI tests), Node 22 and pnpm 9 for the frontend, or Docker 20.10+ with Compose v2 for the image. The scripts are bash, so macOS or Linux.

From source, as two processes for development:

```bash
git clone https://github.com/mcgrapeng/Culprit.git && cd Culprit
bash scripts/start.sh
```

The script creates `backend/.venv`, installs the requirements, writes `backend/.env` and `frontend/.env` if they are missing, then starts the backend on `http://127.0.0.1:8002` and the Vite dev server. Open the URL Vite prints: it takes the next free port when the default one is busy.

Already running, and you just want a restart (after changing code):

```bash
bash scripts/dev-up.sh
```

`dev-up.sh` stops the old processes, starts new ones, and prints the backend's preflight result.

> **Do not run the backend inside an agent sandbox.** The Kubernetes client talks
> over a bare TCP socket (urllib3's `PoolManager` does not read `HTTPS_PROXY`),
> while a sandbox only allows connections to its local HTTP proxy — so the
> backend starts, reports itself healthy, and still cannot reach the API
> Server. The login preflight then says "the resolver is down", pointing at
> DNS instead of at the real cause. `dev-up.sh` detects this and refuses to
> start.

As one process, with the frontend built:

```bash
bash scripts/start.sh --prod
# Open http://127.0.0.1:8002
```

As a container:

```bash
cp .env.example .env      # set API_TOKEN and KUBECONFIG_HOST_PATH
docker compose up -d
```

`bash scripts/up.sh ~/deploy/kubeconfig` does the same in one command: it generates `API_TOKEN` if the file has none, refuses a busy port and waits until the container is healthy. The container binds `127.0.0.1` only, mounts the kubeconfig read-only, and drops every Linux capability. [DEPLOY.md](DEPLOY.md) has the on-site steps, including the read-only ServiceAccount to create in the cluster.

## Quick start

1. Start Culprit and open the URL it prints. `scripts/start.sh` turns on open mode for local development (`ALLOW_OPEN_MODE=true`): no login, and a startup warning says so. Without `AUTH_PROVIDER`, `API_TOKEN` and `ALLOW_OPEN_MODE` the server refuses every API request (401) and logs what to configure — an unconfigured deployment no longer runs open by accident.
2. Pick a context in the cluster switcher. Every context in the kubeconfig is listed, and switching needs no restart.
3. Open a pod and its **Logs** tab. The stream is live, and the filter box takes queries such as `level:err container:app -healthz "connection refused"`.
4. Optional: add a model on the **AI Models** page, then press the bot button in the log toolbar. The panel shows the excerpt and where it is going before anything is sent.

## Screens

<p align="center">
  <img src="assets/screenshots/dashboard-dark.jpeg" width="100%" alt="The Overview page in the dark theme: 287 pods on 3 of 3 nodes ready, 25 warning events, the pod phase distribution (258 running, 17 pending, 12 succeeded), the two pods running now, and the three pods restarting most, with 21,320, 21,320 and 21,302 restarts. The sidebar is a 52px rail that expands on hover; the wordmark is set in a serif and the mark is the same painted one the README header uses.">
</p>

<sub>The Overview page names the pods restarting most instead of listing everything at once.</sub>

<details>
<summary>More screens</summary>

<img src="assets/screenshots/disclosure-dark.jpeg" width="100%" alt="The pod detail page with the AI panel open before sending: the disclosure line names the model gpt-4o-mini and says it goes through LiteLLM's default route, the log excerpt shows the last 8 lines and 258 characters, and the question box holds the default root-cause prompt.">

<sub>Before anything is sent: the exact excerpt, how many lines and characters it is, the model, and whether its endpoint is inside your network.</sub>

<img src="assets/screenshots/palette-dark.jpeg" width="100%" alt="The command palette open over the Overview page, listing Overview, Pods, Nodes, Services, Workloads, Ingress, Checks, Changes, Events, Favorites, AI Models and Settings.">

<sub>Every page is in ⌘K: the palette and the sidebar read one list, so a page cannot exist in one and be missing from the other.</sub>

<img src="assets/screenshots/checks-dark.jpeg" width="100%" alt="The Checks page: 12 objects checked, 0 errors, 1 warning, 0 info; one finding for the container app, 'image nginx:latest has no pinned tag'; the rule catalogue lists 38 rules.">

<sub>38 deterministic checks. Each rule is a pure function of one cluster snapshot, and no model is involved.</sub>

<img src="assets/screenshots/timeline-dark.jpeg" width="100%" alt="The Changes page with 3 changes: a BackOff event that happened 3 times, a rollout of webapp revision 7, and the api container of webapp-001 starting.">

<sub>Changes: events, rollout revisions and container starts on one time axis.</sub>

<img src="assets/screenshots/aggregate-logs-dark.jpeg" width="100%" alt="The aggregated logs page for the webapp Deployment: 2 of 2 pods with logs, two lines on one time axis, each attributed to its pod and container.">

<sub>One workload, one axis. Every line carries its pod and container, because the line that explains a failure often comes from a different replica than the one you were reading.</sub>

<img src="assets/screenshots/dashboard-light.jpeg" width="100%" alt="The Overview page in the light theme, with the same content as the dark one.">

<sub>The light theme is a second set of tokens, not an inversion.</sub>

</details>

<details>
<summary>The Chinese interface</summary>

The Chinese interface is not a translation of the English one: its sidebar labels are Chinese, so they fall back to Songti SC, and the naming reads what a resource points at rather than what the API calls it.

<img src="assets/screenshots/dashboard-zh-dark.jpeg" width="100%" alt="The Chinese Overview page in the dark theme: 287 pods on 3 of 3 nodes ready, 25 warning events, the pod phase distribution (258 running, 17 pending, 12 succeeded), the two pods running now, and the three pods restarting most, with 21,320, 21,320 and 21,302 restarts. The sidebar is a 52px rail that expands on hover, with the language switch at its foot.">

<sub>The Chinese interface: the sidebar's labels are Chinese, so they fall back to Songti SC — and `:lang(zh) .font-menu` puts the whole column in that one face.</sub>

<img src="assets/screenshots/palette-zh-dark.jpeg" width="100%" alt="The command palette open over the Chinese Overview page. Every entry is one Chinese label, naming what the resource points at rather than its API name.">

<sub>One list, two languages. The English column names the resources (Pods, Ingress, Changes); the Chinese column names what they point at.</sub>

<img src="assets/screenshots/diagnosis-zh-dark.jpeg" width="100%" alt="The AI log analysis panel in the Chinese interface: 8 log lines on the left, and on the right an answer in three parts — root cause, evidence and suggested fix — with the three cited lines (connection refused, retry failed, giving up) carrying L3, L4 and L5 reference badges.">

<sub>The answer is Chinese too. Only the cited log lines stay in the original, because they are literal lines of the log and a translation would not match what the reference points into.</sub>

<img src="assets/screenshots/disclosure-zh-dark.jpeg" width="100%" alt="The Chinese pod detail page with the AI panel open before sending: the disclosure line names the model gpt-4o-mini and says it goes through LiteLLM's default route, the log excerpt shows the last 8 lines and 258 characters, and the question box holds the default root-cause prompt.">

<img src="assets/screenshots/checks-zh-dark.jpeg" width="100%" alt="The Chinese Checks page: 12 objects checked, 0 errors, 1 warning, 0 info; one finding for the container app, 'image nginx:latest has no pinned tag'; the rule catalogue lists 38 rules.">

<img src="assets/screenshots/aggregate-logs-zh-dark.jpeg" width="100%" alt="The Chinese aggregated logs page for the webapp Deployment: 2 of 2 pods with logs, two lines on one time axis, each attributed to its pod and container.">

<img src="assets/screenshots/timeline-zh-dark.jpeg" width="100%" alt="The Chinese Changes page with 3 changes: a BackOff event that happened 3 times, a rollout of webapp revision 7, and the api container of webapp-001 starting.">

</details>

## The idea

Kubernetes' own fields can be wrong for the question you are asking. `status.phase` reports `Running` for a pod whose container is in `CrashLoopBackOff`, because phase describes the pod, not the container. A dashboard that prints fields prints the wrong answer in exactly the case you opened it for.

Culprit computes a verdict from the container states, their reasons and the restart count, and shows that verdict everywhere: in the list, on the detail page, on the node page, and in the facts sent to the model. One function decides, so a row cannot say two things at once. A pod that restarted 21,320 times is still `Running`; Culprit marks it "needs a look" rather than "broken", because it has not failed.

The second rule is that a refusal is not an empty list. "Nothing here", "you may not read this" and "the read failed" are three different facts, and only the first is about the cluster. Every page whose read the cluster's access control can filter says which one it is showing.

The third rule is that the console is read-only. It never writes to your cluster; the only thing it writes is its own favourites and settings.

| Question | What the API field says | What Culprit says |
|---|---|---|
| Is this pod OK? | `status.phase: Running`, also for a container in `CrashLoopBackOff` | a verdict from container state, reason and restarts: broken, needs a look, or nothing to report |
| Why is this Service unreachable? | `spec.selector`, `spec.ports` | how many ready endpoints are behind the selector, or that the Endpoints could not be read |
| Is this rollout finished? | `status.replicas`, `status.updatedReplicas` | ready against desired, and whether the updated batch is stalled |
| What changed since yesterday? | the current replica count, with no history | events, ReplicaSet revisions and container starts on one time axis |
| What did we not see? | an empty list | "could not be read", named |

## What it does

| Area | What you get |
|---|---|
| Triage | An Overview that names the pods restarting most, the warning count and the phase distribution. Three table densities. |
| Verdicts | One function decides whether a pod is broken, needs a look, or has nothing to report. Nodes, Services, workloads, Ingresses, PVCs and HPAs each get a verdict for the question they answer. |
| Logs | A live SSE stream of every container in the pod, init containers included, with ANSI colour, folding of repeated lines, download, and a time window from 5 minutes to 24 hours or all of it. Four streams per session; a keepalive every 15 s. |
| Finding a line | A query language in the filter box (`level:err container:app -healthz "connection refused"`), with autocomplete learned from the lines on screen (fields, values, containers, replicas, trace ids), regex and case switches (both pushed to the server too), an n/N counter that walks the hits, a time histogram of log volume, a trace panel and a severity strip. |
| History search | The same query language against a log backend you already run, with pagination. A window wider than 30 days is narrowed, and the response says what it narrowed from. No backend configured reads as "unavailable", never as zero rows. **Server-side filtering**: level chips, JSON field chips, regular expressions and case sensitivity are conditions the backend applies — not a predicate over the one page on screen, because the axis is the whole namespace. **Level conditions are approximate on the log backend**: the backend over-reads, the lines are decided exactly by Culprit's classifier, and the response reports how many were read and how many were dropped — shown next to the results, not hidden. The query language is the *same* one the live panel uses (one shared parity fixture guards both sides). Download the current page with its attribution intact (which replica wrote which line). |
| Checks | 38 deterministic rules over one cluster snapshot: no probes, `latest` tags, a single replica with no PDB, a selector that matches nothing, a deprecated API still served. No model is involved. |
| What changed | Events, rollout revisions and container starts on one time axis. |
| Aggregated logs | One workload's pods on one axis, every line attributed to its pod and container. Windowed rendering up to 5000 lines across 40 pods, `pod:`/`trace:` (shared cross-line UUID)/severity/JSON-field queries, `since` time windows, trace bars and trace list, and multi-line selection straight into AI. **Log patterns**: the visible lines clustered into templates with counts and error counts, one click to filter for or against a pattern. **Line detail** shows the neighbouring lines (grep -C) and offers field include/exclude. **Time histogram** of log volume; clicking a bucket jumps to it. The query runs **on the server**: the backend applies the same query language, regex and case sensitivity included, and reports the count of matching lines it actually read. **Live follow** (`GET /logs/aggregate/stream`, a default-off toggle): new lines stream in for every matched pod, merged and re-sorted into the axis; the same selector, level/query/container semantics and masking apply. |
| Evidence pack | One incident as a single HTML file that opens offline. |
| AI | Any model through LiteLLM (including custom OpenAI-compatible gateways), for pod logs/events, aggregated or selected log fragments, a pasted snippet, nodes, and Service, Ingress, workload replica, PVC and HPA state (resource evidence assembled live on the server). **Every analysis route streams** (pod facts, node, resource, snippet, log lines) with the same SSE frame contract. **Server-side retrieval**: give the backend a query and a time window and it fetches the evidence itself — across pods, masked and budgeted exactly like the on-screen lines. Line citations, a disclosure before sending, and server-side masking, denoising and budgeting. |
| MCP | 13 read-only tools at `POST /mcp`; what you can read is decided by the cluster. |
| Access | No permission system of its own: what you can read comes from the cluster's kubeconfig or Teleport role. Three sign-in methods. |
| Languages | English and Chinese interfaces, chosen by the browser and switchable from the sidebar. 41 Kubernetes terms explained inline, in both. |
| Accessibility | axe-core scans 8 pages in light and dark, on desktop and mobile; any `critical` or `serious` violation fails the build. A separate spec drives a real keyboard to prove focus is never left under a sticky header. |

### Two languages, and what follows from that

English and Chinese are equal here, not one a translation of the other. The
interface follows the language you chose — **including the numbers and the
dates**. A Chinese interface renders the same date as a Chinese month and day
and the same counts with the separators that language uses; an English one
renders them its own way. Neither follows the machine's locale settings.

Switching the language changes the words *and* the numbers and dates: the
separator between log days, the timestamps in the log table, and every count
you see are all rendered in the interface's language. That is deliberate —
the whole interface is one voice — and it happens immediately, without a
reload.

### Keyboard

| Keys | Does |
|---|---|
| `⌘K` / `Ctrl+K` | Command palette: every page, pods, actions |
| `g` then `d` `p` `n` `e` `f` | Overview, Pods, Nodes, Events, Favorites |
| `?` | The shortcuts panel |
| In the log panel: `f` `/` | Focus the search |
| `e` | Only what needs attention |
| `n` `N` | Next, previous search hit |
| `g` `G` | Next, previous error |
| `j` `k` | Line by line |
| `p` `c` | Pause the stream, clear it |

## AI, end to end

Add a model on the **AI Models** page. The provider list is OpenAI, Anthropic, Azure, Gemini, Ollama and DeepSeek, and the base URL can be any OpenAI-compatible endpoint. Switching models is a UI action, with no restart. The API key is encrypted at rest with `SECRET_KEY`, or with a generated key in `data/.secret_key`.

The panel opens from the bot button on a pod, or from a node card. A question always arrives with evidence:

- A pod's logs: its last 100, 200 or 500 lines. You choose how much to send.
- A pod's events: reason, message, count and time, sent as events rather than as log lines.
- A node: its facts, namely status, why it is not ready, resource pressure, CPU and memory headroom, pod density. The backend assembles them from the same verdict the node page shows.
- A pasted snippet, when the text belongs to no pod at all: the prompt says so, so the model does not guess which pod it came from.

What is sent is the filtered view you opened the panel with. Refine the filters and the excerpt follows; select lines and it is only those lines. Filter to one trace and the panel offers to analyse that trace. Leave the question empty for the default root-cause pass, or ask about a time window, one error, one trace.

Before the request leaves, the server does three things to the excerpt and reports the counts:

1. Masking. Known credential prefixes, JWTs, a password inside a URL, `password=` / `token=` pairs and PEM blocks become `***`. The rules are narrow on purpose: a false positive turns a whole line into `***`, and the model can then say nothing about it.
2. Denoising. Adjacent repeated lines fold into one line with a count. On a real cluster this took 518 lines to 197.
3. Budgeting. The excerpt is trimmed from the front to fit a token budget derived from the model's context window (window minus the output reserve and prompt overhead, capped at 8,000 tokens), keeping the newest lines, and the panel says how many it dropped. Tokens are estimated conservatively per character — one token per CJK character, one per three Latin characters — because the same character count costs two to three times more in Chinese logs. A single line over budget is truncated with a visible marker rather than dropped. Each provider carries its own window: set it by hand, or leave it blank and the server looks it up in the bundled model catalog (8,192 fallback).

The answer streams as it is written, and the panel judges the stream by idleness rather than by total time: a long analysis that keeps writing is not a timeout. Every log line the model quotes verbatim becomes a badge (`L42`) that jumps the log panel to that line. The match is exact, so a quoted line is either in the excerpt or it is not a badge. The footer names the model, how long the answer took, and when the context was sampled.

## How it compares

| | `kubectl` | Kubernetes Dashboard | Headlamp | Lens | k9s | Culprit |
|---|---|---|---|---|---|---|
| Where it runs | your terminal | inside the cluster | in a cluster, or as a desktop app | desktop app | your terminal | your machine, in a browser |
| Needs in the cluster | nothing | a deployment in every cluster it shows | a deployment, or nothing on the desktop | nothing for basic access | nothing | nothing |
| Writes to the cluster | yes | yes | yes | yes | yes | no |
| Account required | no | no | no | Lens ID | no | no |
| Licence | Apache-2.0 | Apache-2.0 | Apache-2.0 | commercial; the open-source edition is retired | Apache-2.0 | Apache-2.0 |

Culprit does not replace `kubectl`; it sits on top of the same kubeconfig. k9s is the fastest way to work in a terminal, and Headlamp and Lens manage resources as well as showing them. The difference is the diagnosis layer: a verdict instead of the raw `phase`, a refusal instead of an empty list, and AI answers that cite the log lines they rest on.

The Kubernetes Dashboard was archived in January 2026, and the Kubernetes project has published guides for moving to Headlamp. Its shape is the one Culprit avoids: it has to be deployed into every cluster it shows, so reading one log line from a cluster someone else administers starts with a change request.

## Authentication

Three sign-in methods are supported:

| Method | Set | What it means |
|---|---|---|
| Cluster-native credentials | `AUTH_PROVIDER=credentials` | Sign in with what the cluster itself accepts: paste a kubeconfig (certs / token / exec credential plugin / account + password), or give an API server with a bearer token, or with an account and password. Per session, never logged, never falling back to the operator's kubeconfig. |
| Teleport | `TELEPORT_PROXY`, `TELEPORT_AUTH`, `AUTH_PROVIDER=teleport` | Each browser session runs its own `tsh login` and gets its own kubeconfig. Real per-user RBAC. On a cluster that signs in through OIDC / SAML / GitHub, leave `TELEPORT_AUTH` alone and paste an **identity file** instead of a password (open the field under Advanced): run `tsh login --format=file -o identity.tar` on your own machine and paste the file's contents. Culprit then never runs `tsh login` — no browser ceremony. The file is written into the session directory with mode 0600 and removed with the session. |
| JumpServer | `AUTH_PROVIDER=jumpserver` | Plugin package [`plugins/culprit-auth-jumpserver`](plugins/culprit-auth-jumpserver): sign in with your JumpServer account (plus a one-time code when MFA is on), then a **connection token** takes you into that k8s asset's KoKo session. The ServiceAccount token never leaves JumpServer. Read-only: the bridge only forwards GET. Selectable on the sign-in page alongside the other configured methods. |

Two deployment forms are not sign-in methods: **open mode** (leave `AUTH_PROVIDER` and `API_TOKEN` empty **and** set `ALLOW_OPEN_MODE=true` — no login, reads the server's kubeconfig; without that flag the server refuses every request) and **`API_TOKEN`** (an `Authorization: Bearer` gate for scripts; it decides who may enter, not what they may see). Open mode and the server's kubeconfig share one Kubernetes identity; for per-user RBAC use one of the three methods above.

To plug in your own method, point `AUTH_PLUGIN_FILE` at one file implementing `AuthPlugin` (no packaging, no `pip install` — add it to `AUTH_PROVIDERS` and it shows up on the sign-in page), or install a pip package that declares a `culprit.auth` entry point: see [`backend/examples/auth_plugin_example.py`](backend/examples/auth_plugin_example.py). A file that fails to load is logged and skipped — it never takes the sign-in page down, and the other configured methods keep working.

### Preflight

Before you sign in, the login page checks the method you picked and says what is missing: whether the API server is reachable, whether plain HTTP is allowed, whether the exec credential plugin a kubeconfig names is on the machine. A failing item shows the fact and the next step; passed items fold into one muted line.

When the server can repair a failing item, the panel offers to do it: Teleport fills a missing proxy or `tsh` path and never overwrites a value you already set; credentials turns on the private-network and plain-HTTP switches and allowlists an exec plugin directory that already exists. Only a whitelist of keys can be written, and credentials never can.

`POST /auth/preflight/prepare` is reachable before sign-in and changes server configuration, so it answers only to loopback callers or callers that are already signed in. Behind a reverse proxy it refuses with a 403 and says why.

### JumpServer plugin (`AUTH_PROVIDER=jumpserver`)

It is a separate pip package registered through the `culprit.auth` entry point, not a built-in registry entry:

```bash
cd backend && source .venv/bin/activate
pip install ../plugins/culprit-auth-jumpserver     # or: pip install . inside the plugin directory
# then .env: AUTH_PROVIDER=jumpserver
```

At sign-in you give the JumpServer URL and your account password (plus a one-time code when MFA is on). When you pick a cluster the plugin:

1. lists your Kubernetes assets with `GET /api/v1/perms/users/my/assets/?protocols=k8s`;
2. picks an account with the `connect` action and a stored secret, creates a **k8s-protocol connection token** (`connect_method=web_cli`), and walks the token's ACL steps (reason / MFA / login review);
3. logs into KoKo with that token (SSH username `JMS-<token id>`, password `<token value>`) to open the asset's k8s session;
4. turns the in-session `kubectl` proxy into a **loopback-only** HTTP bridge, and hands Culprit a kubeconfig pointing at `http://127.0.0.1:<random port>`.

The ServiceAccount token therefore stays inside JumpServer / KoKo the whole time: Culprit never reads it, never writes it to disk and never sends a request with it. The bridge forwards `GET` only — every other method is a 405 locally. KoKo's host key is verified unless you paste a `known_hosts` line or explicitly opt out.

**Known limits**: the `face`, `face_online` and `push_account` ACL steps are not supported and fail with an honest message; JumpServer's login/connection review has to be approved in the JumpServer web UI (the login request waits up to 45 s, inside the frontend's 90 s budget).

**Culprit has no permission system of its own.** It is self-hosted and single-user: whoever signs in owns the machine, and what they can read from the cluster is decided by the cluster itself (kubeconfig credentials, a Teleport role's `kubernetes_resources`, the ServiceAccount behind a bearer token). A refusal from the cluster is the only refusal there is — reported as such, never passed off as "this cluster has none".

Cloud kubeconfigs with exec credential plugins (EKS, GKE, AKS, Teleport) work through the credentials plugin. The plugin binaries must be on the machine that runs Culprit, and only an allowlist of plugin names is accepted; a shell is never run as a credential plugin.

### What a session owns

A session is more than a cookie. It owns a private `0700` directory holding that user's kubeconfig, a Kubernetes client pool entry holding live credentials for it, and a set of cached reads keyed by the session token. **All three die with the session** — by logout, by TTL expiry, or by being pushed out when the session count reaches `MAX_SESSIONS` (256).

That matters for a laptop left running: Culprit is built to be self-hosted on one machine for weeks, where sessions come and go all day, and a session that outlives its owner leaves a kubeconfig on disk and live credentials in a connection pool.

Two rules follow from it, and both are enforced in the code:

- **A second login revokes the first.** A browser that signs in again still holds the previous session's cookie. The new cookie replaces it in the browser, so the old session becomes unreachable — but it is not gone, and it would live until its 12-hour TTL with a live kubeconfig on disk. Culprit revokes it instead. The revocation happens *after* the new login succeeds: a mistyped password must not take down the session you are currently using.
- **A cluster selection belongs to an identity, not to a browser.** The chosen cluster is stored per identity, so the next person to use the same browser does not inherit a cluster their own session cannot resolve. The identity is the one the authentication plugin asserted — a fact — not the name typed into the form.

Logging out clears the scope too: the cluster list and namespaces on screen belong to the session that is ending, so they are wiped before the browser moves on. A selection that survives logout would leave the next reader with a cluster their session cannot open (409 on every page).

### The login limiter counts failures, not attempts

The limiter counts **failed** attempts, not attempts. That is the opposite of what it sounds like, so it is worth spelling out.

It exists to slow down someone **guessing passwords**. A login that succeeds is not a guess, and charging it against the budget locked out readers who were simply using the product: the tenth legitimate sign-in in five minutes got a 429, and nothing about the deployment said why.

What it does now:

- **Ask before the attempt.** The request checks whether this IP is already over its budget; if so it is refused with a 429 without reaching the authentication plugin.
- **Count only real failures.** A wrong password, or a plugin that raised, is what costs a slot.
- **One success clears the slate.** Whatever failures came before it stop counting.
- **A refused attempt does not count.** Otherwise every retry pushes the window out by another five minutes — that is not a rate limit, it is a permanent lockout.

The numbers: ten **failed** attempts per client IP per five minutes; the eleventh attempt is refused.

The limiter counts per client IP, so behind a reverse proxy set `TRUSTED_PROXY_IPS` to the proxy's address (see **Security** below). Otherwise every user shares one bucket and none of them ever reaches their own budget.

## Security

- Read-only. No code path in `backend/app` calls a mutating Kubernetes API, and a test fails the build if one appears. A second test scans the MCP tool list for write verbs. Favourites and settings are written to Culprit's own SQLite file.
- No telemetry. Outbound traffic goes to the API servers in your kubeconfig, to the credential plugins that kubeconfig names, to the model you configure, and to a historical log backend if you set one. Culprit's own code makes no other request: fonts are self-hosted, and there is no CDN, analytics or update check.
- Model endpoints. A model's base URL must be HTTPS. Plain HTTP is accepted only for a loopback address, unless the operator sets `AI_ALLOW_INSECURE_API_BASE`. Metadata and link-local addresses are refused.
- Request bodies. Bodies are capped at the ASGI layer, before a route reads them: 256 KiB for `/api/v1/auth/*`, which is reachable before sign-in, and 128 MiB elsewhere. Request bodies are never decompressed, so there is no decompression bomb.
- Sessions. The cookie is `HttpOnly` and `SameSite=Strict`, and `Secure` when the request is HTTPS. Per-session credentials live in a `0700` directory, are never written to the database or the logs, and are removed on logout. Everything a session owns — that directory, its Kubernetes client pool entry, its cached reads — goes with it, whether it ends by logout, by TTL expiry (12 hours), or by being pushed out at `MAX_SESSIONS` (256).
- Login rate limit. Ten failed attempts per five minutes per client IP — a login that succeeds costs nothing, and it clears whatever failures came before it. Behind a reverse proxy, set `TRUSTED_PROXY_IPS` to the proxy's address, or every user shares one bucket. Never `*`: any client could then forge `X-Forwarded-For`.
- The image. It runs as a non-root user with a read-only root filesystem, mounts the kubeconfig read-only, keeps SQLite on a volume, declares a health check and shuts down on SIGTERM. The only writable paths are that volume and a tmpfs `/tmp`. Compose binds `127.0.0.1`, drops every Linux capability and refuses to start without `API_TOKEN`.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Architecture

Hexagonal. `domain/` and `application/` never import `kubernetes` or `litellm`; everything crosses a port declared in `application/ports/`. To add an auth provider, a model or a log source, implement the adapter in `infrastructure/` and register it. A test enforces the import rule.

```mermaid
flowchart TB
  subgraph Browser["Browser · Vue 3"]
    UI["shadcn-vue · Pinia · Router"]
  end

  subgraph Edge["Interface · HTTP + SSE"]
    API["FastAPI routers · DTOs · auth"]
    SSE["SSE routes · log streaming"]
    MCP["MCP · 13 read-only tools"]
  end

  subgraph App["Application · use cases"]
    UC["commands · queries"]
    PK["port: Kubernetes"]
    PL["port: AI providers"]
    PS["port: favourites"]
  end

  subgraph Dom["Domain · pure"]
    ENT["entities · value objects · verdicts · checks"]
  end

  subgraph Infra["Infrastructure · adapters"]
    K8S["multi-context Kubernetes pool"]
    LLM["LiteLLM · any provider"]
    DB[("SQLite")]
    AUTH["auth plugins · per-session kubeconfig"]
  end

  UI <-->|"axios · types generated from OpenAPI"| API
  UI <-->|SSE| SSE
  API --> UC
  SSE --> UC
  MCP --> UC
  API --> AUTH
  UC --> ENT
  UC --> PK & PL & PS
  PK -. implemented by .-> K8S
  PL -. implemented by .-> LLM & DB
  PS -. implemented by .-> DB
```

Backend: FastAPI, Pydantic v2, kubernetes-python, LiteLLM, SQLAlchemy (async, aiosqlite), structlog. Frontend: Vue 3, Vite, Tailwind CSS, shadcn-vue, Pinia, axios. Tests: pytest, Vitest, Playwright, axe-core.

## Development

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

Every push and pull request runs four jobs:

| Job | Command | Gate |
|---|---|---|
| backend tests | `pytest -q --cov=app` | Python 3.13 and 3.14 |
| frontend | `pnpm exec vitest run --coverage`, then `pnpm exec vue-tsc --noEmit` | coverage thresholds (68/71/57/55), types clean |
| secret scan | `gitleaks git` over the full history | nothing outside the frozen baseline of test fixtures |
| e2e | `pnpm exec playwright test` | Chromium against a live backend and two fake API servers; the generated OpenAPI types must match the live spec |

The screenshots in this README are generated, not taken by hand: `cd frontend && pnpm build && pnpm exec playwright test --config=playwright.shot.config.ts` captures them from the same mock data the e2e suite uses — serve the build with `pnpm preview` and point the spec at it with `SHOOT_BASE` — then `sips -Z 1440 -s format jpeg -s formatOptions 80` turns them into the JPEGs in `assets/screenshots/`. It captures both languages; `SHOT_LOCALES=en-US` narrows it to one. Run it after a change to the interface, or the README starts describing a product that no longer exists.

<details>
<summary>Project layout</summary>

```text
Culprit/
├── backend/                   FastAPI · hexagonal architecture
│   ├── app/
│   │   ├── application/       use cases + ports
│   │   ├── domain/            entities · value objects · verdicts · checks
│   │   ├── infrastructure/    adapters: ai · auth · crypto · k8s · logs · persistence
│   │   └── interface/         api/v1 routers · mcp
│   ├── tests/                 pytest — unit + integration
│   └── requirements.txt
├── frontend/                  Vue 3 · Vite · Tailwind CSS · shadcn-vue
│   ├── src/
│   │   ├── components/        ui/ · layout/ · common/ · log/ · ai/
│   │   ├── views/             16 pages
│   │   ├── composables/       data fetching · log stream · keyboard
│   │   ├── domain/            pure services
│   │   ├── i18n/              en-US · zh-CN
│   │   └── api/               axios endpoints + generated OpenAPI types
│   └── e2e/                   Playwright — mocked UI specs + live-backend specs
├── assets/                    brand SVGs (generated) · brand fonts · README screenshots · demo video
├── scripts/                   start.sh · up.sh · gen-brand-assets.py
├── Dockerfile · docker-compose.yml · DEPLOY.md
├── DESIGN.md · PRODUCT.md     design system and product position
├── MCP.md · SECURITY.md · CONTRIBUTING.md
└── LICENSE                    Apache-2.0
```

</details>

## Contributing

Culprit has one maintainer. Issues and pull requests of any size are welcome: a bug report, a doc fix, a test, a provider adapter.

[CONTRIBUTING.md](CONTRIBUTING.md) covers setup, what CI runs, and the rules the code depends on. `master` is protected, so a change lands through a pull request. For anything security related, read [SECURITY.md](SECURITY.md) instead of opening an issue.

Per-package guides: [backend/README.md](backend/README.md) · [frontend/README.md](frontend/README.md) · [frontend/e2e/README.md](frontend/e2e/README.md) · [MCP.md](MCP.md) · [DEPLOY.md](DEPLOY.md)

## Trademarks

Kubernetes® is a trademark of The Linux Foundation. See the [LF trademark list](https://www.linuxfoundation.org/legal/trademarks).

Culprit is not affiliated with or endorsed by The Linux Foundation, Mirantis, the k9s project, or any model provider named here. Kubernetes, Headlamp, Lens, k9s, OpenAI, Anthropic, Azure, Gemini, Ollama and DeepSeek are named only to describe compatibility and comparison.

## License

Apache License 2.0. See [LICENSE](LICENSE).

The three faces in `assets/fonts/` are separate works under the SIL Open Font License 1.1: [DM Serif Display](assets/fonts/OFL-DMSerifDisplay.txt), [Kaushan Script](assets/fonts/OFL-KaushanScript.txt), and [Bodoni Moda](assets/fonts/OFL-BodoniModa.txt). The first two are used to draw the wordmark and the tagline as outlines; the SVGs carry no font dependency.

The app self-hosts the same faces it uses: Bodoni Moda for the sidebar menu, DM Serif Display for the wordmark, and Geist for everything else. All of them are served as woff2 subsets from `frontend/public/fonts/`, so an air-gapped install pulls no font from a CDN.

Bodoni Moda and DM Serif Display are Latin-only — neither has a CJK glyph. The menu is where that shows: its labels are Chinese in the Chinese interface, so they fall back to Songti SC, and the rule `:lang(zh) .font-menu` puts the whole column in that one face rather than letting a stray Latin word keep the didone next to the Chinese.
