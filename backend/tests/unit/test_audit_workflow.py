"""The scheduled CVE audit workflow is code too — pin what it must keep doing.

Why scheduled and not a required check on `ci.yml`: whether an upstream
package has a published CVE is not a property of this commit, so a
required check would turn red on an unchanged tree and block every merge.
That decision is written down in docs/audit/03-TEST-SUITE-AUDIT.md
(leftover #5) and is pinned here so a later "let's also add it to CI"
refactor has to notice what it is deleting.
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
AUDIT = WORKFLOWS / "audit.yml"
CI = WORKFLOWS / "ci.yml"


def _audit_workflow() -> dict:
    yaml = pytest.importorskip("yaml")
    assert AUDIT.is_file(), ".github/workflows/audit.yml 不存在"
    return yaml.safe_load(AUDIT.read_text(encoding="utf-8"))


def test_the_audit_workflow_is_valid_yaml_and_scheduled() -> None:
    workflow = _audit_workflow()
    # PyYAML reads `on:` as boolean True (YAML 1.1 quirk).
    triggers = workflow.get("on", workflow.get(True)) or {}
    assert "schedule" in triggers, "audit 必须定时跑（schedule），否则 CVE 门禁形同不存在"
    assert "workflow_dispatch" in triggers, "audit 必须能手动触发（workflow_dispatch）"


def test_the_audit_workflow_runs_both_audits() -> None:
    workflow = _audit_workflow()
    steps = [
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
    ]
    runs = "\n".join(str(step.get("run", "")) for step in steps)
    assert "pip-audit -r backend/requirements.txt" in runs
    assert "pnpm audit --prod --audit-level high" in runs


def test_the_audit_workflow_is_not_a_required_check_on_ci() -> None:
    """The required check layer stays offline: a new CVE elsewhere must not
    turn an unrelated PR red. If someone moves the audit into ci.yml, this
    fails and forces them to re-read the reasoning above."""
    ci = CI.read_text(encoding="utf-8")
    assert "pip-audit" not in ci
    assert "pnpm audit" not in ci
