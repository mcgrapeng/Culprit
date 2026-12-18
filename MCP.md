# 只读 MCP 端点

Culprit 暴露一个 **只读** 的 MCP 服务端（Model Context Protocol），让外部
agent（Claude Code、Codex、Gemini 等）能读到你在这个控制台里能读到的同一份
东西 —— 同一个判定、同一套权限、同一份「读不到 ≠ 没有」。

## 它是什么 / 不是什么

- **是**：13 个只读工具（下面有清单），每个背后就是一个既有的 use case，
  权限码与 HTTP 路由一字不差。
- **不是**：没有任何写工具。没有 restart、没有 scale、没有 delete、没有
  apply。只读是产品边界，不是"还没做"——有一条测试按工具名扫写动词。

## 连接

端点：`POST <你的 Culprit 地址>/mcp`

传输是 MCP 的 **Streamable HTTP**（无状态 —— 服务端不发 `Mcp-Session-Id`，
因为这里确实没有每会话状态可存：身份来自 cookie 或 Bearer，kubeconfig 来自
session 对象，两者在请求里就能解析）。

### 认证

与浏览器的 `/api/v1` 完全同一套：

- **会话 cookie**（`culprit_session`）—— 浏览器登录后拿到的那个；在
  Culprit 里登录过的客户端可以照原样用。
- **`Authorization: Bearer <API_TOKEN>`** —— 在 `backend/.env` 里配了
  `API_TOKEN` 之后可用（脚本 / 宿主绑定访问）。
- **开放模式**（既没配 auth provider 也没配 `API_TOKEN`）—— 本地开发默认，
  不需要凭证。

未认证的请求得到 `401`，响应体是 JSON-RPC error 信封（这样 MCP 客户端能看懂，
curl 也能看懂）。

### 客户端配置示例

`claude_desktop_config.json` 或等价的 MCP 配置：

```json
{
  "mcpServers": {
    "culprit": {
      "type": "http",
      "url": "http://127.0.0.1:8002/mcp",
      "headers": {
        "Authorization": "Bearer <你的 API_TOKEN>"
      }
    }
  }
}
```

本地开发（开放模式）不带 `headers` 即可。

### Origin 校验

MCP 规范要求校验 `Origin` 头（防 DNS rebinding —— 一个网页可以让浏览器去连
`localhost` 上的 MCP 端点）。这里的判据与 CORS 配置同源：`CORS_ORIGINS` 里
的、匹配 `CORS_ORIGIN_REGEX` 的、或者与请求 Host 同源的都放行；不合法 → 403。
**不带 `Origin` 头的客户端（curl、脚本）直接放行** —— 那不是攻击面。

## 工具

| 工具 | 权限码 | 读什么 |
|---|---|---|
| `cluster_overview` | `pods.read` | Pod 计数、判定桶、告警、节点就绪数、命名空间数 |
| `list_pods` | `pods.read` | Pod 列表 + 判定（可按 status/error 筛） |
| `get_pod` | `pods.read` | 一个 Pod 的详情 |
| `list_workloads` | `workloads.read` | Deployment / StatefulSet / DaemonSet / ReplicaSet |
| `list_services` | `services.read` | Service + endpoint 计数 + 判定 |
| `list_ingresses` | `ingresses.read` | Ingress + 入口地址 / class / host |
| `list_pvcs` | `pvcs.read` | PVC + 绑定状态 |
| `list_hpas` | `hpas.read` | HPA + 副本数与指标可用性 |
| `run_checks` | `checks.read` | 确定性检查器发现 + 完整规则目录 |
| `list_events` | `events.read` | Kubernetes 事件 |
| `list_nodes` | `nodes.read` | 节点状态、条件、压力 |
| `list_namespaces` | `namespaces.read` | 命名空间 |
| `read_pod_logs` | `pods.logs` | Pod 日志（**服务端脱敏**） |

每个 `list_*` 都接受 `context`（kubeconfig 上下文）与 `namespace`；多数还接受
`status` / `search` / `sort` / `dir`（与对应 HTTP 端点同名同义）。

### 判定从哪来

**后端算好的。** 工具返回的 `verdict_tone` / `verdict_issue` /
`verdict_unknown_dimensions` 与界面显示的是同一份（`domain/services/*_verdict.py`
是唯一实现）。agent 读字段，不自己判——这与前端同一条纪律。

### 「读不到」不是「没有」

工具返回里的 `null` 就是 **读不到**，不是 0，也不是空数组。例如：

- `endpoint_count: null` —— 没读到 Endpoints（权限 / 接口失败）；`0` 才是
  「确实没有就绪地址」。
- `current_replicas: null` —— 没读到副本数；`0` 才是「确实是 0 个副本」。
- `deprecated_api_served: null` —— discovery 失败了；空数组才是「没有废弃 API」。

agent 拿到 `null` 应该去查原因，而不是当成「没有问题」。

### 日志脱敏

`read_pod_logs` 在**服务端**遮蔽疑似凭据（云密钥前缀、JWT、Bearer /
Basic、URL 里的凭据、常见的 `password=` 键值对、PEM 块），并把遮蔽处数放在
`redacted_count` 里。这与 `POST /ai/analyze` 是同一条纪律 —— 客户端能改，
所以遮蔽不能交给客户端做。

脱敏规则刻意窄（假阳性会让整行变 `***`，模型什么也推不出来），并且是幂等的
（再遮蔽一遍不会翻倍计数）。

## 错误分两档

- **协议级错误**（JSON-RPC `error`）：请求本身坏了 —— JSON 解析不了
  （`-32700`）、不认识的 method（`-32601`）、不认识的 tool 或参数形状不对
  （`-32602`）。
- **工具执行错误**（`result` 里 `isError: true`）：工具跑起来之后失败了 ——
  **没有权限**、对象不存在、apiserver 报错、会话还没选集群。**必须在 result
  里**，否则模型看不到发生过错误，也就无法自我修正（规范明确要求）。

缺必填参数属于工具执行错误（模型能看到并改正），不认识的 tool 属于协议级错误
（那不是模型能改的事）。

## 自己试一下

```sh
# 握手
curl -s -X POST http://127.0.0.1:8002/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'

# 列出工具
curl -s -X POST http://127.0.0.1:8002/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'

# 跑检查器
curl -s -X POST http://127.0.0.1:8002/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"run_checks","arguments":{}}}'
```

## 为什么手写而不是引官方 SDK

官方 `mcp` 包要进 `requirements.txt`（CI 只装那一份），而这里只用到三条：
`initialize`、`tools/list`、`tools/call`。为这三条给默认安装引入一串传递
依赖，代价与收益不成比例 —— 与历史日志后端走普通 HTTP 是同一个选择。
实现只有两个文件：`app/interface/api/mcp/protocol.py`（纯函数信封）与
`app/interface/api/mcp/tools.py`（工具表）。
