"""证据 token 预算：裁掉前面、保留最近，且不制造空证据。

预算的单位是 **token**（不是字符）：同一个字符数在中文日志上是英文的 2–4 倍
token，写死字符数的预算对中文是撑爆、对英文是浪费。
"""
from app.domain.services.log_budget import (
    TRUNCATION_MARK,
    estimate_tokens,
    fit_lines_budget,
    truncate_to_tokens,
)


def test_under_budget_is_untouched():
    lines = ["a", "b", "c"]
    kept, dropped = fit_lines_budget(lines, 100)
    assert kept == lines
    assert dropped == 0


def test_over_budget_keeps_the_tail_and_reports_dropped():
    lines = ["x" * 10 for _ in range(10)]
    # 每行 10 个拉丁字符 = 4 token + 1 换行 = 5；25 token 放得下 5 行。
    kept, dropped = fit_lines_budget(lines, 25)
    assert dropped > 0
    assert len(kept) == 5
    assert kept == lines[-5:]


def test_a_single_line_over_budget_is_truncated_not_dropped():
    """最后一行自己就超预算：截断它，而不是返回空列表。"""
    kept, dropped = fit_lines_budget(["y" * 100], 30)
    assert len(kept) == 1
    assert dropped == 0
    assert kept[0].endswith(TRUNCATION_MARK)
    assert estimate_tokens(kept[0]) <= 30


def test_empty_input_stays_empty():
    assert fit_lines_budget([], 100) == ([], 0)


# ── token 估算：中文比英文费 ──────────────────────────────────────────────


def test_cjk_text_costs_more_tokens_than_the_same_length_of_latin():
    """「同样多的字符，中文的 token 数是英文的三倍」—— 这就是字符预算错的地方。"""
    zh = "连接被拒绝" * 10   # 50 个汉字
    en = "x" * 50             # 50 个拉丁字符
    assert estimate_tokens(zh) == 50
    assert estimate_tokens(en) == 17
    assert estimate_tokens(zh) > estimate_tokens(en)


def test_token_estimation_is_conservative_for_both_scripts():
    """宁可高估 token 数（少发一点），不要低估（撑爆上下文）。"""
    # CJK：1 token / 字，比真实（约 1–1.5 字/token）更费。
    assert estimate_tokens("汉" * 100) == 100
    # 拉丁：3 字符 / token，比真实（约 4 字符/token）更费。
    assert estimate_tokens("a" * 100) == 34


def test_mixed_script_is_counted_by_the_character_not_the_line():
    """一行里中英混排 —— 逐字符判定，不算整行的平均。"""
    assert estimate_tokens("abc中文") == 1 + 2  # 3 拉丁 → 1 token，2 汉字 → 2
    assert estimate_tokens("") == 0


def test_full_width_punctuation_counts_as_cjk():
    """中文日志里的全角标点（，。：）同样是费 token 的字符。"""
    assert estimate_tokens("，。：") == 3


def test_an_ascii_line_costs_a_third_of_its_length():
    assert estimate_tokens("ERROR boom") == 4  # 10 字符 → 4 token


def test_truncation_respects_the_token_budget_not_the_character_count():
    line = "x" * 400
    cut = truncate_to_tokens(line, 30)
    assert cut.endswith(TRUNCATION_MARK)
    assert estimate_tokens(cut) <= 30


# ── 选中模式：保**头部** ────────────────────────────────────────────────
#
# 默认方向是保尾（「看刚发生的事」）。而读者**逐行选中**的行根因在**前面**：
# 框选 800 行是为了让模型看从首次报错开始的那一段 —— 保尾会把它丢掉、只留一串
# 连锁症状的尾巴。行数闸（`_bounded`）已经不裁选中行，但预算这道闸仍是保尾
# 的，于是 800 行里前 73 行照样被悄悄丢掉。


def test_keep_head_keeps_the_first_lines():
    lines = ["x" * 10 for _ in range(10)]
    kept, dropped = fit_lines_budget(lines, 25, keep_head=True)
    assert dropped > 0
    assert kept == lines[:5], "选中模式必须保头部 —— 根因在前面"


def test_keep_head_keeps_the_root_cause_line():
    lines = ["ROOT CAUSE first error"] + ["symptom " * 8 for _ in range(50)]
    kept, _ = fit_lines_budget(lines, 100, keep_head=True)
    assert kept[0] == "ROOT CAUSE first error"


def test_keep_head_still_reports_the_dropped_count():
    lines = ["x" * 10 for _ in range(10)]
    kept, dropped = fit_lines_budget(lines, 25, keep_head=True)
    assert dropped == len(lines) - len(kept)


def test_default_direction_is_unchanged():
    """不传 `keep_head` 时行为逐字不变（保尾）。"""
    lines = ["x" * 10 for _ in range(10)]
    assert fit_lines_budget(lines, 25) == fit_lines_budget(lines, 25, keep_head=False)
    kept, _ = fit_lines_budget(lines, 25)
    assert kept == lines[-5:]


def test_keep_head_truncates_a_single_over_budget_first_line():
    """第一行自己就超预算：截断它，而不是返回空列表。"""
    kept, dropped = fit_lines_budget(["y" * 100, "z"], 30, keep_head=True)
    assert len(kept) == 1
    assert dropped == 1
    assert kept[0].endswith(TRUNCATION_MARK)
    assert estimate_tokens(kept[0]) <= 30
