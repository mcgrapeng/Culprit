"""structlog setup. Used at app startup."""
from __future__ import annotations

import logging
import os
import sys

import structlog

from app.infrastructure.config.settings import get_settings


def configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )

    # 时间戳必须是带日期的 UTC ISO：控制台里只有 `%H:%M:%S` 时，跨天的事故
    # 复现时说不清「这是今天 03:12 还是昨天 03:12」。结构化输出（JSON）留给
    # 采集端（Loki / ES / CloudWatch），`LOG_FORMAT=json` 时一行一个 JSON。
    json_mode = (os.environ.get("LOG_FORMAT", "") or "").strip().lower() == "json"
    renderer = (
        structlog.processors.JSONRenderer()
        if json_mode
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )

    for noisy in ("urllib3", "kubernetes.client.rest", "asyncio", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
