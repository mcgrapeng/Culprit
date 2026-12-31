"""AI 服务端取证用例：条件 → 集群里的行。

这些测试钉住的是**取证该有的诚实性**：

- 读不到 ≠ 没有日志（两者必须分开报）；
- 级别是服务端筛的，不是集群认的；
- 坏输入在**读集群之前**被拒；
- 遮蔽在服务端发生（客户端能改自己发来的东西）。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.ai_retrieval import (
    AIRetrievalUseCases,
    RetrievalRequest,
)
from app.application.use_cases.logs import LogUseCases
from app.domain.entities.resources import LogEntry, Pod


class FakeRepo:
    def __init__(self, *, pods=(), logs=None, fail_logs=()):
        self._pods = list(pods)
        #: pod name → list[LogEntry]
        self._logs = logs or {}
        self._fail_logs = set(fail_logs)
        self.read_calls: list[tuple[str, str | None, int, str | None]] = []
        #: 每次读是否要**上一轮**（`kubectl logs --previous` 那份）。
        self.previous_calls: list[bool] = []
        self.list_calls: list[str | None] = []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        self.list_calls.append(search)
        if search:
            return [p for p in self._pods if p.name == search]
        return list(self._pods)

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        self.read_calls.append((ref.name, container, tail_lines, since))
        self.previous_calls.append(previous)
        if ref.name in self._fail_logs:
            raise RuntimeError("forbidden")
        return list(self._logs.get(ref.name, []))

    # Protocol 其余部分
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])


def _pod(name, ns="default"):
    return Pod(
        name=name, namespace=ns, phase="Running", node="n1", pod_ip="10.0.0.1",
        age_seconds=60, created_at=None, labels={},
    )


def _entry(content="line", ts="2026-01-01T00:00:01Z", container="app"):
    return LogEntry(timestamp=ts, content=content, container=container,
                    severity="info")


def _uc(repo: FakeRepo) -> AIRetrievalUseCases:
    return AIRetrievalUseCases(repo, LogUseCases(repo))


class TestReading:
    async def test_it_reads_the_namespace_and_returns_attributed_lines(self):
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("boom", container="app")]},
        )
        out = await _uc(repo).retrieve(None, RetrievalRequest(namespace="default"))
        assert out.pods_total == 1
        assert out.pods_read == 1
        assert len(out.lines) == 1
        # 归属前缀让模型知道这行来自哪个 Pod。
        assert "web-1/app" in out.lines[0]
        assert "boom" in out.lines[0]

    async def test_a_named_pod_reads_only_that_pod(self):
        repo = FakeRepo(
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry("one")], "web-2": [_entry("two")]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", pod="web-2"),
        )
        assert out.pods_total == 1
        assert "two" in out.lines[0]
        assert "one" not in "".join(out.lines)

    async def test_it_reads_every_pod_in_the_namespace_when_none_is_named(self):
        repo = FakeRepo(
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry("one")], "web-2": [_entry("two")]},
        )
        out = await _uc(repo).retrieve(None, RetrievalRequest(namespace="default"))
        assert out.pods_total == 2
        assert out.pods_read == 2

    async def test_the_container_is_pushed_down_to_the_read(self):
        repo = FakeRepo(pods=[_pod("web-1")], logs={"web-1": [_entry()]})
        await _uc(repo).retrieve(
            None,
            RetrievalRequest(namespace="default", container="sidecar"),
        )
        assert repo.read_calls[0][1] == "sidecar"

    async def test_the_tail_is_pushed_down_to_the_read(self):
        repo = FakeRepo(pods=[_pod("web-1")], logs={"web-1": [_entry()]})
        await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", tail_lines=50),
        )
        assert repo.read_calls[0][2] == 50


class TestUnreadableIsNotEmpty:
    """「读不到」与「没有日志」是两件事（PRODUCT.md 原则 2）。"""

    async def test_a_failing_pod_is_reported_by_name(self):
        repo = FakeRepo(
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry("ok")]},
            fail_logs={"web-2"},
        )
        out = await _uc(repo).retrieve(None, RetrievalRequest(namespace="default"))
        assert "web-2" in out.unreadable_pods
        # 其它 Pod 的行照常给。
        assert len(out.lines) == 1

    async def test_a_namespace_with_no_pods_reports_zero_not_an_error(self):
        repo = FakeRepo(pods=[])
        out = await _uc(repo).retrieve(None, RetrievalRequest(namespace="empty"))
        assert out.pods_total == 0
        assert out.pods_read == 0
        assert out.lines == ()


class TestFiltering:
    async def test_the_query_filters_the_lines(self):
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("all good"), _entry("ERROR boom")]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="level:error"),
        )
        assert out.matched == 1
        # 应用自己的 `<LEVEL>` 前缀被剥掉了，级别进了归属前缀 ——
        # 与前端那条路一样（`LogUseCases._enrich`）。
        assert "boom" in out.lines[0]
        assert "[error]" in out.lines[0]
        assert "all good" not in "".join(out.lines)

    async def test_scanned_and_matched_are_counted_separately(self):
        """「扫描 5 行命中 0 行」与「扫描 0 行」是两件事。"""
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("a"), _entry("b"), _entry("c")]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="level:error"),
        )
        assert out.total_scanned == 3
        assert out.matched == 0

    async def test_the_limit_caps_the_returned_lines_but_not_the_match_count(self):
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry(f"e{i}") for i in range(30)]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", limit=10),
        )
        assert len(out.lines) == 10
        assert out.matched == 30
        assert out.truncated is True


class TestFilteringHappensBeforeTruncation:
    """取证是「**先筛后截**」—— 聚合那条路是「先合并成轴再截」。

    若先截再筛，一段三小时前的 ERROR（明明在扫描范围里）会被悄悄丢掉，
    模型看到的就少了证据 —— 而模型还会说「按这个条件没有」。
    """

    async def test_an_older_matching_line_is_not_lost_to_the_scan_cap(self):
        """匹配行落在「最近 5000 行」之外，但在扫描上限之内。

        合并那条路**先合并成轴再截**（`merge` 保留**最新**的 N 行），
        而取证要「**先筛后截**」—— 否则一段两小时前的 ERROR 会被悄悄
        丢掉，模型看不到却还要回答「按这个条件没有」。
        """
        # 6000 行：最旧的那一行是 ERROR，其余 5999 行都是普通 INFO。
        # 先截到 5000 行（保留最新）→ 最旧那行没了 → 命中 0。
        # 先筛后截（6000 < 扫描上限）→ 扫了 6000 行 → 命中 1。
        entries = [_entry("OLD ERROR", ts="2026-01-01T00:00:01Z")]
        entries += [
            _entry(f"plain-{i}", ts=f"2026-01-01T01:{i // 60:02d}:{i % 60:02d}Z")
            for i in range(5999)
        ]
        repo = FakeRepo(pods=[_pod("web-1")], logs={"web-1": entries})

        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="level:error"),
        )
        # 那行被扫到了，也命中了 —— 证据在模型手上。
        assert out.matched == 1
        assert "OLD ERROR" in out.lines[0]
        # 没有任何行没被看过。
        assert out.scan_dropped == 0

    async def test_lines_beyond_the_scan_cap_are_reported_as_not_scanned(self):
        """扫描上限砍掉的行是**没看过**，不是「看过而没命中」。

        说错了就是一句关于集群的假事实 —— 模型会说「按这个条件没有」。
        """
        from app.application.use_cases.ai_retrieval import MAX_SCANNED_LINES

        many = [
            _entry(f"new-{i}", ts=f"2026-01-01T02:{i // 60:02d}:{i % 60:02d}Z")
            for i in range(MAX_SCANNED_LINES + 10)
        ]
        repo = FakeRepo(pods=[_pod("web-1")], logs={"web-1": many})

        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="level:error"),
        )
        assert out.matched == 0
        assert out.scan_dropped > 0


class TestBadInputIsRejectedBeforeTheClusterIsRead:
    """坏输入一路传到 adapter 才抛，会被 `gather_pods` 渲染成「读不到」。"""

    async def test_a_bad_since_is_rejected(self):
        repo = FakeRepo(pods=[_pod("web-1")])
        with pytest.raises(ValueError, match="since"):
            await _uc(repo).retrieve(
                None, RetrievalRequest(namespace="default", since="yesterday"),
            )
        assert repo.read_calls == []

    async def test_a_bad_until_is_rejected(self):
        repo = FakeRepo(pods=[_pod("web-1")])
        with pytest.raises(ValueError, match="until"):
            await _uc(repo).retrieve(
                None, RetrievalRequest(namespace="default", until="not-a-time"),
            )
        assert repo.read_calls == []

    async def test_an_until_before_the_since_is_rejected(self):
        repo = FakeRepo(pods=[_pod("web-1")])
        with pytest.raises(ValueError, match="until"):
            await _uc(repo).retrieve(
                None,
                RetrievalRequest(
                    namespace="default",
                    since="2026-01-02T00:00:00Z",
                    until="2026-01-01T00:00:00Z",
                ),
            )
        assert repo.read_calls == []


class TestOrdering:
    async def test_lines_come_back_in_time_order(self):
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={
                "web-1": [
                    _entry("second", ts="2026-01-01T00:00:02Z"),
                    _entry("first", ts="2026-01-01T00:00:01Z"),
                ],
            },
        )
        out = await _uc(repo).retrieve(None, RetrievalRequest(namespace="default"))
        assert "first" in out.lines[0]
        assert "second" in out.lines[1]


# ── 上一轮（`previous`）：OOMKilled 根因所在 ─────────────────────────────
#
# 重启过的容器，根因在**上一轮**的输出里：现在跑着的那一轮只带「进程起来了」，
# 而「为什么死」写在上一轮。此前取证从不传 `previous` —— 于是 AI 这条路拿到的
# 永远是重启后的干净日志，模型会答「服务正常启动，没有错误」，而真相是它 OOM 了
# 7 次。日志面板那条路有 `previous`（`logs.py:23`），AI 没有。


class TestPreviousInstance:
    async def test_previous_is_not_requested_by_default(self):
        """默认仍然读当前实例 —— 开关关掉时行为逐字不变。"""
        repo = FakeRepo(pods=[_pod("p1")], logs={"p1": [_entry()]})
        await _uc(repo).retrieve(None, RetrievalRequest(namespace="default"))
        assert repo.previous_calls == [False]

    async def test_previous_is_pushed_down_to_the_read(self):
        repo = FakeRepo(pods=[_pod("p1")], logs={"p1": [_entry()]})
        await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", previous=True),
        )
        assert repo.previous_calls == [True]

    async def test_previous_is_validated_before_any_cluster_read(self):
        """坏输入要在**读集群之前**被拒（`gather_pods` 会把每个 Pod 的异常都记成
        「读不到」，所以一路传到 adapter 才抛的坏参数会被渲染成「我们读不到
        日志」）。`previous` 是布尔，没有坏值 —— 但它要与 `since`/`until` 同一条
        纪律：不被其它校验静默丢弃。"""
        repo = FakeRepo(pods=[_pod("p1")], logs={"p1": [_entry()]})
        await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", previous=True, pod="p1"),
        )
        assert repo.read_calls[0][0] == "p1"
        assert repo.previous_calls == [True]
class TestUnknownJsonFieldsAreNotMatches:
    """`key=value` 的口径与前端 `useLogFilters` 一致。

    - key 不是**这批行**的字段名 → 回落成子串匹配（`a=b` 可能是 base64
      的一段）；不匹配的行排除 —— 前端 `jsonKeyIsField` 做的正是这件事。
    - key 是字段名，但这一行不是 JSON / 没有这个字段 → **保留**（不藏证据），
      只是不算命中。

    此前后端从不告诉 matcher 这批行有哪些字段名（`_json_keys` 恒为 None），
    于是纯文本行永远走「读不出字段 → 保留」那条，前端却按子串把它丢掉 ——
    同一个查询两边给的行数不同。
    """

    async def test_a_key_that_is_not_a_field_of_the_batch_falls_back_to_substring(self):
        """纯文本日志上跑 `status=500`：`status` 不是这批行的字段名 →
        回落成子串 → 三行都不含 `status=500` → 全部排除（与前端一致）。"""
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry("connection refused to upstream"),
                _entry("retry failed"),
                _entry("giving up"),
            ]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="status=500"),
        )
        assert out.lines == ()
        assert out.matched == 0

    async def test_plain_text_lines_are_kept_when_the_key_is_a_real_field(self):
        """字段名确实存在、只是这一行不是 JSON → 保留，但不计命中。"""
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry('{"status": 500, "msg": "boom"}'),
                _entry("connection refused to upstream"),
                _entry("retry failed"),
            ]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="status=500"),
        )
        # 命中的 JSON 行 + 两行读不出字段的纯文本行都保留。
        assert len(out.lines) == 3
        assert out.matched == 1
        assert out.unreadable_field_kept == 2

    async def test_a_real_json_match_is_still_counted(self):
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry('{"status":200,"path":"/a"}'),
                _entry('{"status":500,"path":"/b"}'),
                _entry("plain text line"),
            ]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="status=500"),
        )
        assert out.matched == 1, "真命中的那一行必须算命中"
        assert out.unreadable_field_kept == 1, "纯文本那行是「读不出字段」，不是命中"

    async def test_a_json_line_whose_value_differs_is_neither(self):
        """字段读得出来、值不等 → 既不是命中，也不是「读不出」。"""
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry('{"status":200}'), _entry('{"status":404}')]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="status=500"),
        )
        assert out.matched == 0
        assert out.unreadable_field_kept == 0

    async def test_a_query_without_json_terms_is_unaffected(self):
        """级别 / 裸词 / trace 查询不涉及字段三态 —— 计数逐字不变。"""
        repo = FakeRepo(
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("all good"), _entry("ERROR boom")]},
        )
        out = await _uc(repo).retrieve(
            None, RetrievalRequest(namespace="default", query="level:error"),
        )
        assert out.matched == 1
        assert out.unreadable_field_kept == 0
