"""评测用的内存 provider 仓储 —— 不读本机 SQLite、不写库。

为什么不复用 `tests/fakes.py`：评测是**产品资产**（跑真实模型、看答案质量），
不该依赖测试目录里的替身 —— 那边改一个字段名就会让评测跑不起来，而跑不
起来时没人知道是评测坏了还是模型坏了。

只实现 `LiteLLMAIRepository` 会调用的那组方法（与 `SQLAIProviderRepository`
同形）。不是完整实现：`list / get / add` 之外的方法在评测路径上不会被调用，
缺了它在真实调用里立刻 AttributeError，不会静默出错。
"""
from __future__ import annotations

from dataclasses import replace

from app.domain.entities.ai import AIProviderConfig


class EvalProviderRepo:
    def __init__(self) -> None:
        self._store: dict[int, AIProviderConfig] = {}
        self._id = 0

    async def list(self) -> list[AIProviderConfig]:
        return sorted(self._store.values(), key=lambda p: (not p.is_default, p.id or 0))

    async def get(self, provider_id: int) -> AIProviderConfig | None:
        return self._store.get(provider_id)

    async def add(self, cfg: AIProviderConfig) -> AIProviderConfig:
        self._id += 1
        saved = replace(cfg, id=self._id)
        self._store[self._id] = saved
        return saved

    async def update(self, cfg: AIProviderConfig) -> AIProviderConfig:
        if cfg.id is None:
            raise ValueError("update requires id")
        if cfg.id not in self._store:
            raise LookupError(f"ai provider {cfg.id} not found")
        self._store[cfg.id] = cfg
        return cfg

    async def remove(self, provider_id: int) -> bool:
        return self._store.pop(provider_id, None) is not None

    async def set_default(self, provider_id: int) -> AIProviderConfig:
        if provider_id not in self._store:
            raise LookupError(f"ai provider {provider_id} not found")
        for pid, row in list(self._store.items()):
            if pid != provider_id and row.is_default:
                self._store[pid] = replace(row, is_default=False)
        self._store[provider_id] = replace(self._store[provider_id], is_default=True)
        return self._store[provider_id]

    async def enable_provider(self, provider_id: int) -> AIProviderConfig:
        if provider_id not in self._store:
            raise LookupError(f"ai provider {provider_id} not found")
        for pid, row in list(self._store.items()):
            if pid != provider_id and row.enabled:
                self._store[pid] = replace(row, enabled=False)
        self._store[provider_id] = replace(self._store[provider_id], enabled=True)
        return self._store[provider_id]

    async def disable_provider(self, provider_id: int) -> AIProviderConfig:
        if provider_id not in self._store:
            raise LookupError(f"ai provider {provider_id} not found")
        self._store[provider_id] = replace(self._store[provider_id], enabled=False)
        return self._store[provider_id]
