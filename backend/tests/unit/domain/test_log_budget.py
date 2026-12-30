"""证据字符预算：裁掉前面、保留最近，且不制造空证据。"""
from app.domain.services.log_budget import TRUNCATION_MARK, fit_lines_budget


def test_under_budget_is_untouched():
    lines = ["a", "b", "c"]
    kept, dropped = fit_lines_budget(lines, 100)
    assert kept == lines
    assert dropped == 0


def test_over_budget_keeps_the_tail_and_reports_dropped():
    lines = ["x" * 10 for _ in range(10)]
    kept, dropped = fit_lines_budget(lines, 25)
    assert dropped > 0
    assert len(kept) == 2
    assert kept == lines[-2:]


def test_a_single_line_over_budget_is_truncated_not_dropped():
    """最后一行自己就超预算：截断它，而不是返回空列表。"""
    kept, dropped = fit_lines_budget(["y" * 100], 30)
    assert len(kept) == 1
    assert dropped == 0
    assert kept[0].endswith(TRUNCATION_MARK)
    assert len(kept[0]) <= 30


def test_empty_input_stays_empty():
    assert fit_lines_budget([], 100) == ([], 0)


# ── 选中模式：保**头部** ────────────────────────────────────────────────
#
# 默认方向是保尾（「看刚发生的事」）。而读者**逐行选中**的行根因在**前面**：
# 框选 800 行是为了让模型看从首次报错开始的那一段 —— 保尾会把它丢掉、只留一串
# 连锁症状的尾巴。行数闸（`_bounded`）已经不裁选中行，但字符预算这道闸仍是保尾
# 的，于是 800 行里前 73 行照样被悄悄丢掉。


def test_keep_head_keeps_the_first_lines():
    lines = ["x" * 10 for _ in range(10)]
    kept, dropped = fit_lines_budget(lines, 25, keep_head=True)
    assert dropped > 0
    assert kept == lines[:2], "选中模式必须保头部 —— 根因在前面"


def test_keep_head_keeps_the_root_cause_line():
    lines = ["ROOT CAUSE first error"] + ["symptom " * 8 for _ in range(50)]
    kept, _ = fit_lines_budget(lines, 200, keep_head=True)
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
    assert kept == lines[-2:]


def test_keep_head_truncates_a_single_over_budget_first_line():
    """第一行自己就超预算：截断它，而不是返回空列表。"""
    kept, dropped = fit_lines_budget(["y" * 100, "z"], 30, keep_head=True)
    assert len(kept) == 1
    assert dropped == 1
    assert kept[0].endswith(TRUNCATION_MARK)
    assert len(kept[0]) <= 30
