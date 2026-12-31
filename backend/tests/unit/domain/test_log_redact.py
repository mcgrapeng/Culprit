"""凭据遮蔽的判据。

规则的窄是**设计的一部分**：假阳性会毁掉分析（整行变 `***`，模型推不出
任何东西）。所以每一条规则都要能说出「为什么这个形状就是凭据，而不是猜
的」，也要有反例钉住「这些不该动」。
"""
from __future__ import annotations

from app.domain.services.log_redact import MASK, redact_lines, redact_text


# ── 该被遮蔽的 ─────────────────────────────────────────────────────────
def test_an_aws_access_key_is_masked():
    r = redact_text("using AKIAIOSFODNN7EXAMPLE to talk to s3")
    assert "AKIA" not in r.text
    assert MASK in r.text
    assert r.count == 1


def test_a_github_token_is_masked():
    r = redact_text("fatal: ghp_16C7e42F292c6912E7710c838347Ae178B4a rejected")
    assert "ghp_" not in r.text
    assert r.count == 1


def test_a_jwt_is_masked():
    jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        ".eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    )
    r = redact_text(f"Authorization failed for {jwt}")
    assert "eyJ" not in r.text
    assert r.count >= 1


def test_a_bearer_token_is_masked_but_the_word_bearer_stays():
    """`Bearer` 这个词是线索：它说明这里原本有个凭据。抹掉它就没信息了。"""
    r = redact_text("401 Unauthorized: Bearer abc123def456 ghp_invalid")
    assert "Bearer" in r.text
    assert "abc123def456" not in r.text


def test_a_password_in_a_url_is_masked_but_the_user_stays():
    """用户名留着 —— 它在排查时有用（「用的是哪个账号」）。"""
    r = redact_text("dial failed: postgres://app_user:hunter2@db.internal:5432/prod")
    assert "hunter2" not in r.text
    assert "app_user" in r.text
    assert "db.internal" in r.text


def test_key_value_pairs_keep_the_key_and_mask_the_value():
    for line in (
        "password=hunter2 connecting",
        'config: {"api_key": "sk-abcdefghijklmnopqrst"}',
        "token: abcdef123456",
        "secret=Sup3rS3cret",
        "pwd=letmein",
    ):
        r = redact_text(line)
        assert r.changed, line
        assert MASK in r.text, line


def test_a_pem_private_key_block_is_masked_line_by_line():
    lines = [
        "INFO loading key",
        "-----BEGIN RSA PRIVATE KEY-----",
        "MIIEowIBAAKCAQEAsomethingbase64",
        "-----END RSA PRIVATE KEY-----",
        "INFO loaded",
    ]
    out, count = redact_lines(lines)
    # 行数不变 —— 行号是引用角标的坐标系。
    assert len(out) == len(lines)
    assert "MIIEowIBAAKCAQEAsomethingbase64" not in "\n".join(out)
    assert out[0] == "INFO loading key"
    assert out[4] == "INFO loaded"
    # 一块私钥是**一处**凭据 —— 与 `redact_text` 的 `_PEM_BLOCK` 同口径。
    # 以前逐行 +1，一块 30 行的私钥被报成「遮蔽了 30 处」。
    assert count == 1


def test_an_orphan_pem_block_counts_once_however_many_lines_it_swallows():
    """只有 BEGIN、没有 END 的私钥块：整片都遮，但只算一处。

    孤儿块一直开到输入末尾 —— 逐行计 1 会把一个被截断的日志尾部报成
    「遮蔽了几百处」。遮蔽本身不能少（正文照样是私钥），计数不能虚高。
    """
    lines = [
        "INFO dump follows",
        "-----BEGIN RSA PRIVATE KEY-----",
        "MIIEowIBAAKCAQEAsomethingbase64",  # gitleaks:allow
        "MIIEowIBAAKCAQEAmoresecretdata",  # gitleaks:allow
        "MIIEowIBAAKCAQEAtrailingchunk",  # gitleaks:allow
    ]
    out, count = redact_lines(lines)
    assert len(out) == len(lines)
    assert out[0] == "INFO dump follows"
    assert all(line == MASK for line in out[1:])
    assert count == 1

    # 幂等：已经是 `***` 的行再遮一遍不产生新计数。
    again, again_count = redact_lines(out)
    assert again == out
    assert again_count == 0


# ── 不该被动的 ─────────────────────────────────────────────────────────
def test_ordinary_log_lines_are_left_alone():
    """假阳性会毁掉分析：整行变 `***`，模型什么都推不出来。"""
    lines = [
        "2026-01-01 00:00:01 INFO starting (pid 1)",
        "2026-01-01 00:00:02 ERROR OOMKilled container web",
        "trace_id=9f2c4b1e8d7a6c5f4e3d2c1b0a998877 span=42",
        "GET /api/v1/pods?namespace=prod 200 12ms",
        "connection refused: 10.0.3.7:5432",
        "level=error msg=\"handler failed\" user=alice",
    ]
    out, count = redact_lines(lines)
    assert count == 0
    assert out == lines


def test_a_uuid_or_hash_is_not_mistaken_for_a_secret():
    lines = [
        "pod uid=3f9a1c7e-2b4d-4e8f-9a1b-2c3d4e5f6a7b",
        "sha256=2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae",
    ]
    out, count = redact_lines(lines)
    assert count == 0
    assert out == lines


def test_a_boolean_or_placeholder_value_is_not_masked():
    lines = [
        "password=true",
        "token=null",
        "secret=none",
        "token=***",
    ]
    out, count = redact_lines(lines)
    assert count == 0, out


def test_the_word_password_alone_is_not_a_secret():
    lines = ["ERROR the password was rejected by the server"]
    out, count = redact_lines(lines)
    assert count == 0
    assert out == lines


# ── 幂等 ───────────────────────────────────────────────────────────────
def test_redacting_twice_does_not_double_count():
    """客户端与服务端各遮蔽一次不能把计数翻倍（界面按这个数说话）。"""
    line = "password=hunter2 token: abcdef123456"
    first = redact_text(line)
    second = redact_text(first.text)
    assert first.count == 2
    assert second.count == 0
    assert second.text == first.text


# ── 行的形状 ───────────────────────────────────────────────────────────
def test_redact_lines_reports_the_count_and_keeps_line_count():
    lines = ["a", "password=hunter2", "b"]
    out, count = redact_lines(lines)
    assert count == 1
    assert len(out) == 3
    assert out[1] != lines[1]


def test_empty_input_is_a_noop():
    assert redact_text("") == (r := redact_text("")) and r.count == 0
    assert redact_lines([]) == ([], 0)


def test_trace_id_uuid_is_not_masked_for_link_tracing():
    """trace_id / traceId 不在凭据键白名单里：UUID 形式的 trace id 保持原样，链路追踪可用。"""
    line = '{"traceId":"11111111-2222-3333-4444-555555555555","httpRequestId":"aaaaaaaa-0000-0000-0000-000000000001","msg":"ok"}'
    out = redact_text(line)
    assert out.count == 0
    assert "11111111-2222-3333-4444-555555555555" in out.text


def test_session_id_is_always_masked_even_when_value_is_uuid():
    """session_id / sessionId 即使值是 UUID 也遮蔽——UUID 形态的会话令牌不能外泄给模型。"""
    out = redact_text('{"sessionId":"11111111-2222-3333-4444-555555555555"}')
    assert out.count == 1
    assert "11111111-2222-3333-4444" not in out.text


def test_context_redaction_covers_pem_oauth_cookie_and_quoted_secrets():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"  # gitleaks:allow
    r = redact_text(pem)
    assert "BEGIN RSA PRIVATE KEY" not in r.text  # gitleaks:allow
    assert "MIIEpAIBAAKCAQEA" not in r.text  # gitleaks:allow
    assert r.count >= 1

    for raw, secret in [
        ("access_token=abcdef123456", "abcdef123456"),  # gitleaks:allow
        ("refreshToken: eyJabc.def.ghi123456789", "eyJabc"),  # gitleaks:allow
        ("Cookie: session=abcdef123456; csrf=987654321", "abcdef123456"),  # gitleaks:allow
        ("password='abc def ghi'", "abc def ghi"),  # gitleaks:allow
        ('{"accessToken":"abcdef123456"}', "abcdef123456"),  # gitleaks:allow
    ]:
        out = redact_text(raw)
        assert out.count == 1, raw
        assert secret not in out.text, raw

    bearer = redact_text("Authorization: Bearer abcdefgh!tail")  # gitleaks:allow
    assert "abcdefgh" not in bearer.text
    assert "tail" not in bearer.text


def test_cookie_header_redaction_is_idempotent():
    first = redact_text("Cookie: session=abcdef123456; csrf=xyz987654")  # gitleaks:allow
    assert first.count == 1
    second = redact_text(first.text)
    assert second.count == 0
    assert second.text == first.text
