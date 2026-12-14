"""启用是单选，配置不是。

读者可以配好多个模型（远端一套、本地一套、便宜的贵的各一套），需要时
切一个。**保存一个启用的模型 = 它接管**（启用它、停用其它），而不是
被 409 挡下 —— 配置新模型的人显然是想用它，让他先停掉旧的才能加是
把一件平常事变成一道坎。
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from app.application.use_cases.ai import AIUseCases
from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig


class FakeProviderStore:
    def __init__(self) -> None:
        self._id = 0
        self._store: dict[int, AIProviderConfig] = {}

    async def list_providers(self): return list(self._store.values())
    async def get_provider(self, provider_id: int): return self._store.get(provider_id)
    async def add_provider(self, cfg):
        self._id += 1
        saved = replace(cfg, id=self._id)
        self._store[self._id] = saved
        return saved
    async def update_provider(self, cfg):
        self._store[cfg.id] = cfg
        return cfg
    async def remove_provider(self, provider_id: int):
        return self._store.pop(provider_id, None) is not None
    async def set_default(self, provider_id: int):
        self._store[provider_id] = replace(self._store[provider_id], is_default=True)
        return self._store[provider_id]
    async def enable_provider(self, provider_id: int):
        # 与真实实现同构：先停用其它，再启用它。
        for row in self._store.values():
            row = replace(row, enabled=False)
            self._store[row.id] = row
        self._store[provider_id] = replace(self._store[provider_id], enabled=True)
        return self._store[provider_id]
    async def disable_provider(self, provider_id: int):
        self._store[provider_id] = replace(self._store[provider_id], enabled=False)
        return self._store[provider_id]
    async def analyze(self, cfg, req):
        return AIAnalysisResult(answer="ok", model=cfg.model, latency_ms=1)


async def _by_id(uc, provider_id):
    """The use case exposes no single-provider getter — read it off the list."""
    for p in await uc.list_providers():
        if p.id == provider_id:
            return p
    return None


def _cfg(name: str, *, enabled: bool = True, provider: str = "openai", model: str = "gpt-4o-mini") -> AIProviderConfig:
    return AIProviderConfig(
        id=None, name=name, provider=provider, model=model,
        api_key="sk-test", api_base=None, temperature=0.2, max_tokens=256,
        is_default=False, enabled=enabled, extra={},
    )


async def test_list_returns_all_including_disabled():
    store = FakeProviderStore()
    uc = AIUseCases(store)
    await uc.upsert_provider(_cfg("A"))
    await uc.upsert_provider(_cfg("B", enabled=False))
    all_ = await uc.list_providers()
    assert {p.name for p in all_} == {"A", "B"}
    enabled_only = await uc.list_enabled_providers()
    assert {p.name for p in enabled_only} == {"A"}


async def test_saving_a_second_enabled_provider_takes_over():
    # 配置多个、启用一个：新的接管，旧的自动停用 —— 不是被拒。
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    b = await uc.upsert_provider(_cfg("B", enabled=True))

    assert b.enabled is True
    assert (await _by_id(uc, a.id)).enabled is False
    assert [p.name for p in await uc.list_enabled_providers()] == ["B"]
    # 两个都还在库里 —— 配置没被丢掉。
    assert {p.name for p in await uc.list_providers()} == {"A", "B"}


async def test_can_enable_when_other_is_disabled():
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    await uc.upsert_provider(replace(_cfg("A", enabled=False), id=a.id))
    b = await uc.upsert_provider(_cfg("B", enabled=True))
    assert b.enabled == True
    assert [p.name for p in await uc.list_enabled_providers()] == ["B"]


async def test_can_update_same_provider():
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    same = replace(a, temperature=0.7)
    updated = await uc.upsert_provider(same)
    assert updated.temperature == 0.7


async def test_enable_provider_switches_to_it():
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    b = await uc.upsert_provider(_cfg("B", enabled=False))

    await uc.enable_provider(b.id)
    assert (await _by_id(uc, b.id)).enabled is True
    assert (await _by_id(uc, a.id)).enabled is False
    assert [p.name for p in await uc.list_enabled_providers()] == ["B"]


async def test_disable_provider_stops_it():
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    await uc.disable_provider(a.id)
    assert (await _by_id(uc, a.id)).enabled is False
    assert await uc.list_enabled_providers() == []


async def test_disabling_the_last_enabled_one_is_allowed():
    # 停用最后一个是可以的 —— 面板会说「还没配模型」，那比「配了一个
    # 连不上的模型」诚实。
    store = FakeProviderStore()
    uc = AIUseCases(store)
    a = await uc.upsert_provider(_cfg("A", enabled=True))
    await uc.disable_provider(a.id)
    assert await uc.list_enabled_providers() == []
