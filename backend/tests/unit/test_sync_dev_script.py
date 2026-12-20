"""Tests for `scripts/sync-dev.sh` — the mirror's decision logic.

The script talks to GitHub over the network, so every call is faked: the
test puts a stub `gh` earlier on PATH that answers with the state each case
wants. That is the only way to test the part that actually matters — which
of the four states the script recognises, and what it does about each.

The cases are named after the states, not after the code, so a failure says
which guarantee broke.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "sync-dev.sh"

# The stub answers the three API shapes the script uses:
#   reading a ref, comparing two commits, and listing CI runs for a commit.
#
# `compare/<base>...<head>` describes the HEAD's position relative to the
# BASE, so the two directions have to be answered separately — that is what
# lets the script tell "behind" from "diverged".
_GH_STUB = r"""#!/usr/bin/env bash
set -euo pipefail

args="$*"
# The argument array, so the --jq filter can be found as its own argument.
argv=("$@")

# `gh api --jq <filter>` applies the filter to the response and prints the
# result. Every JSON answer below therefore goes through this helper, so the
# script receives exactly what it would receive from the real `gh`.
emit() {
  local doc="$1"
  shift
  # The filter is whatever follows the last `--jq`. It may itself contain
  # spaces and quotes, so it is taken as a single argument.
  local filter=""
  local prev=""
  local arg
  for arg in "$@"; do
    if [ "$prev" = "--jq" ]; then
      filter="$arg"
      break
    fi
    prev="$arg"
  done
  if [ -n "$filter" ]; then
    printf '%s' "$doc" | jq -r "$filter"
  else
    printf '%s' "$doc"
  fi
}

# `gh api repos/<repo>/git/matching-refs/heads/<branch>` -> the sha of that
# branch, or an empty array if the branch does not exist.
#
# The script asks for `dev` through this endpoint rather than
# `git/refs/heads/dev` on purpose: `git/refs/...` answers 404 for a
# missing branch and `gh api` prints the error body to stdout, so a
# "is it empty?" check would capture a JSON blob instead of a sha. This
# endpoint answers 200 with `[]`, so empty really means "not there".
if [[ "$args" =~ git/matching-refs/heads/([a-zA-Z0-9._/-]+) ]]; then
  branch="${BASH_REMATCH[1]}"
  case "$SCENARIO" in
    missing)
      # Only `dev` is missing; `master` still answers.
      if [ "$branch" = "dev" ]; then emit "[]" "${argv[@]}"; exit 0; fi
      emit "[{\"ref\":\"refs/heads/$branch\",\"object\":{\"sha\":\"${SHA_target:-aaaaaaa}\"}}]" "${argv[@]}"
      exit 0
      ;;
    network_error)
      # The API could not be reached. `gh api` exits non-zero and prints
      # nothing — which is NOT the same answer as "the branch does not
      # exist". A script that confuses the two will delete and re-create a
      # branch that was there all along.
      if [ "$branch" = "dev" ]; then exit 1; fi
      emit "[{\"ref\":\"refs/heads/$branch\",\"object\":{\"sha\":\"${SHA_target:-aaaaaaa}\"}}]" "${argv[@]}"
      exit 0
      ;;
    *)
      # `dev` is the mirror's own ref; everything else is the target.
      if [ "$branch" = "dev" ]; then sha="${SHA_dev:-aaaaaaa}"; else sha="${SHA_target:-aaaaaaa}"; fi
      emit "[{\"ref\":\"refs/heads/$branch\",\"object\":{\"sha\":\"$sha\"}}]" "${argv[@]}"
      exit 0
      ;;
  esac
fi
# `gh api repos/<repo>/git/refs/heads/<branch>` -> the sha of that branch
if [[ "$args" =~ git/refs/heads/([a-zA-Z0-9._/-]+) ]]; then
  branch="${BASH_REMATCH[1]}"
  case "$SCENARIO" in
    missing)
      # Only `dev` is missing; `master` still answers.
      if [ "$branch" = "dev" ]; then exit 1; fi
      echo "${SHA_target:-aaaaaaa}"; exit 0
      ;;
    *)
      # `dev` is the mirror's own ref; everything else is the target.
      if [ "$branch" = "dev" ]; then echo "${SHA_dev:-aaaaaaa}"; else echo "${SHA_target:-aaaaaaa}"; fi
      exit 0
      ;;
  esac
fi
# `gh api repos/<repo>/compare/<base>...<head>` -> ahead / behind / identical
#
# The script asks the same question in both directions, so the answer has
# to depend on which end is the base. `SCENARIO` names the state; the two
# directions get the two answers that state implies.
if [[ "$args" =~ compare/([0-9a-f]+)\.\.\.([0-9a-f]+) ]]; then
  base="${BASH_REMATCH[1]}"
  case "$SCENARIO" in
    identical) status="identical" ;;
    behind)    if [ "$base" = "$SHA_target" ]; then status="behind"; else status="ahead"; fi ;;
    ahead)     if [ "$base" = "$SHA_target" ]; then status="ahead"; else status="behind"; fi ;;
    diverged)  status="ahead" ;;
    *)         status="identical" ;;
  esac
  emit "{\"status\":\"$status\",\"ahead_by\":1,\"behind_by\":0}" "${argv[@]}"
  exit 0
fi

# `gh api repos/<repo>/git/refs --method POST` -> create a missing branch
if [[ "$args" == *"git/refs --method POST"* ]]; then
  echo "created refs/heads/dev"
  exit 0
fi

# `gh api repos/<repo>/git/refs/heads/dev --method PATCH` -> move the branch
if [[ "$args" == *"git/refs/heads/dev --method PATCH"* ]]; then
  echo "moved refs/heads/dev"
  exit 0
fi

# `gh api .../actions/workflows/.../runs?head_sha=...&per_page=N` -> the runs
#
# The stub emits the same JSON shape the real API does, because the
# script's jq reads it. A stub that emitted plain lines would make the jq
# fail to parse, and the gate would then be reading an error rather than
# the data — so the test would pass against a script with the bug it is
# meant to catch.
#
# The stub honours per_page, because the script's two possible queries
# differ in it: "is the latest run green?" asks for one, while "has any run
# ever been green?" asks for many. A stub that ignored per_page would make
# those two look the same.
if [[ "$args" == *"actions/workflows"* ]]; then
  per_page=30
  if [[ "$args" =~ per_page=([0-9]+) ]]; then
    per_page="${BASH_REMATCH[1]}"
  fi
  case "${SCENARIO_CI:-green}" in
    green)   runs='completed success' ;;
    red)     runs='completed failure' ;;
    none)    runs='' ;;
    running) runs='in_progress ' ;;
    # A green run and then a red one. The runs come back newest-first, so
    # this is "red, then green" — the commit's LATEST word is red, but an
    # older run was green. Publishing on the strength of the older run would
    # publish a commit that just failed.
    green_then_red) runs='completed failure
completed success' ;;
    *) runs='completed success' ;;
  esac
  doc='{"workflow_runs":['
  first=1
  count=0
  while read -r status conclusion; do
    [ -z "${status:-}" ] && continue
    [ "$count" -ge "$per_page" ] && break
    count=$((count + 1))
    [ "$first" -eq 1 ] || doc+=","
    first=0
    if [ -n "${conclusion:-}" ]; then
      doc+="{\"status\":\"$status\",\"conclusion\":\"$conclusion\"}"
    else
      doc+="{\"status\":\"$status\",\"conclusion\":null}"
    fi
  done <<< "$runs"
  doc+=']}'
  emit "$doc" "${argv[@]}"
  exit 0
fi

echo "gh stub: unexpected call: $args" >&2
exit 99
"""


def _write_stub(tmp_path: Path) -> Path:
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    stub = stub_dir / "gh"
    stub.write_text(_GH_STUB, encoding="utf-8")
    stub.chmod(0o755)
    return stub_dir


def _run(
    tmp_path: Path,
    scenario: str,
    scenario_ci: str = "green",
    *args: str,
    env_overrides: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Run the script against a faked GitHub and return (exit code, output)."""
    # Two distinct shas, so the stub can tell which end of a comparison is
    # the base and answer the two directions differently. Without that, "dev
    # is behind" and "dev has diverged" look identical to the script.
    # They have to look like real commit shas — the script's own regex for
    # the comparison matches on hex.
    sha_dev = "a" * 40
    sha_target = "b" * 40
    if scenario == "identical":
        sha_target = sha_dev

    env = dict(os.environ)
    env["PATH"] = f"{_write_stub(tmp_path)}{os.pathsep}{env['PATH']}"
    env["GH_REPO"] = "owner/name"
    env["SCENARIO"] = scenario
    env["SCENARIO_CI"] = scenario_ci
    env["SHA_dev"] = sha_dev
    env["SHA_target"] = sha_target
    if env_overrides:
        env.update(env_overrides)

    proc = subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


def test_the_script_is_shipped_and_valid_bash() -> None:
    """The mirror lives in a script, so the script has to exist and parse."""
    assert SCRIPT.is_file(), f"{SCRIPT} is missing — the workflow calls it"
    result = subprocess.run(
        ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_identical_leaves_dev_alone(tmp_path: Path) -> None:
    """dev already mirrors master: there is nothing to do, and no failure."""
    code, out = _run(tmp_path, "identical")
    assert code == 0, out
    assert "nothing to do" in out


def test_behind_fast_forwards_dev(tmp_path: Path) -> None:
    """master is ahead of dev: dev moves forward onto it."""
    code, out = _run(tmp_path, "behind")
    assert code == 0, out
    assert "fast-forwarding" in out


def test_missing_dev_is_recreated(tmp_path: Path) -> None:
    """dev does not exist: a mirror with nothing to lose is recreated."""
    code, out = _run(tmp_path, "missing")
    assert code == 0, out
    assert "recreating it at" in out


def test_an_api_failure_is_not_taken_for_a_missing_branch(tmp_path: Path) -> None:
    """A network failure must never be read as "`dev` does not exist".

    The two look the same to `gh api`: it exits non-zero for a 404 and for a
    connection failure, and prints nothing for the latter. If a script
    collapses them, a flaky network makes it DELETE AND RE-CREATE the
    branch — destroying a branch that was there all along.
    """
    code, out = _run(tmp_path, "network_error")
    assert code == 1, out
    assert "could not read 'dev'" in out
    assert "recreating it at" not in out, (
        "the script treated a failed request as a missing branch"
    )


def test_a_missing_branch_is_detected_the_way_gh_actually_reports_it(
    tmp_path: Path,
) -> None:
    """The missing-branch check must survive `gh api` printing a 404 to stdout.

    This is the bug that made "dev is missing → recreate it" unreachable in
    production.

    `gh api repos/<repo>/git/refs/heads/dev` answers **404** when the branch
    does not exist, and `gh api` prints the error body to **stdout** before it
    exits non-zero. So a check written as "is the answer empty?" captures a
    JSON blob — `{"message":"Not Found",...}` — not a sha. The script then
    carried that blob forward as if it were a commit id, `compare` against it
    answered 404, and the run aborted with a confusing "Not Found" instead of
    recreating the branch.

    The fix is to ask through an endpoint that answers **200 with `[]`** for a
    missing branch (`git/matching-refs/heads/...`), so there is no error body
    to mistake for an answer.

    The stub below answers 404 the way `gh api` really does — error body on
    stdout, non-zero exit — so this test fails if the script ever goes back
    to an endpoint that can 404.
    """
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    stub = stub_dir / "gh"
    stub.write_text(
        r"""#!/usr/bin/env bash
set -euo pipefail
args="$*"
filter=""; prev=""
for a in "$@"; do
  if [ "$prev" = "--jq" ]; then filter="$a"; break; fi
  prev="$a"
done
case "$args" in
  *matching-refs/heads/master*)
    body='[{"ref":"refs/heads/master","object":{"sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}]' ;;
  *matching-refs/heads/dev*)
    # `git/matching-refs` answers 200 with an empty array for a branch that
    # does not exist. There is no error body, so nothing can be mistaken
    # for an answer.
    body='[]' ;;
  *git/refs/heads/master*)
    body='{"object":{"sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}' ;;
  *actions/workflows/*)
    body='{"workflow_runs":[{"status":"completed","conclusion":"success"}]}' ;;
  *git/refs*)
    body='"created refs/heads/dev"' ;;
esac
printf '%s' "$body" | jq -r "$filter"
exit 0
""",
        encoding="utf-8",
    )
    stub.chmod(0o755)

    env = dict(os.environ)
    env["PATH"] = f"{stub_dir}{os.pathsep}{env['PATH']}"
    env["GH_REPO"] = "owner/name"

    proc = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
    )
    out = proc.stdout + proc.stderr

    # The script must recognise the missing branch and offer to recreate it —
    # not carry the 404 body forward as if it were a sha.
    assert "recreating it at" in out, out
    assert "Not Found" not in out, out
    assert proc.returncode == 0, out


def test_a_404_body_is_never_mistaken_for_a_commit_sha(tmp_path: Path) -> None:
    """Whatever the endpoint answers, the script must not treat an error as a sha.

    `gh api` prints a 404's body to stdout. If any endpoint the script uses
    can 404, the captured "sha" can be `{"message":"Not Found",...}` — and
    every later step (the two `compare` calls, the fast-forward) then talks
    about a commit that does not exist.

    The script therefore checks that what it captured looks like a sha before
    using it. This test feeds it a 404 body through **every** endpoint it
    touches and asserts that nothing resembling an error body reaches the
    output as a commit id.
    """
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    stub = stub_dir / "gh"
    # Every endpoint answers with the same 404 body on stdout, the way
    # `gh api` does for a ref that does not exist.
    stub.write_text(
        r"""#!/usr/bin/env bash
set -euo pipefail
echo '{"message":"Not Found","documentation_url":"x","status":"404"}'
echo "gh: Not Found (HTTP 404)" >&2
exit 1
""",
        encoding="utf-8",
    )
    stub.chmod(0o755)

    env = dict(os.environ)
    env["PATH"] = f"{stub_dir}{os.pathsep}{env['PATH']}"
    env["GH_REPO"] = "owner/name"

    proc = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
    )
    out = proc.stdout + proc.stderr

    # A failure is fine and expected here — what must not happen is the
    # error body being carried forward as if it were a commit id.
    assert "dev is at {" not in out, out
    assert "Not Found" not in out.replace("gh: Not Found (HTTP 404)", ""), out


def test_the_missing_branch_check_does_not_use_the_404_endpoint(
    tmp_path: Path,
) -> None:
    """The script must ask for `dev` through an endpoint that cannot 404.

    `git/matching-refs/heads/<branch>` answers **200 with an empty array**
    when the branch does not exist, so "is the answer empty?" means exactly
    "does the branch not exist". `git/refs/heads/<branch>` answers 404, and
    `gh api` prints that error body to stdout — which is what made the
    emptiness check wrong.

    This pins the choice of endpoint, so nobody swaps it back for the one
    that looks more obvious.
    """
    source = SCRIPT.read_text(encoding="utf-8")
    assert "git/matching-refs/heads/dev" in source, (
        "the missing-branch check must use matching-refs, which answers 200 "
        "with [] instead of 404ing"
    )
    assert 'git/refs/heads/dev" --jq' not in source, (
        "git/refs/heads/dev 404s for a missing branch and gh api prints the "
        "error body to stdout — do not use it for the emptiness check"
    )


def test_diverged_dev_is_left_alone_and_reported(tmp_path: Path) -> None:
    """dev has commits master does not: stop, and say how to recover.

    The commits on a diverged `dev` are nobody's work, but rewriting them
    away is not a decision a script should make on its own.
    """
    code, out = _run(tmp_path, "diverged")
    assert code == 1, out
    assert "has diverged" in out


def test_diverged_dev_prints_the_recovery_command(tmp_path: Path) -> None:
    """The failure has to be actionable — it names the command that fixes it."""
    _, out = _run(tmp_path, "diverged")
    assert "git/refs/heads/dev --method DELETE" in out


@pytest.mark.parametrize(
    ("scenario_ci", "expected"),
    [
        ("red", "not publishing it to dev"),
        ("none", "no CI run"),
        ("running", "not publishing it to dev"),
        ("green_then_red", "not publishing it to dev"),
    ],
)
def test_a_commit_that_is_not_green_is_not_published(
    tmp_path: Path, scenario_ci: str, expected: str
) -> None:
    """Only a commit whose CI is green may reach dev.

    "Green" means the LATEST run passed. A commit can have a green run and
    then a red one; publishing on the strength of the older run would
    publish a commit whose most recent word was red.
    """
    code, out = _run(tmp_path, "identical", scenario_ci=scenario_ci)
    assert code == 1, out
    assert expected in out


def test_the_dry_run_reports_without_changing_anything(tmp_path: Path) -> None:
    """--dry-run says what it would do and touches nothing."""
    code, out = _run(tmp_path, "behind", "green", "--dry-run")
    assert code == 0, out
    assert "would move refs/heads/dev" in out


def test_the_dry_run_environment_variable_works_too(tmp_path: Path) -> None:
    """`DRY_RUN=true` means the same thing as `--dry-run`.

    The GitHub workflow's manual trigger has a boolean input, and a boolean
    input arrives as the string "true". The workflow turns it into the flag
    and the script also reads it from the environment, so the two paths
    cannot drift apart — and neither can quietly do the opposite of what
    the reader asked for.
    """
    code, out = _run(tmp_path, "behind", "green", env_overrides={"DRY_RUN": "true"})
    assert code == 0, out
    assert "would move refs/heads/dev" in out


def test_a_dry_run_that_is_not_a_boolean_is_refused(tmp_path: Path) -> None:
    """An unrecognised DRY_RUN value must not be read as "false" and mirror.

    A typo in the workflow's input would otherwise mean "publish it" — the
    opposite of what the reader asked for, and the worst direction for the
    mistake to go.
    """
    code, out = _run(
        tmp_path, "behind", "green", env_overrides={"DRY_RUN": "yes-please"}
    )
    assert code == 1, out
    assert "DRY_RUN must be true or false" in out
    assert "would move refs/heads/dev" not in out


def test_an_unknown_argument_is_refused(tmp_path: Path) -> None:
    """A typo in a flag must not be silently ignored."""
    code, out = _run(tmp_path, "identical", "green", "--dryrun")
    assert code == 1
    assert "unknown argument" in out


def test_shellcheck_is_clean() -> None:
    """The mirror's logic is shell; shellcheck is the cheapest way to keep it honest.

    Skipped when shellcheck is not installed — a missing linter is not a
    reason to fail the suite.
    """
    if shutil.which("shellcheck") is None:
        pytest.skip("shellcheck is not installed")
    result = subprocess.run(
        ["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_workflow_calls_the_script_that_exists() -> None:
    """The workflow must call the script the tests just exercised.

    A workflow that shells out to a path nobody runs is a workflow whose
    logic is untested — and the script it names could be renamed or deleted
    without anything noticing until the mirror silently stopped working.
    """
    workflow = (REPO_ROOT / ".github" / "workflows" / "sync-dev.yml").read_text(
        encoding="utf-8"
    )
    assert "scripts/sync-dev.sh" in workflow, (
        "the workflow does not call scripts/sync-dev.sh"
    )


def test_the_workflow_is_valid_yaml() -> None:
    """A workflow that does not parse never runs, and never says so."""
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "sync-dev.yml").read_text(
            encoding="utf-8"
        )
    )
    # PyYAML reads the `on:` key as the boolean True, which is a YAML 1.1
    # quirk rather than a mistake in the file.
    triggers = workflow.get("on", workflow.get(True))
    assert set(triggers) >= {"workflow_run", "schedule"}, triggers


def test_the_workflow_keeps_a_backstop_for_a_failed_mirror() -> None:
    """The mirror is triggered by CI, and CI can fail for unrelated reasons.

    Without a scheduled reconciliation, one failed mirror run would leave
    `dev` stale until the next merge — and if nobody merged for a week,
    stale for a week, with nothing saying so.
    """
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "sync-dev.yml").read_text(
            encoding="utf-8"
        )
    )
    triggers = workflow.get("on", workflow.get(True))
    assert "schedule" in triggers, "the mirror has no scheduled backstop"


def test_a_red_ci_run_never_reaches_the_mirror() -> None:
    """The job-level guard: a red CI run must not publish anything.

    The workflow_run path tells the script to skip its own CI check, because
    the run that triggered the workflow IS the evidence that the commit is
    green. Without a guard on the job itself, a red run would arrive with
    that check disabled and publish a commit nobody tested.
    """
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "sync-dev.yml").read_text(
            encoding="utf-8"
        )
    )
    guard = workflow["jobs"]["mirror"]["if"]
    assert "workflow_run.conclusion == 'success'" in guard, guard


def test_actionlint_is_clean() -> None:
    """The workflow is YAML that GitHub has to parse; actionlint knows the traps.

    Skipped when actionlint is not installed.
    """
    if shutil.which("actionlint") is None:
        pytest.skip("actionlint is not installed")
    result = subprocess.run(
        ["actionlint", str(REPO_ROOT / ".github" / "workflows" / "sync-dev.yml")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
