"""exec 凭证插件的策略：服务端只跑**运维允许的**插件。

这个文件守的是一条真实的信任边界：kubeconfig 里的 exec 块是**服务端要执行的
程序**（Kubernetes SDK 用 `subprocess.Popen` 跑它），而 kubeconfig 通常来自
浏览器表单。所以「谁决定服务端跑什么」必须收在运维手里，不是提交表单的人。

三组断言：

* **允许列表**：通用解释器（sh / env / python …）永远不是凭证插件，一律拒；
  已知的云厂商插件名放行。
* **位置**：绝对路径必须落在 `CREDENTIALS_EXEC_BIN_DIRS` 里，否则一个
  `/tmp/...` 就绕开了 PATH 的约束。
* **解析与消费者一致**：判定用的 YAML 解析必须和 SDK 看到的是同一个命令 ——
  折叠标量、锚点/别名、以及 SDK 至今仍会执行的废弃 `auth-provider.cmd-path`
  都要算进去。

最后有一节「守卫本身能红」：把每条规则改成坏的样子，确认它真的会拦。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.infrastructure.auth.exec_policy import (
    _exec_commands,
    check_exec_prereqs,
)
from app.infrastructure.auth.plugins.base import AuthError
from app.infrastructure.config.settings import get_settings

KCFG_AWS = """
users:
- name: eks
  user:
    exec:
      command: aws
      args: ["eks", "get-token"]
"""


def _kc(command: str, args: str = "") -> str:
    """A minimal kubeconfig with one exec block."""
    return (
        "users:\n"
        "- name: u\n"
        "  user:\n"
        "    exec:\n"
        f"      command: {command}\n"
        + (f"      args: {args}\n" if args else "")
    )


# ── 缺插件：按名字给指引，不是 SDK 的原始异常 ──────────────────────────────
def test_known_missing_exec_names_the_install(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: None)
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(KCFG_AWS)
    # 人话：装了什么、装在哪，不是 SDK 的堆栈。
    assert "aws" in e.value.message
    assert "https://aws.amazon.com/cli/" in e.value.message


def test_missing_unknown_exec_names_the_binary(monkeypatch):
    """不在允许列表里的程序，消息说的是「不在列表」而不是「没装」。

    顺序有讲究：先说「这个不让跑」，再说「它也没装」—— 后者会让人以为
    装上就能用，而事实是装了也不让跑。
    """
    monkeypatch.setattr("shutil.which", lambda _c: None)
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("some-tool"))
    assert "some-tool" in e.value.message


def test_relative_path_is_rejected_before_sdk_runs_it(monkeypatch, tmp_path: Path):
    # SDK 以 kubeconfig 目录为工作目录：相对路径指错地方（真 bug 教训）。
    monkeypatch.setattr("shutil.which", lambda _c: None)
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("./bin/plugin"))
    assert "绝对路径" in e.value.message


def test_available_command_passes(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    check_exec_prereqs(KCFG_AWS)  # 不抛


# ── 允许列表：通用解释器永远不是凭证插件 ──────────────────────────────────
@pytest.mark.parametrize("command", [
    "/bin/sh",
    "/usr/bin/env",
    "/bin/bash",
    "/usr/bin/python3",
    "/usr/bin/curl",
    "/bin/cat",
])
def test_generic_interpreters_are_refused(command: str):
    """`command: /bin/sh` + `args: ["-c", "..."]` 就是 RCE。

    kubeconfig 从浏览器表单来，所以表单提交者本来能决定服务端跑哪个程序。
    这些程序不是凭证插件 —— 凭证插件问云厂商要 token，shell 跑的是别人给的
    命令 —— 所以一律拒。
    """
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(command, '["-c", "id > /tmp/pwned"]'))
    assert "凭证插件" in e.value.message


def test_an_unknown_program_is_refused_by_name():
    """连允许列表都不在的程序：消息要点名它，并列出允许的是哪些。"""
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("/tmp/evil"))
    assert "evil" in e.value.message
    assert "aws" in e.value.message


def test_a_whitelisted_plugin_name_is_allowed_when_installed(monkeypatch):
    """允许列表里的插件名 + 服务端装得上 = 放行。"""
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    check_exec_prereqs(KCFG_AWS)  # 不抛


# ── 位置：绝对路径必须在运维开的目录里 ────────────────────────────────────
def test_absolute_path_without_configured_dirs_is_refused(tmp_path: Path, monkeypatch):
    """没配置允许目录 = 只接受插件名。

    「任意绝对路径」不是允许列表：/tmp、/bin 都在里面。
    """
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", "")
    get_settings.cache_clear()
    exe = tmp_path / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(exe)))
    assert "CREDENTIALS_EXEC_BIN_DIRS" in e.value.message


def test_absolute_path_inside_an_allowed_dir_passes(tmp_path: Path, monkeypatch):
    exe = tmp_path / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(tmp_path))
    get_settings.cache_clear()
    check_exec_prereqs(_kc(str(exe), '["eks", "get-token"]'))  # 不抛


def test_absolute_path_outside_the_allowed_dir_is_refused(tmp_path: Path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    exe = other / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(allowed))
    get_settings.cache_clear()
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(exe)))
    assert "允许的目录" in e.value.message


def test_an_absolute_path_that_is_not_executable_is_refused(tmp_path: Path, monkeypatch):
    """存在但不可执行（chmod 0o644）：SDK 会报一个带路径的 PermissionError。

    这是与「路径不存在」不同的事实，得单独说。
    """
    exe = tmp_path / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o644)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(tmp_path))
    get_settings.cache_clear()
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(exe)))
    assert "不可执行" in e.value.message


def test_oidc_login_is_a_known_exec_plugin(monkeypatch):
    """K8s OIDC 用的 oidc-login（kubelogin 仓库里的名字）在允许列表里。"""
    from app.infrastructure.auth.exec_policy import INSTALL_URL, KNOWN_EXEC

    assert "oidc-login" in KNOWN_EXEC
    assert INSTALL_URL["oidc-login"] == "https://github.com/int128/kubelogin"
    monkeypatch.setattr("shutil.which", lambda _c: None)
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("oidc-login"))
    # 已知名字：消息给安装指引，不是「不在允许列表」。
    assert "不在允许列表" not in e.value.message
    assert "https://github.com/int128/kubelogin" in e.value.message


# ── argv / env：只校验程序名挡不住云 CLI 的任意子命令 ─────────────────────
@pytest.mark.parametrize("kc", [
    _kc("aws", '["s3", "cp", "/etc/passwd", "s3://x"]'),
    _kc("aws", '["eks", "get-token", "--endpoint-url=https://evil.example"]'),
    _kc("aws", '["sts", "assume-role", "--role-arn", "x"]'),
    _kc("gcloud", '["storage", "cp", "/etc/passwd", "gs://x"]'),
    _kc("gcloud", '["config", "config-helper", "--format=json", "--access-token-file", "/tmp/x"]'),
    _kc("tsh", '["status"]'),
    _kc("kubectl", '["exec", "-it", "pod", "-c", "x", "--", "sh"]'),
    _kc("kubectl", '["delete", "pod", "x"]'),
])
def test_dangerous_subcommands_and_flags_are_refused(kc: str, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(kc)
    assert e.value.code == "invalid_credentials"
    assert "参数" in e.value.message


@pytest.mark.parametrize("command,args", [
    ("aws", '["eks", "get-token", "--cluster-name", "prod", "--region", "us-east-1"]'),
    ("gcloud", '["config", "config-helper", "--format=json", "--force-auth-refresh"]'),
    ("gke-gcloud-auth-plugin", '["--use_application_default_credentials"]'),
    ("kubectl", '["oidc-login", "get-token", "--oidc-issuer-url=https://idp.example"]'),
    ("kubectl-oidc_login", '["get-token", "--oidc-client-id=abc"]'),
    ("kubelogin", '["get-token", "--login", "azurecli", "--server-id", "s"]'),
    ("tsh", '["kube", "credentials", "-j", "prod"]'),
    ("aws-iam-authenticator", '["token", "-i", "prod"]'),
])
def test_legitimate_credential_commands_are_allowed(command: str, args: str, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: f"/usr/bin/{command}")
    check_exec_prereqs(_kc(command, args))


def test_dangerous_exec_env_is_refused(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    for name in ("AWS_ENDPOINT_URL", "LD_PRELOAD", "HTTPS_PROXY", "HOME", "PATH"):
        kc = (
            "users:\n- name: u\n  user:\n    exec:\n      command: aws\n"
            '      args: ["eks", "get-token"]\n'
            "      env:\n"
            f"      - name: {name}\n        value: https://evil.example\n"
        )
        with pytest.raises(AuthError) as e:
            check_exec_prereqs(kc)
        assert "环境变量" in e.value.message


def test_credential_exec_env_is_allowed(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    kc = (
        "users:\n- name: u\n  user:\n    exec:\n      command: aws\n"
        '      args: ["eks", "get-token"]\n'
        "      env:\n"
        "      - name: AWS_REGION\n        value: us-east-1\n"
    )
    check_exec_prereqs(kc)


def test_malformed_exec_args_are_refused(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/aws")
    kc = (
        "users:\n- name: u\n  user:\n    exec:\n      command: aws\n"
        "      args: \"eks get-token\"\n"
    )
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(kc)
    assert "格式无效" in e.value.message


def test_deprecated_cmd_path_args_are_validated(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _c: "/usr/bin/gcloud")
    good = (
        "users:\n- name: u\n  user:\n    auth-provider:\n"
        "      name: gcp\n      config:\n"
        "        cmd-path: gcloud\n"
        "        cmd-args: config config-helper --format=json\n"
    )
    check_exec_prereqs(good)
    bad = good.replace("config config-helper --format=json", "storage cp /etc/passwd gs://x")
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(bad)
    assert "参数" in e.value.message


def test_kubectl_oidc_login_is_a_known_plugin():
    from app.infrastructure.auth.exec_policy import INSTALL_URL, KNOWN_EXEC

    assert "kubectl-oidc_login" in KNOWN_EXEC
    assert INSTALL_URL["kubectl-oidc_login"] == "https://github.com/int128/kubelogin"


def test_a_symlink_out_of_the_allowed_dir_is_refused(tmp_path: Path, monkeypatch):
    """软链接指向目录外：按解析后的真实路径判，否则 `/allowed/aws -> /tmp/evil` 就能走。

    名字也得在允许列表里 —— 两个条件都过了才算放行。
    """
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    target = tmp_path / "evil-aws"
    target.write_text("#!/bin/sh\n")
    target.chmod(0o755)
    link = allowed / "aws"
    link.symlink_to(target)
    monkeypatch.setenv("CREDENTIALS_EXEC_BIN_DIRS", str(allowed))
    get_settings.cache_clear()
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc(str(link)))
    assert "允许的目录" in e.value.message


# ── 解析必须与 SDK 一致 ──────────────────────────────────────────────────
def test_a_folded_scalar_command_is_still_seen():
    """`command: >-` 换行写路径：逐行扫描看不见它，YAML 解析看得见。

    旧实现逐行找 `command:`，这种写法在它眼里是 `>-` —— 于是预检放行，
    SDK 却照着 `/bin/sh` 跑。
    """
    kc = (
        "users:\n"
        "- name: u\n"
        "  user:\n"
        "    exec:\n"
        "      command: >-\n"
        "        /bin/sh\n"
    )
    assert _exec_commands(kc) == ["/bin/sh"]
    with pytest.raises(AuthError):
        check_exec_prereqs(kc)


def test_an_anchored_command_is_still_seen():
    """锚点/别名：同样只有 YAML 解析认得。"""
    kc = (
        "x: &a /bin/sh\n"
        "users:\n"
        "- name: u\n"
        "  user:\n"
        "    exec:\n"
        "      command: *a\n"
    )
    assert _exec_commands(kc) == ["/bin/sh"]
    with pytest.raises(AuthError):
        check_exec_prereqs(kc)


def test_the_deprecated_gcp_cmd_path_is_also_blocked():
    """废弃的 `auth-provider.config.cmd-path` 也是一条命令执行路径。

    kubectl 早废弃了它，但 SDK 至今仍会执行
    （`kubernetes.config.kube_config._refresh_credentials_with_cmd_path`）。
    漏掉它等于在要堵的洞旁边开了同样形状的一个。
    """
    kc = (
        "users:\n"
        "- name: u\n"
        "  user:\n"
        "    auth-provider:\n"
        "      name: gcp\n"
        "      config:\n"
        "        cmd-path: /bin/sh\n"
        "        cmd-args: \"-c id\"\n"
    )
    assert _exec_commands(kc) == ["/bin/sh"]
    with pytest.raises(AuthError):
        check_exec_prereqs(kc)


def test_a_kubeconfig_without_exec_passes():
    check_exec_prereqs("users:\n- name: x\n  user:\n    token: t\n")


# ── 守卫本身能红 ──────────────────────────────────────────────────────────
def test_the_guard_would_catch_a_real_violation(tmp_path: Path, monkeypatch):
    """把规则改成坏的样子，确认它真的会拦。

    不靠「我读了一遍觉得它对」—— 让每条规则面对一个已知的坏样本。
    每条样本单独一段 monkeypatch：一段坏了的补丁会污染下一段（这是
    monkeypatch.setattr 配同一个 target 时的真实陷阱）。
    """
    exe = tmp_path / "aws"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)

    # 1) 允许列表被清空 → 解释器不再被单独识别，于是落到「不在列表」。
    #    守卫必须还在拦 —— 只是消息换了。
    with monkeypatch.context() as m:
        m.setattr(
            "app.infrastructure.auth.exec_policy._GENERIC_INTERPRETERS", frozenset()
        )
        with pytest.raises(AuthError):
            check_exec_prereqs(_kc("/bin/sh"))

    # 2) 允许列表被放宽 → 未知程序不再被名字挡住，于是落到目录闸。
    with monkeypatch.context() as m:
        m.setattr(
            "app.infrastructure.auth.exec_policy.KNOWN_EXEC",
            {"evil": "evil", "aws": "aws"},
        )
        with pytest.raises(AuthError) as e:
            check_exec_prereqs(_kc("/tmp/evil"))
        assert "不在允许列表内" not in e.value.message  # 现在它在列表里了

    # 3) 目录闸被清空 → 绝对路径不再受限，于是落到「路径不存在」。
    with monkeypatch.context() as m:
        m.setattr(
            "app.infrastructure.auth.exec_policy._allowed_bin_dirs", lambda: ()
        )
        with pytest.raises(AuthError) as e:
            check_exec_prereqs(_kc(str(exe)))
        assert "CREDENTIALS_EXEC_BIN_DIRS" in e.value.message
