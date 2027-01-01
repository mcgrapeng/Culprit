"""证据预算 —— 把要发给模型的行裁到能装进上下文的体量，并说清楚裁了什么。

## 为什么需要它

以前只有「最多 500 行」这一道闸，但一行可以是 8000 字符（DTO 的上限）。
500 × 8000 = 4M 字符，远远超出任何模型的上下文窗口 —— 而失败要等到
provider 返回 `context_length` 才发生，读者看到一句「输入超出模型上下文
上限」却不知道是哪 500 行里出了问题。

预算是**服务端**的决定：浏览器能改自己发来的行数，改不了服务端实际送出
的那一份（与遮蔽同一条纪律）。

## 为什么按 token 而不是按字符

按字符的预算是把中文和英文当同一种东西：同样 32,000 字符，英文约 8k token，
中文却是 16k–32k token（BPE 里一个汉字通常就是一个 token，甚至更费）。
同一个字符数对英文模型是浪费，对中文日志则直接超限。

所以这里**估算 token**，并且往保守的方向估（宁可少发也不撑爆）：

- CJK 字符（汉字 / 假名 / 谚文 / 全角标点）：**1 token / 字** —— 真实值
  大约 1–1.5 字/token，所以这是高估，不会低估 token 数；
- 其余（拉丁字母、数字、标点、空白）：**3 字符 / token** —— 英文真实约
  4 字符/token，保守但不至于把英文预算砍掉一半。

换行每行 +1 token。估算没有外部依赖（不引 tokenizer），是纯函数。

## 裁的方向

保留**最近**的那一段（与 `window=last` 同向）：故障排查通常在看刚发生的
事，而日志里的尾部是连锁症状出现的时刻。裁掉的越多，越要在 `scope` 里
说明 —— 模型不能把截取后的段落当成完整证据。
"""
from __future__ import annotations

#: 默认的证据 token 预算（按模型上下文 32k+ 留足输出与提示词余量）。
DEFAULT_EVIDENCE_BUDGET_TOKENS = 8_000

#: 单行被截断时加在末尾的可见标记。
TRUNCATION_MARK = " …[truncated]"

#: 非 CJK 文本的保守比率：3 字符算 1 token（英文真实约 4 字符/token）。
LATIN_CHARS_PER_TOKEN = 3

#: CJK 字符的保守比率：1 token / 字。
CJK_TOKENS_PER_CHAR = 1


def _is_cjk(ch: str) -> bool:
    """CJK 与全角字符 —— 这些在 BPE 里最费 token。

    涵盖：CJK 统一表意文字（含扩展 A）、平假名/片假名、谚文、CJK 标点、
    全角 ASCII 变体。漏掉哪一段都只会让估算**偏低**，所以宁可多判。
    """
    code = ord(ch)
    return (
        0x3040 <= code <= 0x30FF      # 平假名 / 片假名
        or 0x3400 <= code <= 0x4DBF    # CJK 扩展 A
        or 0x4E00 <= code <= 0x9FFF    # CJK 统一表意文字
        or 0xAC00 <= code <= 0xD7AF    # 谚文
        or 0x3000 <= code <= 0x303F    # CJK 标点
        or 0xFF00 <= code <= 0xFFEF    # 全角字符
    )


def estimate_tokens(text: str) -> int:
    """保守估算一段文本的 token 数（见模块文档的比率）。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if _is_cjk(ch))
    latin = len(text) - cjk
    return cjk * CJK_TOKENS_PER_CHAR + (
        latin + LATIN_CHARS_PER_TOKEN - 1
    ) // LATIN_CHARS_PER_TOKEN


def truncate_to_tokens(line: str, room_tokens: int) -> str:
    """把一行截到 `room_tokens` 之内，末尾加可见标记。

    找不到任何能放下的前缀时返回标记本身（`fit_lines_budget` 的第一行保底）。
    """
    mark_tokens = estimate_tokens(TRUNCATION_MARK)
    prefix_room = room_tokens - mark_tokens
    if prefix_room <= 0:
        return TRUNCATION_MARK
    # `estimate_tokens` 对前缀长度单调，二分找最大的放得下的前缀。
    lo, hi = 0, len(line)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(line[:mid]) <= prefix_room:
            lo = mid
        else:
            hi = mid - 1
    return line[:lo] + TRUNCATION_MARK


def fit_lines_budget(
    log_lines: list[str],
    max_tokens: int = DEFAULT_EVIDENCE_BUDGET_TOKENS,
    keep_head: bool = False,
) -> tuple[list[str], int]:
    """保留若干行，使估算的总 token 数不超过 `max_tokens`。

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
    if max_tokens <= 0:
        return [], len(log_lines)

    total = 0
    kept: list[str] = []
    # 保头时从前往后累加、保留头部；保尾时反过来。
    ordered = log_lines if keep_head else list(reversed(log_lines))
    for line in ordered:
        cost = estimate_tokens(line) + 1  # 换行
        if total + cost <= max_tokens:
            kept.append(line)
            total += cost
            continue
        if not kept:
            # 第一条要保留的行自己就超预算：截断它，保证非空。
            kept.append(truncate_to_tokens(line, max_tokens))
        break
    if not keep_head:
        kept.reverse()
    dropped = len(log_lines) - len(kept)
    return kept, dropped
