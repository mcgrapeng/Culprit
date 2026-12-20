#!/usr/bin/env bash
#
# Mirror `master` onto `dev`.
#
# The contract this script enforces: **`dev` is a mirror of `master`, and
# nothing else.** `dev` never carries a commit `master` does not have, and it
# never lags `master` by more than the length of one CI run.
#
# Four states, and what each one means:
#
#   identical  `dev` is already at `master`. Nothing to do.
#   behind     `master` has commits `dev` does not. Fast-forward `dev` onto
#              `master`. This is the normal path.
#   diverged   `dev` has commits `master` does not. STOP.
#              A mirror that has diverged is no longer a mirror, and those
#              commits are nobody's work — they are an accident. But rewriting
#              them away without a human looking is not this script's call, so
#              it fails loudly and prints the command that recovers it.
#   missing    `dev` does not exist. Recoverable: a mirror that does not exist
#              has nothing to lose, so it is recreated at `master`.
#
# Usage:
#   scripts/sync-dev.sh [--dry-run] [--target <sha>] [--no-ci-check]
#
#   --target <sha>   Mirror this commit instead of `master`'s tip.
#                    The workflow_run path uses it: the commit that just went
#                    green is the one that may be published — never a newer
#                    tip whose CI has not run yet.
#   --no-ci-check    Skip the "has this commit passed CI?" gate. Only for a
#                    commit whose green CI run is the very thing that
#                    triggered this call, so the gate would re-verify a fact
#                    the caller already established.
#   --dry-run        Print what would happen; change nothing.
#
# Exit codes:
#   0  `dev` is at (or now points at) `master`.
#   1  Something needs a human: a divergence, a red commit, or an API error.

set -euo pipefail

REPO="${GH_REPO:-${GITHUB_REPOSITORY:-}}"
CI_WORKFLOW="${CI_WORKFLOW:-ci.yml}"

log() { printf '%s\n' "$*"; }
die() {
  printf 'sync-dev: %s\n' "$*" >&2
  exit 1
}

# `DRY_RUN` as an environment variable is how the GitHub workflow passes its
# `workflow_dispatch` input through: a boolean input arrives as the string
# "true" or "false", and it is read here rather than in the YAML, so the
# flag and the input cannot drift apart.
case "${DRY_RUN:-false}" in
  true | TRUE | True | 1 | yes) DRY_RUN=1 ;;
  false | FALSE | False | 0 | no | "") DRY_RUN=0 ;;
  *) die "DRY_RUN must be true or false, not '${DRY_RUN}'" ;;
esac
TARGET=""
CHECK_CI=1

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --target) TARGET="${2:?--target needs a sha}"; shift 2 ;;
    --no-ci-check) CHECK_CI=0; shift ;;
    -h | --help) sed -n '2,40p' "$0"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ -n "$REPO" ] || die "set GH_REPO (or GITHUB_REPOSITORY) to owner/name"

api() { gh api "$@"; }

# ── the commit to publish ────────────────────────────────────────────────
#
# `master`'s tip, unless the caller named one. The tip is only ever
# published after its CI is confirmed green — a commit nobody tested is not
# something `dev` should serve.
if [ -z "$TARGET" ]; then
  TARGET="$(api "repos/$REPO/git/refs/heads/master" --jq '.object.sha')"
  log "master is at $TARGET"
fi

# The same guard for the target: a sha is 40 hex characters, and an error
# body printed by `gh api` is not. Without this, a failed lookup would be
# published to `dev` as if it were a commit.
if ! printf '%s' "$TARGET" | grep -Eq '^[0-9a-f]{40}$'; then
  die "the API did not answer with a commit id for the target:
    got: $TARGET
    Nothing was changed."
fi

if [ "$CHECK_CI" -eq 1 ]; then
  # The LATEST run for this commit, not "any run". A commit can have a green
  # run and then a red one — a re-run after a flake, a failed merge commit
  # that was then amended, a matrix job that went red on the second attempt.
  # "Any green run" would publish a commit whose most recent word was red.
  #
  # The runs come back newest-first, so the first one is the latest.
  LATEST="$(api "repos/$REPO/actions/workflows/$CI_WORKFLOW/runs?head_sha=$TARGET&per_page=1" \
    --jq '(.workflow_runs | first) | if . == null then "none" else (.status + "/" + (.conclusion // "")) end')"
  case "$LATEST" in
    success/* | completed/success)
      log "CI is green for $TARGET"
      ;;
    none)
      die "$TARGET has no CI run — not publishing it to dev"
      ;;
    *)
      die "$TARGET's latest CI run is $LATEST — not publishing it to dev"
      ;;
  esac
fi

# ── where `dev` is ───────────────────────────────────────────────────────
#
# Which endpoint to ask is the whole difficulty here.
#
# `git/refs/heads/dev` answers 404 when the branch does not exist, and `gh
# api` prints the **error body to stdout** before exiting non-zero. So a
# "dev is missing" check written as "is the answer empty?" captures the
# 404 JSON body — a 132-character blob that is not a sha — and the script
# goes on to treat it as one.
#
# `git/matching-refs/heads/dev` answers **200 with an empty array** when
# the branch does not exist. There is no error body to confuse the answer,
# so "is the answer empty?" means exactly "does dev not exist?".
#
# The old way was not merely untidy; it was broken in production. The
# "dev is missing → recreate it" branch could not be reached: the script
# carried a JSON blob forward, `compare` against that blob 404'd, and the
# run aborted with a confusing "Not Found" instead of recreating the
# branch. The unit test did not catch it because its stub exited with an
# empty stdout, which is not what `gh api` does.
# The answer has to distinguish three things, not two:
#
#   · a sha          → `dev` exists and is at that commit
#   · an empty array → `dev` does not exist (recreate it)
#   · an error       → the API could not be reached, or answered badly
#
# A network failure and a missing branch must NOT look alike. `gh api`
# exits non-zero on both a 404 and a connection failure, and `|| true`
# would collapse them into "no answer" — which this script would then read
# as "`dev` does not exist" and RECREATE it. A flaky network would delete
# and re-create the branch. So the exit status is captured separately from
# the body, and only a genuinely empty answer is treated as "missing".
REF_BODY=""
REF_STATUS=0
REF_BODY="$(api "repos/$REPO/git/matching-refs/heads/dev" --jq '.[0].object.sha // ""' 2>/dev/null)" || REF_STATUS=$?

if [ "$REF_STATUS" -ne 0 ]; then
  # The API could not be reached, or refused. This is not evidence that
  # `dev` is missing — it is evidence that we do not know, and "we do not
  # know" must never be acted on by deleting a branch.
  die "could not read 'dev' from the API (gh api exited $REF_STATUS).
    That is a failure to ASK, not an answer saying dev is missing, so
    nothing was changed. Check the network and try again."
fi

CURRENT="$REF_BODY"

# A sha is 40 hex characters. Anything else is not a commit id — most likely
# an error body that `gh api` printed to stdout, which is what it does for
# a 404. Treating that as a sha would make every later step talk about a
# commit that does not exist.
if [ -n "$CURRENT" ] && ! printf '%s' "$CURRENT" | grep -Eq '^[0-9a-f]{40}$'; then
  die "the API did not answer with a commit id for dev:
    got: $CURRENT
    'dev' may not exist, or the API answered with an error. Nothing was
    changed — look at the answer above before trying again."
fi

if [ -z "$CURRENT" ]; then
  log "dev does not exist — recreating it at $TARGET"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "would create refs/heads/dev -> $TARGET"
    exit 0
  fi
  api "repos/$REPO/git/refs" --method POST \
    -f ref="refs/heads/dev" -f sha="$TARGET" --silent
  log "dev now points at $TARGET"
  exit 0
fi

log "dev is at $CURRENT"

# ── the three ways the two can differ ───────────────────────────────────
#
# `compare/<base>...<head>` describes the HEAD's position relative to the
# BASE:
#   "identical" — they point at the same commit
#   "ahead"     — head has commits base does not
#   "behind"    — base has commits head does not
#   "diverged"  — each has commits the other lacks
#
# The direction matters, and it is the opposite of what it looks like. Two
# comparisons are needed, because one cannot tell all four states apart:
#
#   compare/dev...target  — is the TARGET ahead of dev?
#   compare/target...dev  — is dev ahead of the TARGET?
#
# Both "ahead" at once means each has commits the other lacks: a divergence.
# Only the first "ahead" means dev is simply behind and needs a
# fast-forward. Only the second means the target is an older commit — which
# happens on the workflow_run path when `master` has already moved on, and
# which is not an error: dev mirroring an older green commit is still a
# mirror, just not of the newest one.
DEV_VS_TARGET="$(api "repos/$REPO/compare/$CURRENT...$TARGET" --jq '.status')"
TARGET_VS_DEV="$(api "repos/$REPO/compare/$TARGET...$CURRENT" --jq '.status')"

if [ "$DEV_VS_TARGET" = "identical" ]; then
  log "dev already mirrors the target — nothing to do"
  exit 0
fi

if [ "$DEV_VS_TARGET" = "ahead" ] && [ "$TARGET_VS_DEV" = "behind" ]; then
  log "dev is behind the target — fast-forwarding dev to $TARGET"
  if [ "$DRY_RUN" -eq 1 ]; then
    log "would move refs/heads/dev $CURRENT -> $TARGET"
    exit 0
  fi
  # No --force. A mirror is moved forward, never rewritten. If this ever
  # fails with "not a fast-forward", `dev` has diverged and the divergence
  # branch below reports it with the command that recovers it.
  api "repos/$REPO/git/refs/heads/dev" --method PATCH \
    -f sha="$TARGET" --silent
  log "dev now points at $TARGET"
  exit 0
fi

if [ "$DEV_VS_TARGET" = "behind" ]; then
  # The target is an OLDER commit than dev — dev already mirrors something
  # at least as new. Holding the newer one is correct: a mirror publishes
  # what has been tested, and the target was tested too, but dev's copy is
  # not behind it.
  log "dev ($CURRENT) is already at or ahead of the target ($TARGET) — nothing to do"
  exit 0
fi

# Both "ahead": each side has commits the other lacks. `dev` is no longer a
# mirror, and those commits are nobody's work. Rewriting them away without a
# human looking is not this script's call, so it fails loudly and prints the
# command that recovers it.
die "dev has diverged from the target and was left alone.
    dev:    $CURRENT
    target: $TARGET
    'dev' is a mirror — those commits are not anyone's work. To reset it:
      gh api repos/$REPO/git/refs/heads/dev --method DELETE
      scripts/sync-dev.sh
    (or, if the commits on dev are work worth keeping, land them on master
    first, then let the mirror catch up.)"
