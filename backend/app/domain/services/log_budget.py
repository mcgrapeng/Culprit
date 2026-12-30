"""证据预算 —— 把要发给模型的行裁到能装进上下文的体量，并说清楚裁了什么。

## 为什么需要它

以前只有「最多 500 行」这一道闸，但一行可以是 8000 字符（DTO 的上限）。
500 × 8000 = 4M 字符，远远超出任何模型的上下文窗口 —— 而失败要等到
provider 返回 `context_length` 才发生，读者看到一句「输入超出模型上下文
上限」却不知道是哪 500 行里出了问题。

预算是**服务端**的决定：浏览器能改自己发来的行数，改不了服务端实际送出
的那一份（与遮蔽同一条纪律）。

## 裁的方向

保留**最近**的那一段（与 `window=last` 同向）：故障排查通常在看刚发生的
事，而日志里的尾部是连锁症状出现的时刻。裁掉的越多，越要在 `scope` 里
说明 —— 模型不能把截取后的段落当成完整证据。
"""
from __future__ import annotations

#: 默认的证据字符预算（约 8k–12k tokens，按模型上下文 32k+ 留足输出余量）。
DEFAULT_EVIDENCE_BUDGET_CHARS = 32_000

#: 单行被截断时加在末尾的可见标记。
TRUNCATION_MARK = " …[truncated]"


def fit_lines_budget(
    log_lines: list[str],
    max_chars: int = DEFAULT_EVIDENCE_BUDGET_CHARS,
    keep_head: bool = False,
) -> tuple[list[str], int]:
    """保留若干行，使总字符数不超过 `max_chars`。

    返回 `(保留的行, 裁掉的行数)`。

    - 预算足够 → 原样返回，裁掉 0 行。
    - 保尾模式下连最后一行都超预算 → 截断那一行本身（保留开头，加可见标记），
      而不是返回空列表让模型以为「没有日志」。

    `keep_head=False`（默认）保**尾部**：故障排查通常在看刚发生的事，而日志尾部
    是连锁症状出现的时刻。

    `keep_head=True` 保**头部** —— 读者**逐行选中**的行根因在前面：框选 800 行
    是为了让模型看从首次报错开始的那一段，保尾会把它丢掉、只留一串连锁症状的
    尾巴。裁掉的量照旧如实返回（行数闸 `_bounded` 同样不裁选中行）。
    """
    if not log_lines:
        return [], 0
    if max_chars <= 0:
        return [], len(log_lines)

    total = 0
    kept: list[str] = []
    # 保头时从前往后累加、保留头部；保尾时反过来。
    ordered = log_lines if keep_head else list(reversed(log_lines))
    for line in ordered:
        cost = len(line) + 1  # 换行
        if total + cost <= max_chars:
            kept.append(line)
            total += cost
            continue
        if not kept:
            # 第一条要保留的行自己就超预算：截断它，保证非空。
            room = max_chars - len(TRUNCATION_MARK)
            if room <= 0:
                kept.append(TRUNCATION_MARK[-(max_chars):])
            else:
                kept.append(line[:room] + TRUNCATION_MARK)
        break
    if not keep_head:
        kept.reverse()
    dropped = len(log_lines) - len(kept)
    return kept, dropped
