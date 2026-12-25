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
