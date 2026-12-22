# Contributing to Culprit

Thank you for taking a look. Any size of contribution is welcome: a bug report,
a doc fix, a test that covers something uncovered, a provider adapter, a feature.

The project is self-hosted and read-only by design. Those two facts shape most
of what a change can and cannot do, so they are worth keeping in mind as you
read the code.

## Getting set up

You need a Python (CI tests 3.13 and 3.14), Node 22 and pnpm 9.

The pnpm version is pinned in `frontend/package.json` (`packageManager`), not
just documented here: corepack reads that field and installs that version, and
CI reads the same field. Nothing else needs to know the number.

If your pnpm is newer than 9 and you hit
`ERR_PNPM_VERIFY_DEPS_BEFORE_RUN`, you are running the wrong one — pnpm 12
stopped reading the `pnpm` field in `package.json` (where the security
overrides live) and then decides the lockfile is out of sync, when it is not.
Check what `pnpm --version` says from inside `frontend/`; it should be 9.x.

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

### The secret-scanning hook

This repository is public and its git history is permanent, so a credential
must never reach a commit. Once per clone, enable the hook that stops one:

```bash
git config core.hooksPath .githooks
```

`.githooks/pre-commit` runs `gitleaks protect --staged` over what is about to
be committed and refuses the commit when it finds a credential. It needs
`gitleaks` on your PATH (`brew install gitleaks`); without it the hook warns
and lets the commit through. CI runs the same tool over the whole history, so
the hook is the copy that catches the secret *before* it exists to be found.

If a test fixture has to look like a credential (as `test_log_redact.py` does),
mark the line with `# gitleaks:allow`.

`backend/data/` is created on first start. Run the two processes to see the app:

```bash
# terminal 1
cd backend && python -m app.server --reload --port 8002

# terminal 2
cd frontend
echo 'VITE_API_PROXY=http://127.0.0.1:8002' > .env
pnpm dev
```

## What CI runs

Every push runs four jobs. Get these green locally before you open anything:

| Job | Command | Gate |
|---|---|---|
| backend tests | `pytest -q --cov=app` | Python 3.13 and 3.14 |
| frontend unit | `pnpm exec vitest run --coverage` | coverage thresholds (68/71/57/55) |
| frontend types | `pnpm exec vue-tsc --noEmit` | clean |
| e2e | `pnpm exec playwright test` | Chromium against a live backend |
| secret scan | `gitleaks git --log-opts=--all --baseline-path=.gitleaks/baseline.json` | no new secret in the history |

`pnpm run test` does **not** enforce the coverage thresholds — CI uses
`vitest run --coverage`, so run that one.

E2E needs a backend interpreter. It looks for `../backend/.venv`, and CI points
it elsewhere with `CULPRIT_BACKEND_PY`. Without one, CI fails at startup and
locally the two live-backend specs fail rather than silently passing. The
mocked specs alone are not enough to call a run green.

`pnpm types:check` fetches `/openapi.json` from a **running** backend and fails
if `src/api/types.gen.ts` has drifted from the live routes. Start a backend
first. That same check gates the e2e job, so a route change without its
generated types cannot merge.

## How a change lands

`master` is a protected branch. You cannot push to it directly — not even as
the owner. Open a pull request and let CI green it up.

The five CI checks above are **required** to merge: GitHub refuses the merge
until every one of them has succeeded on the PR's head commit. The branch must
also be up to date with `master`, so rebase before asking for a merge.

Two settings are deliberately not in force, and both are worth knowing about:

- **No required approving review.** GitHub does not let an author approve their
  own pull request, so requiring one approval would mean the repository could
  never be merged by the person who maintains it. Review is welcome and
  happens on the PR, but it is not a merge gate.
- **Force-push and branch deletion are blocked** on `master`, and admins are
  held to the same rules as everyone else.

## The two branches

`master` is where work lands. `dev` is a **mirror** of it — same commits, same
history, one behind the other by seconds at most. It exists so there is a
branch to compare against, not as a place to merge things.

The rule, in one line: **`master` changes by hand; `dev` changes only because
`master` changed.**

```text
        PR  ──▶  master  ──(CI green)──▶  dev
                ▲          mirrored
                │
            your branch
```

- **Open every PR against `master`.** A PR aimed at `dev` merges into a mirror
  and is then mirrored back into `master` by the next sync — which means the
  change lands twice, or lands late, or lands on top of something else.
- **Never push to `dev`.** It requires the same five CI checks as `master`, so
  a direct push is only possible for a commit those checks have already
  passed — and a squash merge rewrites history, so "already passed" is rarely
  true for the commit you would be pushing.
- **Never merge into `dev`.** If `master` and `dev` ever disagree, `dev` is
  wrong: `git push origin master:dev` (an admin operation, force if needed)
  puts it back.

The mirror is a workflow (`.github/workflows/sync-dev.yml`), not a person.
It fires when `master`'s CI goes green and moves `dev` onto the exact commit
that just passed. Because `dev` has force-pushes disabled, the mirror can only
move `dev` forward — if `dev` ever diverges, the mirror stops and says so
rather than silently rewriting it.

If you want to know whether the two are in sync:

```bash
git fetch origin
git rev-list --left-right --count origin/master...origin/dev   # 0 0 means identical
```

## Rules the code depends on

Most of what used to be here is now a test. A rule that only exists in prose is
a rule nobody checks: the read-only boundary and the layer purity were both
written here for a year while nothing stopped a `delete_namespaced_pod` from
landing. They are assertions now (`backend/tests/unit/test_architecture.py`,
`frontend/src/__tests__/designBans.spec.ts`), so the prose is gone — if you
break one, CI names the file and the line.

What remains is the part a test cannot decide:

- **A refusal says it is a refusal.** "Empty", "not permitted" and "read failed"
  are three different things. Reporting a permission denial as "this cluster has
  none" is a false fact about a cluster, which is worse than an error. The type
  system can carry `None` vs `[]`; it cannot tell you which one is honest for a
  given field.
- **Verdict over fields.** Kubernetes' `phase` reports `Running` for a pod whose
  container is in `CrashLoopBackOff`. Anything that shows a status goes through
  the shared verdict functions — never the raw field — otherwise one row ends up
  saying two different things. The probe tests pin the behaviour; this line
  tells you *why* the field cannot be trusted.
- **Say where the data went.** Anything that sends cluster content or log text
  to a model says so in the UI, and names the endpoint, before the reader sends
  it. The endpoint may be on-prem or a public API, so the wording follows the
  configuration rather than assuming either.
- **Both locales.** `en-US` and `zh-CN` are equal, not a translation of each
  other. New user-facing text goes in both, and Kubernetes vocabulary
  (`CrashLoopBackOff`, `OOMKilled`) stays in English in both — readers copy
  those strings into `kubectl`.

## Tests

Good tests here are the ones that would have caught a real bug, and the suite
deliberately includes tests that are not mocks: `test_teleport_real_binary.py`
drives a real executable through a real PTY, `test_client_ip_real.py` starts a
real uvicorn behind a real proxy, `test_stale_context_live.py` serves over a
real socket. They need no cluster and no network beyond `127.0.0.1`.

The same idea shapes the e2e split, and the difference is the point:

- Mocked UI specs answer whatever they are asked, which is how a `?context=` /
  `?cluster=` mismatch survived from the initial commit.
- `cluster-switch.spec.ts` and `functional-live.spec.ts` run the real backend
  against two fake apiservers and assert the UI agrees with the API.

If a bug lived at a seam between two things that each tested fine, the fix
belongs with a test at the seam.

See `frontend/e2e/README.md` for the layout, and `backend/README.md` for the
no-permission-system stance.

## Traps that have already cost a bug

Each of these is a rule that exists because it was broken once, and each is
now a gate — the gate is named in the rule, and the rule without a gate is a
rule nobody checks.

### A stub that is kinder than the real tool

`gh api` prints a **404's body to stdout** before it exits non-zero. A stub
that exits non-zero and prints *nothing* is therefore kinder than the real
thing, and a check written as "is the answer empty?" passes against the stub
and fails in production. That is how the mirror's "branch is missing → recreate
it" branch shipped unreachable while its test was green.

When you write a stub, answer these three the way the real tool does: does it
print the error to **stdout** or stderr, what is the exit code, and does the
flag (`--jq`) actually reach the response? And test the error path too, not
only the happy one.

### `undefined` means the host, not the reader

`new Intl.DateTimeFormat(undefined, …)` follows **the host's** locale, not
the language the reader chose — and on a machine with no locale configured it
degrades to `und`, where `Intl` renders `12 9` for a date: no month, no day,
two bare numbers. `n.toLocaleString()` without an argument has the same
problem, and it is the one that decides whether a count reads `21,320` or
`21320`.

Everything the reader sees goes through `currentLocale()` (`frontend/src/lib/utils.ts`),
which is the single place that decides "what language is this reader seeing".
`designBans.spec.ts` checks that no formatter takes `undefined` and that no
bare `toLocaleString()` appears.

A hardcoded locale tag is allowed, and sometimes correct: `en-CA`'s
`YYYY-MM-DD` is a machine-comparable key rather than something to display.

### The mirror decides by comparing, and the direction is the opposite of what it looks like

`compare/<base>...<head>` describes the **head's** position relative to the
base. "Ahead" means the head has commits the base lacks. One comparison
cannot tell "behind" from "diverged"; the mirror asks both ways round.

`scripts/sync-dev.sh` is the mirror. `backend/tests/unit/test_sync_dev_script.py`
covers each state.

### A document number is a claim about the code

README numbers are checked against the code by `frontend/src/__tests__/docNumbers.spec.ts`,
and the check reads the **source**, not the wording: the login limiter's
budget is verified by asserting that `auth.py` has `_failures` and no
`_attempts`, so changing the implementation turns the test red before the
sentence is even wrong.

When you add a number to a document, add the gate with it. And when the same
number is stated in two ways — a bullet and a sentence, or two languages —
**both** have to be read by the gate; a gate that reads one of them lets the
file contradict itself while CI stays green.

### A gate that reads files at import time

`docNumbers.spec.ts` reads the READMEs into module constants when it loads.
Editing a file *after* the runner has started changes nothing it will see.
So a drift test has to edit the file **first**, then start the runner, and
restore the file afterwards.

## Style

Commits follow Conventional Commits, with an English subject in the imperative
and a body that explains **why**. The history is the record of the reasoning, so
a body that says "improve logging" is a wasted commit. Look at the last few
commits for the register — they tend to name what was measured and what it
looked like before.

Keep the whole thing reviewable: one logical change per commit, tests that pass
at that commit, no debug output or commented-out blocks.

## Reporting a security problem

Do not open a public issue. See [`SECURITY.md`](./SECURITY.md).

## Before you submit

- [ ] `pytest -q` is green in `backend/`
- [ ] `pnpm exec vitest run --coverage` is green in `frontend/`
- [ ] `pnpm exec vue-tsc --noEmit` is clean
- [ ] New user-facing text is in both locales
- [ ] If you touched routes, `pnpm types:check` passes against a running backend
- [ ] If you changed a rule above, you have said why in the commit body

If a check is failing for a reason unrelated to your change, say so — a red
build is easier to review than a surprising green one.
