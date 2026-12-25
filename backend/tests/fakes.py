"""Shared in-memory fakes for the test suite."""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace

from app.domain.entities.ai import AIProviderConfig


class InMemoryAIProviderRepo:
    """In-memory twin of SQLAIProviderRepository.

    Same method names and the same invariants (single default, single
    enabled) so the contract suite can run the same assertions against both:

    - `list` puts the default first, then insertion order;
    - adding/updating with `is_default` clears every other default;
    - `set_default` / `enable_provider` / `disable_provider` reject a
      missing id with LookupError;
    - `update` requires an id and an existing row;
    - enabling one provider disables the others (single active).
    """

    def __init__(self) -> None:
        self._store: dict[int, AIProviderConfig] = {}
        self._id = 0

    async def list(self) -> list[AIProviderConfig]:
        return sorted(
            self._store.values(), key=lambda p: (not p.is_default, p.id or 0),
        )

    async def get(self, provider_id: int) -> AIProviderConfig | None:
        return self._store.get(provider_id)

    async def add(self, cfg: AIProviderConfig) -> AIProviderConfig:
        self._id += 1
        saved = replace(cfg, id=self._id)
        if saved.is_default:
            self._clear_defaults()
        self._store[self._id] = saved
        return saved

    async def update(self, cfg: AIProviderConfig) -> AIProviderConfig:
        if cfg.id is None:
            raise ValueError("update requires id")
        if cfg.id not in self._store:
            raise LookupError(f"ai provider {cfg.id} not found")
        if cfg.is_default:
            self._clear_defaults()
        self._store[cfg.id] = cfg
        return cfg

    async def remove(self, provider_id: int) -> bool:
        return self._store.pop(provider_id, None) is not None

    async def set_default(self, provider_id: int) -> AIProviderConfig:
        if provider_id not in self._store:
            raise LookupError(f"ai provider {provider_id} not found")
        self._clear_defaults()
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

    def _clear_defaults(self) -> None:
        for pid, row in list(self._store.items()):
            if row.is_default:
                self._store[pid] = replace(row, is_default=False)


class InMemoryAIRepository(InMemoryAIProviderRepo):
    """`AIRepositoryPort` shape on top of `InMemoryAIProviderRepo`.

    The use cases talk to the port (`list_providers` / `get_provider` /
    `add_provider` / …); the storage fake keeps the repository's names. One
    adapter for every test that needs a port-shaped fake, so a behavior fix
    lands once instead of in each test file's private copy.
    """

    async def list_providers(self) -> list[AIProviderConfig]:
        return await self.list()

    async def get_provider(self, provider_id: int) -> AIProviderConfig | None:
        return await self.get(provider_id)

    async def add_provider(self, cfg: AIProviderConfig) -> AIProviderConfig:
        return await self.add(cfg)

    async def update_provider(self, cfg: AIProviderConfig) -> AIProviderConfig:
        return await self.update(cfg)

    async def remove_provider(self, provider_id: int) -> bool:
        return await self.remove(provider_id)

    async def analyze(self, cfg: AIProviderConfig, req):
        from app.domain.entities.ai import AIAnalysisResult

        return AIAnalysisResult(answer="ok", model=cfg.model, latency_ms=1)


@asynccontextmanager
async def in_memory_session():
    """A fresh in-memory SQLite session per test: no shared state, no cleanup.

    Repo methods commit internally, so rollback wrappers cannot isolate
    them; a private engine per test can. StaticPool keeps one connection
    shared — separate pool connections would each see their own empty
    :memory: database.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.persistence.models.orm import Base

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with maker() as session:
            yield session
    finally:
        await engine.dispose()
