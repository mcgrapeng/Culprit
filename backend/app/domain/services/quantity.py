"""K8s 资源数量字符串的解析。

两处要用，格式不一样：

- `resources.limits.cpu` / `allocatable.cpu` —— `500m`（毫核）、`2`（核）；
- `metrics.k8s.io` 的 `usage.cpu` —— `123456789n`（**纳**核）。

而 `memory` 两边都是字节数或带单位的字符串（`128Mi`、`1073741824`）。

这里把三套单位统一成「核」与「字节」两个量纲，解析不出来就返回 None ——
**不返回 0**。0 意味着「这个容器用了 0 核」，而读不到是关于权限与
metrics-server 存在性的事实，两者是两件事。
"""
from __future__ import annotations

#: 十进制后缀 → 倍数（K8s 的 SI 单位）。
_DECIMAL = {"k": 1_000, "M": 1_000_000, "G": 1_000_000_000, "T": 1_000_000_000_000}
#: 二进制后缀 → 倍数（K8s 的 IEC 单位）。
_BINARY = {
    "Ki": 1024,
    "Mi": 1024**2,
    "Gi": 1024**3,
    "Ti": 1024**4,
    "Pi": 1024**5,
}


def parse_cpu_cores(raw: str | None) -> float | None:
    """CPU 数量字符串 → **核**（float）。

    支持 `500m`（0.5 核）、`2`（2 核）、`123456789n`（0.123456789 核）。
    读不到或格式不认识 → None。
    """
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if text.endswith("n"):
            # 纳核 —— metrics.k8s.io 的 usage.cpu 原生单位。
            return int(text[:-1]) / 1_000_000_000
        if text.endswith("m"):
            # 毫核 —— resources.limits.cpu 常见写法。
            return int(text[:-1]) / 1_000
        if text.endswith("u"):
            # 微核。
            return int(text[:-1]) / 1_000_000
        return float(text)
    except ValueError:
        return None


def parse_memory_bytes(raw: str | None) -> int | None:
    """内存数量字符串 → **字节**（int）。

    支持 `128Mi`、`1Gi`、`1073741824`。读不到或格式不认识 → None。
    """
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        for suffix, factor in _BINARY.items():
            if text.endswith(suffix):
                return int(float(text[: -len(suffix)]) * factor)
        for suffix, factor in _DECIMAL.items():
            if text.endswith(suffix):
                return int(float(text[: -len(suffix)]) * factor)
        # 无后缀 —— 已经是字节。
        return int(float(text))
    except ValueError:
        return None
