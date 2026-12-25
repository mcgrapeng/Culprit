# 现场接入客户集群 —— FDE 部署指南

> 面向在**客户现场**把 Culprit 接进一个集群的同事。
> 目标：一条命令接进去，看得到东西，坏了能查，交得走。

---

## 三条命令

```bash
cp .env.example .env
$EDITOR .env                     # 填 API_TOKEN 与 KUBECONFIG_HOST_PATH
docker compose up -d
```

浏览器打开 `http://localhost:8002`。

就这样。现场不需要装 Python、不需要装 Node、不需要配 Ingress、不需要改客户
的集群。

---

## 一条命令（推荐）

```bash
bash scripts/up.sh ~/deploy/kubeconfig
```

同一个流程，但不靠手：

| 它做的事 | 手写那版会怎么错 |
|---|---|
| `API_TOKEN` 为空时生成一个写进 `.env` | 忘了填 → compose 报 `set API_TOKEN`，或者填了个弱密码 |
| 校验 kubeconfig 文件存在且可读 | 路径打错 → 容器起来了但读不到集群，比没起来更难查 |
| 把**生效的**路径写回 `.env` | 参数写对了但 `.env` 还是旧路径 → compose 挂的是另一个 |
| 先看端口被谁占着 | compose 自己报错是创建容器之后的事，现场看到的是「上去又退出」 |
| 等 `healthy` 再返回，并打印退出码 | 起完就走，不知道到底好了没有 |

路径的优先级是 **参数 > `KUBECONFIG_HOST_PATH` > `.env`**。
（`.env.example` 自带的 `./deploy/kubeconfig` 是个默认值；若它优先于参数，
「按提示传一个路径」永远不会生效。）

它 **不**做这些：

- **不建 ServiceAccount** —— 那要在客户集群上跑三条 kubectl（第一步），
  需要集群凭证，而脚本只碰本机文件与 Docker。
- **不重写已有的 `.env`** —— 已填的令牌与配置原样保留，可反复跑。
  （只补空掉的必填项；权限设成 600。）
- **不改 `.env` 之外的任何文件**。

退出码：`0` 已 healthy、`1` 端口被占 / compose up 失败 / 容器没起来、
`2` 缺 docker 或 kubeconfig 不可读、`3` 起来了但不健康或等健康超时。

---

## 前置条件

| 需要 | 说明 |
|---|---|
| Docker | 20.10+ ，带 `compose` v2 |
| 客户集群的 kubeconfig | **只读** ServiceAccount（见下） |
| 一个端口 | 默认 8002，可改 |

不需要 root。不需要改客户的集群（除了下面那三行创建 ServiceAccount 的命令）。

---

## 第一步：客户集群上准备只读凭证

Culprit **只读**客户集群 —— 代码里没有任何一条路径调用会改动集群的
Kubernetes API。但凭证本身也不该带写权限：万一哪天有漏洞，爆炸半径应该是 0。

```bash
mkdir -p deploy

# 只读的 ClusterRoleBinding —— view 是 Kubernetes 内置的只读角色
kubectl create serviceaccount culprit-readonly -n default
kubectl create clusterrolebinding culprit-readonly \
  --clusterrole=view \
  --serviceaccount=default:culprit-readonly

# 取令牌，写成 kubeconfig
kubectl create token culprit-readonly -n default --duration=24h > deploy/kubeconfig
```

> **短期令牌会过期。** 24 小时后服务会读不到集群 —— 表现是「节点列表读不
> 到」。生产环境请用长期 ServiceAccount 令牌或让客户发一份他们自己的
> kubeconfig。

`deploy/` 整个目录已在 `.gitignore` 里 —— 客户的凭证不会进版本库。

> **kubeconfig 里的 `server:` 必须是容器能到的地址。** `127.0.0.1` /
> `localhost` / `0.0.0.0` 在容器里指的是**容器自己**，不是宿主。详见
> [排查](#节点列表读不到-504--连不上-apiserver)。

---

## 第二步：填 `.env`

```bash
cp .env.example .env
```

**最少要填两处：**

```bash
# 1. API 令牌 —— 不填的话 API 是开放的
API_TOKEN=<生成一个>
#    python3 -c "import secrets; print(secrets.token_urlsafe(32))"

# 2. kubeconfig 在宿主机上的路径
KUBECONFIG_HOST_PATH=./deploy/kubeconfig
```

`API_TOKEN` 为什么必填：这个服务能看到客户集群的全部 Pod 名、镜像名、
环境变量与日志。不设令牌 = 一次数据泄露。

---

## 第三步：起

```bash
docker compose up -d
docker compose ps        # 应该是 Up (healthy)
```

`healthy` 之后打开 `http://localhost:8002`，用集群凭据（kubeconfig 或 API Server + Token）登录。`API_TOKEN` 是脚本调用 API 的 `Authorization: Bearer` 访问闸，不是页面登录方式。

---

## 现场常用操作

```bash
docker compose logs -f              # 看日志
docker compose restart              # 重启（数据不丢）
docker compose down                 # 停（数据不丢）
docker compose up -d --build        # 改了代码后重建
docker compose exec culprit sh      # 进容器
```

### 改端口

```bash
# .env 里加一行
CULPRIT_HOST_PORT=9000
```

宿主侧端口可改；容器内固定 8002（镜像里 `EXPOSE` 的那个，Compose 与
healthcheck 都读它）。

### 放在反向代理后面

客户现场大概率要走 nginx / Ingress / 云 LB。**那时必须设
`TRUSTED_PROXY_IPS`**，否则登录限流器把所有用户算成同一个 IP，5 分钟内
第 11 个人登录就 429。

```bash
# .env
TRUSTED_PROXY_IPS=10.0.0.0/8,192.168.0.0/16
```

然后把 `docker-compose.yml` 的端口映射从 `127.0.0.1:8002:8002` 改成
`8002:8002`（让它对代理可达）。

**绝不写 `*`。** 那等于任何人都能伪造 `X-Forwarded-For` 绕过限流。

---

## 这个部署物长什么样

```
┌─ 容器 culprit（单进程，非 root uid 10001）─────────────────┐
│                                                            │
│  nginx / Ingress  ──►  同一个端口 8002                     │
│                            │                               │
│                    ┌───────┴────────┐                      │
│                    │    uvicorn     │                      │
│                    │                │                      │
│                    │  /api/v1/*  ──► Kubernetes API（只读）│
│                    │  /*        ──► frontend/dist（静态）  │
│                    └────────────────┘                      │
│                                                            │
│  /app/kubeconfig      ← 只读挂载（客户凭证）               │
│  /app/backend/app/data ← volume（SQLite：收藏夹、AI 配置） │
└────────────────────────────────────────────────────────────┘
```

**单镜像、单进程、单端口。** 前端与后端同源，所以：

- 不用配 CORS。
- 不用配路径改写（前端是 SPA，回退在后端里做）。
- 不会踩 Cookie 的 SameSite 坑（前后端不同源时，会话 Cookie 在跨站请求里
  发不出去，登录「看起来成功」但每个请求都是 401 —— 现场最常见的那个
  「装好了但用不了」）。

### 镜像里的几件事

| | |
|---|---|
| **非 root** | uid/gid 10001（固定值，volume 属主对得上） |
| **只读** | kubeconfig `:ro` 挂载；根文件系统 `read_only: true`（`/tmp` 是 tmpfs） |
| **可写点** | 只有 `/app/backend/app/data`（volume）：SQLite 库、`.secret_key`、会话目录、前置准备写的 `.env` |
| **健康检查** | `curl -fsS /healthz`，30s 一次，失败 3 次判不健康 |
| **优雅停机** | `tini` 当 PID 1 转发 SIGTERM → uvicorn 走完 lifespan |
| **资源上限** | 2 CPU / 1G 内存（别把客户的节点吃满） |
| **capabilities** | 全部丢弃 + `no-new-privileges` |

停机宽限期 30 秒 —— SSE 日志流在客户端断开时会自己收尾；超时之前数据已经
写完了。

---

## 排查

### 页面打不开，但 API 正常

```bash
curl -s localhost:8002/healthz        # 有响应 = 后端活着
curl -sI localhost:8002/ | head -1     # 200 = 前端也在
```

如果是 404：镜像里前端产物没到位。`docker compose up -d --build` 重来。

### 登录进去了，每个请求都 401

前后端不同源。Compose 里它们**同源**，所以这只可能是有人在前面加了反向
代理而没设 `TRUSTED_PROXY_IPS`（见上）。

### 节点列表读不到（403）

kubeconfig 没挂对，或客户的 RBAC 不含 `view`。

```bash
docker compose exec culprit sh -c 'ls -la /app/kubeconfig'
docker compose logs | grep -i "context"
```

注意 `KUBECONFIG_HOST_PATH`（宿主机路径）与容器里的 `/app/kubeconfig` 是
两回事 —— 配了一个不存在的路径，**服务不会报错**，只是悄悄读了别的集群
（或什么都没有）。

### 节点列表读不到（504 / 连不上 apiserver）

看日志里的连接地址：

```bash
docker compose logs culprit | grep -i "connection broken" | head -2
```

如果地址是 `127.0.0.1:...`，那是 kubeconfig 里的 **loopback 地址** ——
在容器里那是**容器自己**，不是宿主。kubeconfig 里 `server:` 写的
`127.0.0.1` / `localhost` / `0.0.0.0` 在容器里都指容器自己。

两种解法：

1. **把 kubeconfig 里的 `server:` 改成容器能到的地址。** 客户集群在
   容器外网时，通常是它的真实域名或 IP。
2. **`extra_hosts` 把宿主名对上。** 本机 k3d / kind 这类场景：

   ```yaml
   services:
     culprit:
       extra_hosts:
         - "host.docker.internal:host-gateway"
   ```

   然后把 kubeconfig 里的 `server:` 改成
   `https://host.docker.internal:6445`。

### 读到的不是客户集群

日志里会出现 `context 'xxx' not found`。用 `kubectl config get-contexts`
核对一下 —— 而**默认 context** 是 kubeconfig 里的 `current-context`，
现场装之前最好把它设成客户那个。

### 一直不健康

```bash
docker compose logs culprit | tail -50
docker compose exec culprit curl -sv localhost:8002/healthz
```

`/healthz` 不依赖前端，所以它不健康 = 后端真的有问题。

---

## 客户问「它会写我的集群吗」

**从不。** 后端没有任何一条代码路径调用会改动集群的 Kubernetes API。
收藏夹写的是 Culprit 自己的库（容器里的 SQLite）。

可以现场证明：给 ServiceAccount 一个 `view` 角色，然后看 `kubectl get
clusterrolebindings` —— 没有任何 Culprit 相关的写角色。

---

## 可选：接上历史日志后端

默认**没有**历史日志后端 —— 只有「当前实例日志 + `--previous`」，与不装
可选依赖的本地开发完全一致。

客户已有 VictoriaLogs / Loki 时可以接上（跨 Pod 历史全文检索）。那需要
在镜像里装可选依赖：

```dockerfile
# Dockerfile 的 runtime 阶段加一行
COPY backend/requirements-optional.txt /tmp/requirements-optional.txt
RUN pip install --no-index --find-links=/wheels -r /tmp/requirements-optional.txt
```

然后在 `.env` 里：

```bash
HISTORY_LOG_BACKEND=victorialogs
HISTORY_LOG_URL=http://victoria-logs:9428
```

---

## 不走 Compose 的话

```bash
docker build -t culprit:latest .

docker run -d --name culprit \
  -p 127.0.0.1:8002:8002 \
  --mount type=bind,source=$PWD/deploy/kubeconfig,target=/app/kubeconfig,readonly \
  --mount type=volume,source=culprit-data,target=/app/backend/app/data \
  -e API_TOKEN=<令牌> \
  -e AUTH_PROVIDER=credentials \
  -e KUBECONFIG_PATH=/app/kubeconfig \
  culprit:latest
```

两个 `--mount` **都不能省**：省了数据目录，用户与收藏夹在重启后全没（而且
没有报错）；省了 kubeconfig，服务会安静地读一个不存在的集群。

---

## 本地开发（不受本文影响）

Docker 之外的路照旧可用：

```bash
bash scripts/start.sh          # 开发：后端 8002 + 前端 7004
bash scripts/start.sh --prod   # 单进程托管 frontend/dist
```

`scripts/start.sh` 没有因为本文而改变。容器与本地开发跑的是**同一份**
后端代码。
