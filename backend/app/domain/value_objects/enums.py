from __future__ import annotations

from enum import Enum

#: 四个工作负载类型。**唯一一份清单** —— 工作负载列表、聚合日志、AI 提示头
#: 三处都从这里取。它们说的是同一件事「能展开成 Pod 的那四种对象」：那里
#: 加一个 kind，另两处自动认得；拆成多份的话，三处就会各说各的。
#:
#: 顺序也是 kind 分面里出现的顺序。
WORKLOAD_KINDS = ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet")


class PodPhase(str, Enum):
    """K8s Pod lifecycle phase. Strict — invalid values raise."""

    PENDING = "Pending"
    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"
    UNKNOWN = "Unknown"

    @classmethod
    def parse(cls, raw: str | None) -> "PodPhase":
        if not raw:
            return cls.UNKNOWN
        try:
            return cls(raw)
        except ValueError:
            return cls.UNKNOWN

    @property
    def is_healthy(self) -> bool:
        return self in (PodPhase.RUNNING, PodPhase.SUCCEEDED)


class ContainerState(str, Enum):
    RUNNING = "running"
    WAITING = "waiting"
    TERMINATED = "terminated"
    UNKNOWN = "unknown"


class NodeStatus(str, Enum):
    READY = "Ready"
    NOT_READY = "NotReady"
    UNKNOWN = "Unknown"


class LogSeverity(str, Enum):
    """Universal log severity. Maps to UI palette + filtering."""

    TRACE = "trace"
    DEBUG = "debug"
    INFO = "info"
    NOTICE = "notice"
    WARN = "warn"
    ERROR = "error"
    CRITICAL = "critical"
    FATAL = "fatal"
    UNKNOWN = "unknown"

    @classmethod
    def ordered(cls) -> list["LogSeverity"]:
        return [
            cls.TRACE, cls.DEBUG, cls.INFO, cls.NOTICE,
            cls.WARN, cls.ERROR, cls.CRITICAL, cls.FATAL, cls.UNKNOWN,
        ]

    def rank(self) -> int:
        """Ordering for threshold comparisons; UNKNOWN has no rank (-1).

        `ordered()` still lists UNKNOWN last for display, but a line whose
        severity could not be determined must never pass an "error or worse"
        filter just because UNKNOWN sorted last.
        """
        if self is LogSeverity.UNKNOWN:
            return -1
        return self.ordered().index(self)

    def is_at_least(self, threshold: "LogSeverity") -> bool:
        if self is LogSeverity.UNKNOWN or threshold is LogSeverity.UNKNOWN:
            return False
        return self.rank() >= threshold.rank()

    @property
    def color_var(self) -> str:
        # CSS variable name; resolved by frontend theme
        return {
            LogSeverity.TRACE: "--log-trace",
            LogSeverity.DEBUG: "--log-debug",
            LogSeverity.INFO: "--log-info",
            LogSeverity.NOTICE: "--log-notice",
            LogSeverity.WARN: "--log-warn",
            LogSeverity.ERROR: "--log-error",
            LogSeverity.CRITICAL: "--log-critical",
            LogSeverity.FATAL: "--log-fatal",
            LogSeverity.UNKNOWN: "--log-unknown",
        }[self]
