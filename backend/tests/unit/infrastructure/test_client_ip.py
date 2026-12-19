"""client_ip 与登录限流器的行为约定。

限流的故障模式是"反代后面所有人共用一个桶"。这里锁住的是速率限制器本身的
语义；客户端 IP 的解析（以及它必须交给 uvicorn、不能再自己解析一遍的原因）
见 test_client_ip_real.py —— 那里跑的是真 uvicorn + 真反代。

限流器数的是**失败**，不是尝试。这一点是这套语义的核心：
一次成功的登录不是猜密码，把它算进预算里，读者正常使用产品就会被自己的
第 10 次登录锁在门外（429），而部署里没有任何东西说明为什么。
"""
from __future__ import annotations

from app.interface.api.v1.routes import auth as auth_route


# ── rate limiter ───────────────────────────────────────────────────────────

def test_rate_limiter_drops_key_once_window_expires(monkeypatch):
    """`_failures` 的 key 必须会消失：否则每个碰过登录接口的 IP 都留一条永久记录。"""
    auth_route._failures.clear()
    monkeypatch.setattr(auth_route, "_RATE_WINDOW", 0.05)
    try:
        for _ in range(auth_route._RATE_MAX):
            assert auth_route._too_many_failures("198.51.100.7") is False
            auth_route._record_failure("198.51.100.7")
        assert "198.51.100.7" in auth_route._failures   # 已限流，记录还在
        assert auth_route._too_many_failures("198.51.100.7") is True

        import time as _t
        _t.sleep(0.08)

        # 窗口过后放行：旧的失败不再算数。
        assert auth_route._too_many_failures("198.51.100.7") is False
        assert "198.51.100.7" not in auth_route._failures  # key 也随之消失
    finally:
        auth_route._failures.clear()


def test_rate_limiter_keys_are_independent_per_ip():
    auth_route._failures.clear()
    try:
        for _ in range(auth_route._RATE_MAX):
            auth_route._record_failure("198.51.100.1")
        # 同源被限流，但换个来源 IP 不受影响——这正是「反代后面所有人共用一个桶」
        # 曾经导致的故障。
        assert auth_route._too_many_failures("198.51.100.1") is True
        assert auth_route._too_many_failures("198.51.100.2") is False
    finally:
        auth_route._failures.clear()


def test_repeated_failures_from_one_client_eventually_get_429():
    """The brute-force property: 10 failures from one client in a window is
    refused. Counted per resolved client IP, which is uvicorn's job."""
    auth_route._failures.clear()
    try:
        for _ in range(_RATE_MAX):
            assert auth_route._too_many_failures("203.0.113.5") is False
            auth_route._record_failure("203.0.113.5")
        # The next attempt is over budget.
        assert auth_route._too_many_failures("203.0.113.5") is True
    finally:
        auth_route._failures.clear()


def test_a_success_clears_the_failures():
    """一次成功登录把之前的失败一笔勾销。

    读者打错几次密码，然后输对了 —— 接下来他不该带着那几次失败继续用。
    """
    auth_route._failures.clear()
    try:
        auth_route._record_failure("198.51.100.9")
        auth_route._record_failure("198.51.100.9")
        assert len(auth_route._failures["198.51.100.9"]) == 2

        auth_route._clear_failures("198.51.100.9")
        assert "198.51.100.9" not in auth_route._failures
        assert auth_route._too_many_failures("198.51.100.9") is False
    finally:
        auth_route._failures.clear()


def test_a_refused_attempt_does_not_extend_the_lockout():
    """被限流之后的那次尝试不再计数 —— 否则越敲越久，读者永远等不到窗口过去。

    窗口是 5 分钟；如果每次被拒都记一笔，读者每敲一次就把自己往后推 5 分钟，
    那就不是限流了，是永封。
    """
    auth_route._failures.clear()
    try:
        for _ in range(_RATE_MAX):
            auth_route._record_failure("203.0.113.7")
        assert auth_route._too_many_failures("203.0.113.7") is True

        before = len(auth_route._failures["203.0.113.7"])
        # The route checks the budget BEFORE the attempt, so a refused attempt
        # never reaches _record_failure. Assert that the check itself does not
        # mutate the count.
        for _ in range(5):
            auth_route._too_many_failures("203.0.113.7")
        assert len(auth_route._failures["203.0.113.7"]) == before
    finally:
        auth_route._failures.clear()


_RATE_MAX = auth_route._RATE_MAX
