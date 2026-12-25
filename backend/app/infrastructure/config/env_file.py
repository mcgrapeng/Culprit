"""把少数登录前置设置落进 `.env`，并让当前进程立刻生效。

登录页的「一键完成前置准备」要补的是**缺的服务端设置**：Teleport 的代理
地址、账号密码认证方式、tsh 路径；集群凭据的内网 / 明文 http 开关、exec
插件目录。它是**补缺**，不是改运维已经配好的值 —— 调用方只在那一项缺失或
不合法时才写（见各插件的 `prepare()`）。

为什么写 `.env` 的同时还要写 `os.environ`：pydantic-settings 的取值优先级
是「进程环境 > .env」。只在 `.env` 里追加一行，正在运行的进程读不到；只改
`os.environ`，重启后又丢了。两处都写，再清掉 `get_settings` 的 lru_cache，
新旧进程看到的是同一个值。

**可写的键是一张白名单**，不是「传什么写什么」：这个入口在登录之前就能调
到，绝不能让它碰到 API_TOKEN / SECRET_KEY 这类凭据。
"""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from app.infrastructure.config.env import resolve_env_file
from app.infrastructure.logging import get_logger

log = get_logger("config.env_file")

#: 登录前置准备可以补写的设置项。新增一项之前先想清楚：登录页（未认证）能
#: 把它改成什么、攻击者拿它做什么。凭据与 listen 地址永远不在此列。
ALLOWED_KEYS: frozenset[str] = frozenset({
    "TELEPORT_PROXY",
    "TELEPORT_AUTH",
    "TSH_BINARY",
    "CREDENTIALS_ALLOW_PRIVATE_NETWORK",
    "CREDENTIALS_ALLOW_HTTP",
    "CREDENTIALS_EXEC_BIN_DIRS",
})


def env_file_path() -> Path:
    """`.env` 的位置：默认 cwd 下的 `.env`，容器里由 `CULPRIT_ENV_FILE` 指到
    可写的数据卷（根文件系统只读时，前置准备写的设置要有地方落）。"""
    return resolve_env_file()


def persist_setting(key: str, value: str) -> None:
    """把一个受控设置写进 `.env`，并让本进程立刻读到新值。"""
    if key not in ALLOWED_KEYS:
        raise ValueError(f"{key} 不在可写入的白名单里")
    value = value.strip()
    if not value:
        raise ValueError("设置值不能为空")
    # 一行、不带引号 / 注释符 / 空白开头：写入的是我们生成的格式，不让调用方
    # 拼出第二条键值或把注释注进去。
    if any(ch in value for ch in '\n\r"\'#') or value[0].isspace():
        raise ValueError("设置值必须是一行且不含引号或 #")

    path = env_file_path()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    out: list[str] = []
    written = False
    for line in lines:
        stripped = line.lstrip()
        name = ""
        if "=" in stripped and not stripped.startswith("#"):
            name = stripped.split("=", 1)[0].strip()
        if name == key:
            # 第一处就地改写，后面重复的同名项丢掉（留下两行只有一行生效，
            # 另一行是误导）。
            if not written:
                out.append(f"{key}={value}")
                written = True
            continue
        out.append(line)
    if not written:
        out.append(f"{key}={value}")

    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(out) + "\n")
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    os.environ[key] = value
    # 迟导入：settings 在模块层就会构造缓存，避免任何导入环。
    from app.infrastructure.config.settings import get_settings
    get_settings.cache_clear()
    log.info("config.env_file.persisted", key=key)
