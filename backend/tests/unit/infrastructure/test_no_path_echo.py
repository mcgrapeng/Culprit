"""未认证的响应里不能有服务端的绝对路径。

**这个文件守的洞。** 登录前的接口（`/auth/preflight*`、`/auth/login`、
`/auth/status`）是**未认证**的，而它们过去会把这几样东西回显给调用方：

- 运维配置的 exec 允许目录清单（`CREDENTIALS_EXEC_BIN_DIRS`）
- 运维配置的 `TSH_BINARY`（常是一条绝对路径）
- 提交者给的命令路径（`command:` 那一段）

前两样是服务端配置，第三样是调用方自己给的（回显它是把别人的输入当成了
系统消息）。三者都在告诉一个未认证的人：服务端把东西装在哪儿。

**判据是形状，不是文案。** 「不回显」这条规则写成「消息里不许出现 `/`」会
误伤合法文案（「请改用绝对路径」里的斜杠是中文语境下的正常用词），所以这里
断言的是**具体的几条服务端路径不在响应里**，而不是「响应里没有斜杠」。
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.exec_policy import check_exec_prereqs, exec_prereq_checks
from app.infrastructure.auth.plugins.base import AuthError
from app.infrastructure.config.settings import get_settings


@pytest.fixture(autouse=True)
def _every_plugin_is_installed(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda c: f"/usr/bin/{c}")


def _kc(command: str, args: str = "") -> str:
    return (
        "users:\n- name: u\n  user:\n    exec:\n"
        f"      command: {command}\n" + (f"      args: {args}\n" if args else "")
    )


def test_the_allowed_dir_list_is_not_echoed(tmp_path, monkeypatch):
    """运维的允许目录清单是服务端配置，不该出现在未认证的错误消息里。"""
    allowed = tmp_path / "operator-secrets"
    allowed.mkdir()
    other = tmp_path / "elsewhere"
    other.mkdir()
    exe = other / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(allowed))
    get_settings.cache_clear()

    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(exe)))
    assert str(allowed) not in e.value.message
    assert "operator-secrets" not in e.value.message


def test_the_submitted_command_path_is_not_echoed(tmp_path, monkeypatch):
    """提交者给的路径也不回显 —— 把别人的输入当成系统消息没有意义。"""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    exe = tmp_path / "elsewhere" / "aws"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(allowed))
    get_settings.cache_clear()

    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(exe)))
    assert str(exe) not in e.value.message
    # 插件名仍然要说 —— 读者要知道是哪一种方式出的问题。
    assert "aws" in e.value.message


def test_a_relative_command_path_is_not_echoed(monkeypatch):
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("./bin/aws"))
    assert "./bin/aws" not in e.value.message


def test_the_preflight_fix_does_not_name_the_directory(tmp_path, monkeypatch):
    """前置检查面板的 `fix` 也回到未认证的调用方。"""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    exe = tmp_path / "operator-bin" / "aws"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(allowed))
    get_settings.cache_clear()

    checks = exec_prereq_checks(_kc(str(exe), '["eks", "get-token"]'))
    failing = [c for c in checks if not c.ok]
    assert failing, "目录不在允许列表里，preflight 应当报一条不通过的检查"
    for c in failing:
        assert "operator-bin" not in (c.detail or "")
        assert "operator-bin" not in (c.fix or "")
        # 修法仍然要说清是哪一项配置 —— 只是不说是哪个目录。
        assert "CREDENTIALS_EXEC_BIN_DIRS" in (c.fix or "")
