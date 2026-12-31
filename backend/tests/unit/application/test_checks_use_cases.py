"""检查器用例：`skipped_rules` —— 读不到的规则族必须说出来。

一条规则在读不到它的数据时 `return` 掉（那是「不说没验证过的话」），但
DTO 上没有痕迹的话，界面照样说「38 条规则全部通过」—— 其中三四条根本没
跑过。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.checks import ChecksUseCases
from app.domain.entities.checks import ClusterSnapshot


class _Repo:
    def __init__(self, snap: ClusterSnapshot) -> None:
        self._snap = snap

    async def read_check_snapshot(self, cluster, namespace):
        return self._snap


async def _list(snap: ClusterSnapshot, scope: str):
    return await ChecksUseCases(scope, _Repo(snap)).list_checks(None, None)


async def test_a_fully_readable_snapshot_skips_nothing():
    out = await _list(ClusterSnapshot(deprecated_api_served=()), "t-all-ok")
    assert out.skipped_rules == []


async def test_unreadable_pdbs_marks_the_pdb_rules_skipped():
    out = await _list(
        ClusterSnapshot(pdbs_readable=False, deprecated_api_served=()), "t-pdb",
    )
    assert "workload.single_replica_no_pdb" in out.skipped_rules
    assert "cluster.pdb_selects_nothing" in out.skipped_rules
    assert "cluster.pdb_blocks_eviction" in out.skipped_rules


async def test_unreadable_netpols_marks_the_netpol_rules_skipped():
    out = await _list(
        ClusterSnapshot(netpols_readable=False, deprecated_api_served=()), "t-np",
    )
    assert "cluster.namespace_without_netpol" in out.skipped_rules
    assert "cluster.netpol_deny_all" in out.skipped_rules


async def test_unreadable_discovery_marks_the_deprecated_rule_skipped():
    out = await _list(ClusterSnapshot(deprecated_api_served=None), "t-disc")
    assert "cluster.deprecated_api_served" in out.skipped_rules


async def test_skipped_rules_are_not_invented_for_readable_families():
    """只报真的读不到的那一族 —— 不能把「没跳过」说成「跳过了」。"""
    out = await _list(ClusterSnapshot(pdbs_readable=False, deprecated_api_served=()), "t-only-pdb")
    assert out.skipped_rules == [
        "workload.single_replica_no_pdb",
        "cluster.pdb_selects_nothing",
        "cluster.pdb_blocks_eviction",
    ]
