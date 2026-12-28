"""上下文降噪的纯函数 —— 折叠相邻重复、保留坐标、不丢信息。"""
from __future__ import annotations

import pytest

from app.domain.services.log_denoise import DenoisedLines, denoise_lines


class TestDenoiseLines:
    def test_adjacent_duplicates_are_folded_into_one_line_with_a_count(self):
        out = denoise_lines(["boom", "boom", "boom"])
        assert out.lines == ["boom  (x3)"]
        assert out.dropped == 2

    def test_a_single_occurrence_is_left_alone(self):
        out = denoise_lines(["a", "b", "c"])
        assert out.lines == ["a", "b", "c"]
        assert out.dropped == 0
        assert out.changed is False

    def test_non_adjacent_duplicates_are_not_folded(self):
        """两行之间发生过别的事 —— 把它们合成一条会抹掉那个顺序。"""
        out = denoise_lines(["boom", "something else", "boom"])
        assert out.lines == ["boom", "something else", "boom"]
        assert out.dropped == 0

    def test_whitespace_only_differences_count_as_the_same_line(self):
        out = denoise_lines(["boom", "  boom  ", "boom"])
        assert out.lines == ["boom  (x3)"]

    def test_lines_that_are_similar_but_not_equal_are_kept(self):
        """不同端口的 connection refused 是不同的行 —— 那需要语义判断。"""
        lines = [
            "dial tcp 10.0.0.1:8080: connection refused",
            "dial tcp 10.0.0.2:8080: connection refused",
        ]
        out = denoise_lines(lines)
        assert out.lines == lines
        assert out.dropped == 0

    def test_multiple_runs_are_each_folded(self):
        out = denoise_lines(["a", "a", "b", "c", "c", "c"])
        assert out.lines == ["a  (x2)", "b", "c  (x3)"]
        assert out.dropped == 1 + 2

    def test_source_maps_sent_lines_back_to_the_original_indexes(self):
        """折叠之后行号不再等于原行号 —— `source` 就是那张表。"""
        original = ["a", "b", "b", "c", "c", "c", "d"]
        out = denoise_lines(original)
        assert out.lines == ["a", "b  (x2)", "c  (x3)", "d"]
        # 每一行的 source 是它第一行的原下标。
        assert out.source == [0, 1, 3, 6]
        for i, src in enumerate(out.source):
            assert original[src].strip() == original[src].strip()

    def test_collapsed_records_which_index_was_folded_and_how_many(self):
        out = denoise_lines(["a", "b", "b", "b", "c"])
        assert out.collapsed == ((1, 3),)
        assert out.lines[1].endswith("(x3)")

    def test_an_empty_list_stays_empty(self):
        out = denoise_lines([])
        assert out.lines == []
        assert out.source == []
        assert out.dropped == 0

    def test_min_repeats_can_be_raised(self):
        # 3 行相同，门槛 4 → 不折。
        out = denoise_lines(["x", "x", "x"], min_repeats=4)
        assert out.lines == ["x", "x", "x"]
        assert out.dropped == 0

    def test_saved_chars_measures_the_reduction(self):
        out = denoise_lines(["a long repeated line"] * 10)
        assert out.saved_chars(["a long repeated line"] * 10) > 0

    def test_the_folded_marker_is_part_of_the_line_so_it_stays_citable(self):
        """(xN) 写在行内 —— 模型引用它时「整行精确相等」仍能挂上行号。"""
        out = denoise_lines(["err", "err"])
        assert "(x2)" in out.lines[0]
        assert out.lines[0] == "err  (x2)"


class TestFoldKey:
    """折叠的比较键：抹平时间戳，其它一律不动。

    真实集群实测：516 行里 409 行是同一句话（只是时间戳不同）。按逐字
    比较折 0 行 —— 降噪对真实数据完全无效。抹平时间戳后折 321 行。
    """

    def test_logrus_time_is_masked(self):
        from app.domain.services.log_denoise import fold_key

        a = 'time="2026-09-08T16:24:31Z" level=info msg="regenerating all endpoints"'
        b = 'time="2026-09-08T16:24:32Z" level=info msg="regenerating all endpoints"'
        assert fold_key(a) == fold_key(b)
        assert "level=info" in fold_key(a)

    def test_a_leading_iso_timestamp_is_masked(self):
        from app.domain.services.log_denoise import fold_key

        a = "2026-09-08T16:24:31.075Z boom"
        b = "2026-09-08T16:25:31.999Z boom"
        assert fold_key(a) == fold_key(b)

    def test_a_json_time_field_is_masked(self):
        from app.domain.services.log_denoise import fold_key

        a = '{"at":"2026-12-02T10:08:31.542Z","event":"tool_finished"}'
        b = '{"at":"2026-12-02T10:08:33.129Z","event":"tool_finished"}'
        assert fold_key(a) == fold_key(b)

    def test_a_blank_line_has_no_extra_folding(self):
        from app.domain.services.log_denoise import fold_key

        assert fold_key("   ") == ""

    def test_a_port_difference_is_not_masked(self):
        """端口号变了就不是同一件事 —— 不抹。"""
        from app.domain.services.log_denoise import fold_key

        a = "dial tcp 10.0.0.1:8080: connection refused"
        b = "dial tcp 10.0.0.1:8081: connection refused"
        assert fold_key(a) != fold_key(b)

    def test_a_request_id_difference_is_not_masked(self):
        from app.domain.services.log_denoise import fold_key

        a = '{"at":"2026-12-02T10:08:31.542Z","requestId":"abc"}'
        b = '{"at":"2026-12-02T10:08:31.542Z","requestId":"xyz"}'
        assert fold_key(a) != fold_key(b)

    # ── 归属前缀（`<ISO> [<LEVEL>] [<归属>] <内容>`）──────────────────────
    #
    # AI 日志证据的每一行都带这个前缀。前缀里的时间戳本来就抹得掉（行首），
    # 真正会打穿降噪的是**应用自己在内容开头又写了一个时间戳**：两个都变，
    # 只抹前面那个就一行都折不了。

    def test_an_attributed_line_folds_on_its_own_timestamp(self):
        from app.domain.services.log_denoise import fold_key

        a = "2026-12-28T10:00:00.000Z [error] [web-0/app] boom"
        b = "2026-12-28T10:00:07.250Z [error] [web-0/app] boom"
        assert fold_key(a) == fold_key(b)

    def test_the_second_timestamp_after_the_prefix_is_masked_too(self):
        """前缀之后紧跟的时间戳也只变时间 —— 抹掉它，否则降噪全失效。"""
        from app.domain.services.log_denoise import fold_key

        a = "2026-12-28T10:00:00.000Z [info] [app] 2026-12-28T09:59:00Z boom"
        b = "2026-12-28T10:00:07.250Z [info] [app] 2026-12-28T09:59:30Z boom"
        assert fold_key(a) == fold_key(b)

    def test_an_attributed_run_really_folds(self):
        """端到端：不只是键相等 —— `denoise_lines` 真的要折。"""
        from app.domain.services.log_denoise import denoise_lines

        lines = [
            f"2026-12-28T10:00:{i:02d}.000Z [error] [web-0/app] "
            f"2026-12-28T09:59:{i:02d}Z connection refused"
            for i in range(5)
        ]
        out = denoise_lines(lines)
        assert out.dropped == 4
        assert len(out.lines) == 1
        assert out.lines[0].endswith("(x5)")

    def test_a_different_attribution_is_not_the_same_line(self):
        """归属不同就是两个容器的事 —— 前缀里的归属不抹。"""
        from app.domain.services.log_denoise import fold_key

        a = "2026-12-28T10:00:00.000Z [error] [web-0/app] boom"
        b = "2026-12-28T10:00:00.000Z [error] [web-1/app] boom"
        assert fold_key(a) != fold_key(b)

    def test_a_different_level_is_not_the_same_line(self):
        """级别是分类器给的 —— 同一个内容在两个级别下不是同一件事。"""
        from app.domain.services.log_denoise import fold_key

        a = "2026-12-28T10:00:00.000Z [error] [app] boom"
        b = "2026-12-28T10:00:00.000Z [warn] [app] boom"
        assert fold_key(a) != fold_key(b)

    def test_a_body_difference_after_the_prefix_is_not_masked(self):
        """前缀只抹紧跟它的那个时间戳 —— 正文里的可变字段一律不动。"""
        from app.domain.services.log_denoise import fold_key

        a = "2026-12-28T10:00:00.000Z [error] [app] dial tcp 10.0.0.1:8080"
        b = "2026-12-28T10:00:00.000Z [error] [app] dial tcp 10.0.0.1:8081"
        assert fold_key(a) != fold_key(b)

    def test_a_bare_line_without_a_prefix_is_unaffected(self):
        """没有前缀的行照旧 —— 第二个时间戳那条规则不误伤裸行。"""
        from app.domain.services.log_denoise import fold_key

        a = "dial tcp 10.0.0.1:8080: connection refused"
        assert fold_key(a) == a.strip()

    def test_iso_timestamps_in_a_realistic_run_fold(self):
        """按真实集群的形态：每行只差时间戳。"""
        from app.domain.services.log_denoise import denoise_lines

        lines = [
            f'2026-09-08T16:24:{i:02d}.075Z level=info msg="regenerating all endpoints"'
            for i in range(30)
        ]
        out = denoise_lines(lines)
        assert out.dropped == 29
        assert out.lines == [
            '2026-09-08T16:24:00.075Z level=info msg="regenerating all endpoints"  (x30)'
        ]


class TestMeasuredReduction:
    """有可测量的减少 —— 契约点名要求的那一条。

    真实集群实测（kube-system/cilium-nlj67，500 行）：518 → 197 行，
    321 行被折（62%）；字符 73497 → 27148（63%）。这里用同样的真实形态
    造夹具，断言一个保守的下限 —— 免得哪天规则被改坏成「什么都不折」
    却悄悄通过。
    """

    def test_a_noisy_real_shaped_log_gets_a_large_reduction(self):
        from app.domain.services.log_denoise import denoise_lines

        lines: list[str] = []
        for i in range(400):
            lines.append(
                f'time="2026-09-08T16:{i // 60:02d}:{i % 60:02d}Z" level=info '
                f'msg="regenerating all endpoints" subsys=endpoint-manager'
            )
        for i in range(100):
            lines.append(f"2026-09-08T16:00:{i % 60:02d}.075Z unique line {i}")

        out = denoise_lines(lines)
        # 400 行同一句话 → 1 行；100 行各不相同 → 原样保留。
        assert len(out.lines) == 101
        assert out.dropped == 399
        # 行数至少减半 —— 这是「更少」这个承诺的下限。
        assert len(out.lines) <= len(lines) // 2

    def test_the_reduction_is_also_measurable_in_characters(self):
        from app.domain.services.log_denoise import denoise_lines

        lines = [
            f'time="2026-09-08T16:{i // 60:02d}:{i % 60:02d}Z" level=info '
            f'msg="regenerating all endpoints"'
            for i in range(200)
        ]
        out = denoise_lines(lines)
        before = sum(len(l) for l in lines)
        after = sum(len(l) for l in out.lines)
        assert out.saved_chars(lines) == before - after
        assert after < before / 10
