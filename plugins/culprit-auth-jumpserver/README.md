# culprit-auth-jumpserver

Culprit 的 JumpServer 认证插件，走 `culprit.auth` 入口点，不用改主仓一行。

```bash
cd culprit/backend && source .venv/bin/activate
pip install ../plugins/culprit-auth-jumpserver
# .env
# AUTH_PROVIDER=jumpserver
```

登录时填：JumpServer 地址、账号、密码（开了 MFA 再填一次性码）、KoKo 的
`known_hosts` 行（拿不到就显式勾选跳过主机密钥校验）。

它做的事：用 **k8s 协议的连接令牌**（`connect_method=web_cli`）经 KoKo 进入
JumpServer 里那个 Kubernetes 资产的会话，把会话里的 `kubectl` 代理接成一个只
通本机的 HTTP 桥，再合成指向 `http://127.0.0.1:<随机端口>` 的 kubeconfig。

- ServiceAccount token 始终留在 JumpServer / KoKo 手里，Culprit 不读、不写盘；
- 桥只转发 `GET`，其它方法在本机就是 405；
- 桥只认 kubeconfig 里那一个随机 Bearer，本机其它进程借不了道；
- 桥与 SSH 连接跟着会话走（`session.on_evict`），登出 / 过期即断。

不支持的连接 ACL 步骤：`face`、`face_online`、`push_account`（会如实报错）。
登录复核与连接复核要在 JumpServer 网页上批准；登录请求最多等 45 秒。

测试：`pytest ../plugins/culprit-auth-jumpserver/tests`（在 `backend/` 下跑，
`backend/pytest.ini` 已经把这个目录加进 `testpaths`）。
