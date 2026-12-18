"""证据包渲染的领域测试。"""
from __future__ import annotations

from app.domain.services.evidence_pack import (
    DataFlow,
    EvidencePack,
    EvidenceSection,
    inline_data_uri,
    render_html,
)


def _pack(**kw) -> EvidencePack:
    base = dict(
        exported_at="2026-01-01T00:00:00Z",
        cluster="c1",
        namespace="default",
        target="web-1",
        target_kind="Pod",
        verdict="该 Pod 判定正常",
        verdict_tone="ok",
        sections=(EvidenceSection("事件", "<p>no events</p>"),),
    )
    base.update(kw)
    return EvidencePack(**base)


def test_a_report_is_a_complete_offline_html_document():
    out = render_html(_pack())
    assert out.startswith("<!DOCTYPE html>")
    assert out.rstrip().endswith("</html>")
    assert '<meta charset="utf-8">' in out


def test_there_is_no_external_resource_reference():
    """零外链 —— 断网也要能打开。"""
    out = render_html(_pack())
    for marker in ("http://", "https://", "<link", "@import", "<script"):
        assert marker not in out, marker


def test_the_export_time_is_on_the_page():
    out = render_html(_pack(exported_at="2026-12-18T11:00:00Z"))
    assert "2026-12-18T11:00:00Z" in out


def test_the_scope_is_on_the_page():
    out = render_html(_pack(namespace="prod", target="api-7"))
    assert "prod" in out
    assert "api-7" in out


def test_the_data_flow_is_disclosed():
    out = render_html(_pack(flow=DataFlow(
        cluster_reads=("Pod default/web-1",), redacted_count=3)))
    assert "数据流向" in out
    assert "3 处疑似凭据" in out
    assert "未使用" in out


def test_ai_usage_is_disclosed_with_model_and_endpoint():
    out = render_html(_pack(flow=DataFlow(
        ai_used=True, ai_model="gpt-x", ai_endpoint="https://api.example")))
    assert "gpt-x" in out
    assert "api.example" in out


def test_text_is_html_escaped():
    """报告里的一切文本都不可信 —— 日志行可以是任何东西。"""
    out = render_html(_pack(
        verdict='<img src=x onerror="alert(1)">',
        sections=(EvidenceSection("日志", "<pre>&lt;script&gt;</pre>"),),
    ))
    assert "<img" not in out
    assert "&lt;img" in out


def test_a_missing_section_says_missing_not_empty():
    out = render_html(_pack(sections=(
        EvidenceSection("事件", missing="没有读权限或 apiserver 失败"),)))
    assert "未包含" in out
    assert "没有读权限或 apiserver 失败" in out


def test_a_missing_section_does_not_render_its_body():
    out = render_html(_pack(sections=(
        EvidenceSection("事件", "<p>should not appear</p>", missing="x"),)))
    assert "should not appear" not in out


def test_the_verdict_tone_drives_a_css_class():
    assert "tone-error" in render_html(_pack(verdict_tone="error"))
    assert "tone-ok" in render_html(_pack(verdict_tone="ok"))


def test_style_is_inline_so_the_file_stands_alone():
    out = render_html(_pack())
    assert "<style>" in out
    assert "system-ui" in out or "-apple-system" in out


def test_an_empty_verdict_says_so_rather_than_nothing():
    out = render_html(_pack(verdict=""))
    assert "没有判定可给" in out


def test_inline_data_uri_is_a_data_url_not_a_link():
    uri = inline_data_uri(b"\x89PNG")
    assert uri.startswith("data:image/png;base64,")
    assert "http" not in uri
