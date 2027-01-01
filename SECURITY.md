# Security policy

Culprit is a read-only console that holds credentials: the kubeconfig on the
server, per-session kubeconfigs for users who bring their own, and the API key
of the model configured in Settings. A vulnerability here can expose a cluster.
Please report it privately so it can be fixed before it is disclosed.

## Reporting a vulnerability

**Do not open a public issue for a security problem.**

Use GitHub's private vulnerability reporting for this repository — the
**Security** tab, then **Report a vulnerability**. That opens a thread with the
maintainer only, keeps the details out of the public tracker until they are
fixed, and is the preferred route.

If that link is not visible to you, the feature is not enabled for you yet. In
that case open a normal issue with a title like "security" and **no details in
the body** — just a way to reach you. The maintainer will move the conversation
somewhere private and close the placeholder.

Please include what you found, how to reproduce it, and which commit or version
it affects. Say what you need for your own disclosure schedule and we will work
with it; a fix is what matters, and it is announced in the release notes.

No particular response time is promised — this is a self-hosted project with one
maintainer — but a report that reaches the right channel will be read.

## What counts

Of most interest, because it crosses a trust boundary the product promises to
hold:

- **Reading or writing outside the reader's own permissions.** Culprit has no
  permission system of its own — the cluster is the only gate (kubeconfig
  credentials, a Teleport role, the ServiceAccount behind a bearer token). A
  path that returns data the cluster refused, or that reports a permission
  denial as "this cluster has none", is a bug of this kind.
- **Reaching a cluster the reader was not given.** Per-session credentials live
  in a `0700` directory and must never fall back to the server's own kubeconfig.
  Anything that lets one session read another's cluster, or makes the operator's
  kubeconfig answer for a user who brought their own, is in scope.
- **Credential or key disclosure.** Cluster credentials never reach the
  database, the logs, or an API response. The model's API key is encrypted at
  rest and only ever returned masked. A leak through any of those is in scope.
- **Server-side request forgery through the credentials plugin.** A user
  supplies an API server address and the backend connects to it. The address is
  validated — `http`/`https` only, cloud metadata and link-local targets
  refused (including the spellings that get past a naive check: IPv4-mapped
  IPv6, a trailing-dot hostname, the decimal/hex/octal forms of an IP, and a
  name that resolves to one), plaintext `http` behind an explicit operator
  opt-in. A bypass is in scope. The same gate covers the `server:` entries
  inside a pasted kubeconfig and the AI provider's `api_base` — the latter
  carries the model's API key and the cluster's log text, so it matters most.
- **Choosing which program the server runs.** A kubeconfig's `exec` block is
  executed by the server, and the kubeconfig arrives from a browser form, so
  the submitter must not be able to name an arbitrary program. The plugin
  name must be on the built-in list (the cloud credential plugins) and an
  absolute path must sit under a directory the operator opened
  (`CREDENTIALS_EXEC_BIN_DIRS`). A way to run a program the operator did not
  choose is in scope — this includes the deprecated
  `auth-provider.config.cmd-path` block, which the SDK still executes.
- **Injection through untrusted content.** Log lines and AI answers are untrusted
  text, and the two render differently, so the property to attack differs with
  them. Log lines go through `v-html` on purpose — ANSI colour is the product —
  and are safe only because the text is entity-escaped and the class names around
  it come from a fixed map, never from the input. AI answers are parsed into a
  node tree and built as elements; there is no HTML string on that path. A way to
  get script to execute through either one is in scope.
- **Server-side retrieval that reads more than it says.** The AI panel can ask
  the backend to fetch evidence itself (`retrieval` on `/ai/analyze`): a
  namespace, a query, a time window, an optional pod. The backend then reads
  the cluster and sends what it found to the same model provider as the
  on-screen lines. Two properties have to hold: the retrieved lines go through
  the **same masking and budgeting** as the browser-supplied ones (a retrieval
  that skipped the masker would be a path that ships a credential the console
  would have masked), and the retrieval cannot reach outside the namespace it
  was given — the backend's own credentials decide, so a request that names a
  namespace the reader cannot read has to fail as "cannot read", never as an
  empty result. A way to get an unmasked credential into the prompt, or to make
  the retrieval reach a resource the reader could not reach through the panel,
  is in scope.
- **A model provider that talks somewhere other than where it says.** The
  provider's `api_base` is where the API key and the log excerpts go, and the
  interface shows that address. A provider setting that changes the
  destination behind it — `model`'s provider prefix, `custom_llm_provider`
  (which picks a backend that computes its own endpoint), `model_list`,
  `mock_response` (which makes the panel show an answer no model wrote) — is in
  scope.
- **An exported evidence pack that leaks or executes.** The pack is a single
  self-contained HTML file that leaves the browser as an attachment, so what
  it contains is what the recipient trusts. Two properties have to hold: log
  text and AI answers are masked on the server *before* the file is built (a
  pack that carries a credential the console itself would have masked is a
  leak), and every value interpolated into the document is escaped (a pack
  built from a log line containing markup is a script that runs on the
  recipient's machine). A way to get either one past the masker or the
  escaper — or an external reference in the file — is in scope.
- **Rate-limiter bypass.** The login limiter identifies callers by client IP and
  trusts `X-Forwarded-For` only from `TRUSTED_PROXY_IPS`. A way to evade it, or
  to forge a forwarded address, is in scope.

## Deliberately out of scope

- **Anything that requires operator misconfiguration**, such as `TRUSTED_PROXY_IPS=*`,
  `CREDENTIALS_ALLOW_HTTP=true`, `AI_ALLOW_INSECURE_API_BASE=true`,
  `CREDENTIALS_EXEC_BIN_DIRS` pointing at a writable directory, or running in
  open mode on a reachable network. Open mode is now an **explicit** choice
  (`ALLOW_OPEN_MODE=true` with no auth method set): a deployment with no auth
  configured and no such flag refuses every request and logs
  `auth.not_configured`. These are documented trade-offs. Two of them
  warn loudly at startup — open mode logs `auth.open_mode`, an unset
  `TRUSTED_PROXY_IPS` logs `proxy.headers.disabled` — while
  `CREDENTIALS_ALLOW_HTTP` and `AI_ALLOW_INSECURE_API_BASE` are documented only
  in `backend/.env.example` and start quietly. If a setting's warning is missing
  when it should be there, or the setting does something other than its
  documentation says, that part is in scope.
- **Reaching a private address range.** An internal cluster is what the
  credentials plugin is for, and a model server is normally on the operator's
  own network, so RFC1918 / loopback targets are allowed by default
  (`CREDENTIALS_ALLOW_PRIVATE_NETWORK=false` closes them). Cloud metadata and
  link-local targets are refused under every setting — there is no cluster
  there, only instance credentials.
- **A reader using Culprit to do what their own Kubernetes RBAC already
  allows.** The console is read-only: it has no code path that calls a mutating
  Kubernetes API, and the cluster's own RBAC governs what each credential can
  read.
- **Self-hosted deployment hardening** (TLS termination, network policy, host
  access). The README and `backend/README.md` cover the settings Culprit
  exposes; the rest belongs to the deployment.
- **Vulnerabilities in dependencies.** Report those upstream. If a dependency
  upgrade needs a change in this codebase to be safe, a regular issue or PR is
  the right place for it.

## Supported versions

Security fixes go to `master` and the next release. Only the most recent
release receives backports; older releases are not patched. Until the project
ships a first release from this repository, `master` is the only supported
version.
