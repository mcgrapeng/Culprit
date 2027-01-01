# Culprit · Backend

FastAPI service that powers Culprit's UI.
Hexagonal architecture — `application/` (use cases) on top of `domain/` (pure),
with adapters in `infrastructure/` and `interface/`.

## Run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m app.server --reload --port 8002
```

`data/` is created on first start (it is gitignored), so a fresh clone boots
without any setup.

OpenAPI: <http://127.0.0.1:8002/docs> · JSON spec: `/openapi.json` · health: `/healthz`.

`python -m app.server` rather than `uvicorn app.main:app`: `TRUSTED_PROXY_IPS` is
a **uvicorn** setting (`forwarded_allow_ips`), so only the bundled entrypoint can
apply it. Behind a reverse proxy, the bare uvicorn form silently ignores it and
the login rate limiter buckets every user into one.

## Test

```bash
pytest -q                       # all unit + integration
pytest --cov=app --cov-report=term-missing
```

Some tests are not mocks: `test_teleport_real_binary.py` builds an executable
and drives it through a real PTY, `test_client_ip_real.py` starts a real uvicorn
behind a real proxy, and `test_stale_context_live.py` serves over a real socket.
They need no cluster and no network beyond `127.0.0.1`.

## AI answer evals

The AI panel is a selling point, and its answer quality is not a code property —
a passing test suite says nothing about whether the model diagnoses an OOMKilled
pod correctly. `evals/` closes that gap: 12 real failure shapes (OOMKilled,
connection refused, DNS failure, image pull, probe timeout, insufficient
evidence, trace-scoped, retry storm, multi-pod aggregate, prompt injection in
logs, permission denied, missing env var), each with deterministic checks —
required terms, forbidden misdiagnoses, verbatim citations, structure.

```bash
# no network: validates the cases and proves the grader can fail
python -m evals.run --self-check

# one model (uses the real AIUseCases pipeline: redaction, denoise, budget)
python -m evals.run --provider openai --model gpt-4o-mini --api-key "$OPENAI_API_KEY"

# several models in one run, one table, same evidence
cp evals/models.example.json models.json   # edit it
python -m evals.run --matrix models.json --json evals/last.json

# compare against the previous run; a case that passed and now fails exits 2
python -m evals.run --matrix models.json --baseline evals/last.json --max-drop 0
```

The runner goes through `AIUseCases.analyze_logs` and the real LiteLLM adapter,
so the graded evidence is exactly what the product would send. Scoring is
deterministic (no second model judging), and `--self-check` fails if the grader
would let a wrong answer through.

## Permissions

**Culprit has no permission system of its own.** It is self-hosted and
single-user: whoever logs in is the owner of this machine, and what they may
read from the cluster is decided by the cluster itself — the kubeconfig
context's credentials, a Teleport role's `kubernetes_resources`, or the
ServiceAccount behind a bearer token.

Two consequences worth writing down, because they were the opposite before:

- **The cluster's refusal is the only refusal.** Culprit asks the apiserver
  and reports what it answers. A 403 from Kubernetes (or a Teleport role that
  trims a resource to an empty list) surfaces as a permission error — never
  as "the cluster has no nodes".
- **There is no role table, no permission catalog, no user assignment.**
  `/permissions/*` and the `permissions` field on `/auth/status` are gone.
  The one thing kept is `current_username`, which attributes local data
  (favorites) to the logged-in identity and is not an authorization decision.

Credentials are masked before the payload leaves the machine
(`app/domain/services/log_redact.py`): known provider prefixes (`AKIA…`,
`ghp_…`), JWTs, a password inside a URL, `password=` / `token=` style pairs,
and PEM private key blocks. The rules are deliberately narrow — a false
positive turns the whole line into `***` and the model can say nothing about
it — so nothing is guessed from shape alone. It happens on the **server**
because the log lines arrive from the browser and a client can send anything;
masking only in the UI would leave every other client unmasked. The count is
reported back with the answer, and the streaming route also sends which
lines changed, so the citation badges still resolve (the model quotes the
masked text; the log panel only holds the original).

## Services

`GET /services` lists Services **with their endpoint counts and a backend-computed
verdict**, because "why is our service unreachable" is answered by the segment
between the Service's selector and the readiness of the Pods behind it:

| `verdict_issue` | Means |
|---|---|
| `no_endpoints` | selector matches Pods, but none of them are ready → fix the selector or the Pod |
| `no_ports` | no port declared — the Service cannot be reached |
| `endpoints_unreadable` | **could not read** the Endpoints |
| `single_endpoint` | one ready address — works, no redundancy (advisory; counts as OK) |

`endpoint_count` is `null` when the Endpoints could not be read. That is not
zero: "no ready address behind it" is a fact about the cluster, "we could not
read it" is a fact about permissions. `verdict_unknown_dimensions` names the
dimensions that were read as nothing rather than as healthy. A Service with no
selector (`ExternalName`, hand-written Endpoints) is not judged for endpoints
at all — it was never going to have any.

## Workloads

`GET /workloads?kind=Deployment` lists one kind with a backend-computed
verdict. The four kinds live on different API groups and name their counters
differently (`Deployment` says `availableReplicas`, `DaemonSet` says
`numberReady` vs `desiredNumberScheduled`), but they answer the same question —
desired replicas vs ready replicas — so they share one entity, one verdict and
one endpoint. `kind` is a filter, not a route.

| `verdict_issue` | Means |
|---|---|
| `none_ready` | no replica is ready — the workload is down |
| `partial_ready` | ready < desired |
| `update_stalled` | replicas are up, but the updated batch is not |
| `replicas_unreadable` | **could not read** the per-replica counters |

Every counter is `null` when it was not read. A Deployment whose `status` is
still empty (controller has not filled it in yet) reports `readyReplicas=null`
— that is not zero, and reporting it as zero would describe a workload that
has not started as one that is failing. `desired=0` is a deliberate scale-down,
not a failure.

## Ingress, PVC, HPA

Three more read-only lists, each with its own verdict because the three answer
different questions:

| Endpoint | `verdict_issue` values | What it answers |
|---|---|---|
| `GET /ingresses` | `no_load_balancer`, `no_class`, `no_hosts` | has a controller claimed it? |
| `GET /pvcs` | `pending`, `lost`, `unknown_phase` | did the volume bind? |
| `GET /hpas` | `metrics_unavailable`, `at_max_replicas`, `no_target_replicas`, `replicas_unreadable` | can it actually scale? |

An Ingress is a declaration — it does no traffic handling of its own, so
`load_balancer_ips` being empty is the first thing to look at when a hostname
will not resolve. `load_balancer_readable` separates "we read it and it is
empty" from "we could not read the status at all". No `class_name` is only a
warning: clusters can have a default IngressClass.

A PVC is judged on `status.phase` alone, because that is Kubernetes' own
conclusion. An empty phase is *unreadable*, not `Pending` — reading it as
Pending would say the volume cannot bind when the truth is that we never saw
its status.

An HPA never errors — it just does nothing. `metrics_unavailable` names the
most common reason it does nothing (metrics-server not installed), and `None`
there means "we did not read that field", which is not the same as "no
metrics at all".

## Checks — 38 deterministic rules

`GET /checks` is not another verdict. The verdicts above answer "what is this
one resource doing"; the checks answer "which declarations in this cluster are
written wrong" — no probes, `latest` tags, a single replica with no PDB, a
Service selector that matches nothing, an unbound PVC, a deprecated API still
served, a namespace with no NetworkPolicy, no resource requests or limits.

Every rule is a pure function of a `ClusterSnapshot` in
`app/domain/services/checks/`. **No model is involved**: "does this container
have a readinessProbe" is a field read, not a judgement, and handing it to a
model yields sentences like "it may have a probe".

`rules_total` and `rules` in the response carry the whole catalogue even when
a rule never fires — a rule that never fires and a rule that does not exist
must look different on screen. `scope_total` says how many objects were
checked, so "zero findings" can be told apart from "zero objects".

`None` keeps its meaning here too: an unreadable Service list does not make
every Ingress backend "missing", an unreadable `loadBalancer` status is not an
empty one, and `deprecated_api_served = None` (discovery failed) is not "no
deprecated APIs".

## Aggregated logs — one workload, one axis

`GET /logs/aggregate?namespace=&name=&kind=` merges a workload's Pods into a
single time-ordered axis where **every line carries `pod` and `container`**.
That attribution is the point: "why is this service failing" is usually
answered by a line from a *different* replica than the one you were reading.

Pods are resolved through the workload's `selector.matchLabels` — not through
Pod owner references, because a Deployment's Pods are owned by a ReplicaSet.
An unreadable selector is reported (`selector_readable: false`) rather than
being treated as "no Pods".

`tail_lines` is **per Pod**, the same convention as `kubectl logs
--all-containers --tail=N`. Cutting the merged axis instead would let a
chatty replica evict a quiet one.

Four Pod counts come back together: `pods_total`, `pods_read`,
`unreadable_pods` (read failed — that is not "no logs"), `skipped_pods` (over
the 40-Pod cap and therefore never read). Concurrency is capped at 8 Pods at
a time, because a 200-replica Deployment is not a reason to hold 200 apiserver
connections open.

Permission is the cluster's: aggregated logs are still logs, so the same
kubeconfig credentials or Teleport role that lets you read a Pod's logs lets
you read its workload's. A refusal from the cluster is reported as such.

## Timeline — what changed

`GET /timeline` answers "it was fine yesterday, today it is not" by putting
three sources that actually carry a time on one axis:

| Source | Time field | Says what |
|---|---|---|
| Event | `last_seen` (falling back to `first_seen`) | what happened — and why it happened again and again |
| ReplicaSet with a `revision` annotation | `created_at` | a Deployment rollout: which revision, when |
| Container | `started_at` | when this turn of the container came up |

There is deliberately **no "replica count changed" fact**: Kubernetes keeps no
history of that — only the current value. Answering it would take Prometheus
or audit logs, neither of which is here, so inventing one would be a false
statement about the cluster. A changed image shows up as a new ReplicaSet,
which the rollout row already expresses.

`unreadable` names the source that could **not** be read (`events` /
`workloads` / `pods`) — "we could not read the events" and "there were no
events" are different answers to the same question. `total` counts before
truncation and `truncated` says whether anything was cut; `undated` counts
objects that carry no timestamp and therefore could not be placed on the axis.

## MCP — 13 read-only tools

`POST /mcp` is a read-only Model Context Protocol server over Streamable HTTP
(stateless — no `Mcp-Session-Id`, because there is no per-session state to
keep: identity comes from the cookie or Bearer, kubeconfig from the session
object, both resolvable per request).

Each tool wraps a use case that already exists and resolves the session the
same way its HTTP route does — there is no Culprit-side permission code. What
a tool may read is what the cluster lets that session read. So "who may see it
in the UI" and "who may let an agent read it" are one definition. There is
**no write tool**; a test scans the tool names for write verbs.

`read_pod_logs` masks suspected credentials **server-side** before the lines
leave the backend — same rule as `POST /ai/analyze`, because a client can
change what a client does. `redacted_count` says how many places.

Tool failures come back as `result.isError = true` (an unknown tool or a
malformed envelope is a protocol-level error instead). A missing permission
must be visible to the model — an empty result would have it say "the
cluster has none".

Setup, auth and the full tool table: [`MCP.md`](../MCP.md).

## AI evidence — masked, then denoised

Before anything leaves for the model, the evidence passes two steps, both
**server-side** (a client can change what a client does):

1. **Masking** (`log_redact.py`). Suspected credentials in the log lines and
   in `context` become `***`; line count is unchanged, because line numbers
   are the citation coordinate system. `redacted_count` says how many places.
2. **Denoising** (`log_denoise.py`). Adjacent repeated lines fold into one
   line plus a count: `msg="regenerating endpoints"  (x30)`. The comparison
   key masks timestamps only — real logs carry a timestamp on nearly every
   line, so a byte-for-byte comparison folded nothing at all (measured on a
   real cluster: 518 lines → 197, 62% drop, 63% fewer characters).

Denoising does not lose information: “this happened 30 times in a row” is
itself usually the root-cause clue. It does move line numbers, so the
`evidence` frame carries `denoised_count` and `collapsed` (`[original index,
run length]`) — the client reapplies the same folding to reproduce what the
model saw, which is what makes a verbatim quote still match its citation
badge. Both counts reach the reader (`redacted_count`, `denoised_count`),
because “we masked 3 things” is a claim you can check and “we mask
credentials” is not.

## Evidence pack — one offline file

`POST /api/v1/pods/{namespace}/{name}/evidence` returns a **single HTML file**
(`text/html`, `Content-Disposition: attachment`). One incident, one file: the
verdict, the resource facts, events, the last 200 log lines, the checker
findings for that object, an optional AI conclusion, and a data-flow section
that says which of those went to a model and which did not.

- **No external reference.** No CDN, no remote font, no `<script>` — styles are
  inline and the font stack is the system one. A report that will not open on
  an air-gapped laptop is not a report.
- **Masked before the file is built.** Log lines and the AI answer both go
  through `log_redact` server-side, and the count lands on the page. The AI
  text is also masked: it may quote a log line verbatim.
- **Escaped at every interpolation.** Log lines and model answers are
  untrusted text, and this is a file someone will open.
- **No Culprit-side permission code.** The export runs the same use case as
the evidence view; the log section is always attempted by the backend reading
the cluster, and if the cluster refuses it, the section says the read was
refused rather than "no logs".
- **The AI answer is a POST body, not a query string.** It is the one piece of
  free text; in a URL it would be written to the access log before the masker
  ever saw it.

It is a POST that mutates nothing: the verb is about where that text travels,
not about the cluster.

## Auth plugins

Three plugins ship in `app/infrastructure/auth/plugins/`: `token` (shared
`API_TOKEN`), `teleport` (per-session `tsh login`) and `credentials` (the user
pastes their own kubeconfig, or an API server plus a token / account +
password). An empty `AUTH_PROVIDER` alone is **not** open mode: with no
provider and no `API_TOKEN` the API refuses every request (401) until you also
set `ALLOW_OPEN_MODE=true` — then there is no login and a startup warning says
so. Add a plugin by implementing `AuthPlugin` and registering it in that
package's `REGISTRY`.

Per-session credentials live in a `0700` directory under `data/sessions/`,
are never written to the database or the logs, and are removed on logout.
Orphan directories from a crashed run are reaped at startup.

## CI

`.github/workflows/ci.yml` runs three jobs: backend tests (Python 3.13 and
3.14), frontend unit + typecheck, and e2e (real Chromium against a live backend
and two fake apiservers, see `frontend/e2e/README.md`).

## Layout

```
app/
├── application/      commands · queries · handlers · ports (inbound / outbound)
├── domain/           entities · value objects · domain services
├── infrastructure/   adapters: ai, auth, cache, config, crypto, k8s, logging, persistence
├── interface/api/    FastAPI routers, DTOs, deps, middleware
└── main.py           app factory + lifespan
```

> **Architectural rule:** `domain/` and `application/` never import `kubernetes`
> or `litellm`. Everything crosses a port declared in `application/ports/`. To
> add a new auth provider, LLM, or log source — implement the matching adapter
> and register it.

> **Read-only rule:** no code path calls a mutating Kubernetes API. Culprit
> never writes to your cluster; the only thing it writes is its own database.
