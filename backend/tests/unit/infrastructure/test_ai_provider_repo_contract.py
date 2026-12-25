"""Contract suite shared by both AI provider repositories.

`InMemoryAIProviderRepo` (tests/fakes.py) and `SQLAIProviderRepository`
(app/infrastructure/ai/providers/sql_provider.py) must agree on every
invariant the use cases depend on. Running one set of assertions against
both is the only way a fake cannot quietly drift from the real store —
the single-default / single-enabled rules especially, since two rows
claiming either flag makes provider selection ambiguous.

(The audit's leftover #3: the in-memory repo lived inside one test file,
so nothing checked that its semantics matched the SQL one.)
"""
from __future__ import annotations

import dataclasses
from contextlib import asynccontextmanager

import pytest

from app.domain.entities.ai import AIProviderConfig
from app.infrastructure.ai.providers.sql_provider import SQLAIProviderRepository
from app.infrastructure.persistence.models.orm import AIProviderRow
from tests.fakes import InMemoryAIProviderRepo, in_memory_session

KINDS = ("memory", "sql")


@pytest.fixture(autouse=True)
def _isolated_master_key(monkeypatch, tmp_path):
    """Keep the secret file in a per-test temp dir, not backend/data/."""
    monkeypatch.setattr(
        "app.infrastructure.ai.providers.sql_provider._secret_file",
        lambda: tmp_path / ".secret_key",
    )


@asynccontextmanager
async def _repo(kind: str):
    if kind == "memory":
        yield InMemoryAIProviderRepo()
    else:
        async with in_memory_session() as session:
            yield SQLAIProviderRepository(session)


def _cfg(
    name: str = "OpenAI",
    *,
    id: int | None = None,
    is_default: bool = False,
    enabled: bool = True,
    extra: dict[str, str] | None = None,
) -> AIProviderConfig:
    return AIProviderConfig(
        id=id, name=name, provider="openai", model="gpt-4o-mini", api_key="k",
        is_default=is_default, enabled=enabled, extra=extra or {},
    )


@pytest.mark.parametrize("kind", KINDS)
async def test_adding_a_second_default_clears_the_first(kind):
    async with _repo(kind) as repo:
        a = await repo.add(_cfg(name="A", is_default=True))
        b = await repo.add(_cfg(name="B", is_default=True))
        assert (await repo.get(a.id)).is_default is False
        assert (await repo.get(b.id)).is_default is True


@pytest.mark.parametrize("kind", KINDS)
async def test_list_puts_the_default_first(kind):
    async with _repo(kind) as repo:
        await repo.add(_cfg(name="first"))
        await repo.add(_cfg(name="second"))
        await repo.add(_cfg(name="starred", is_default=True))
        names = [p.name for p in await repo.list()]
        assert names[0] == "starred"
        assert sorted(names[1:]) == ["first", "second"]


@pytest.mark.parametrize("kind", KINDS)
async def test_set_default_moves_the_flag_and_rejects_a_missing_id(kind):
    async with _repo(kind) as repo:
        a = await repo.add(_cfg(name="A", is_default=True))
        b = await repo.add(_cfg(name="B"))
        switched = await repo.set_default(b.id)
        assert switched.is_default is True
        assert (await repo.get(a.id)).is_default is False
        assert [p.name for p in await repo.list() if p.is_default] == ["B"]
        with pytest.raises(LookupError):
            await repo.set_default(999)


@pytest.mark.parametrize("kind", KINDS)
async def test_update_rejects_a_missing_id_and_an_unknown_row(kind):
    async with _repo(kind) as repo:
        with pytest.raises(ValueError):
            await repo.update(_cfg())  # id=None
        with pytest.raises(LookupError):
            await repo.update(_cfg(id=999))
        # A rejected update must not disturb the current default.
        a = await repo.add(_cfg(name="A", is_default=True))
        with pytest.raises(LookupError):
            await repo.update(_cfg(id=999, is_default=True))
        assert (await repo.get(a.id)).is_default is True


@pytest.mark.parametrize("kind", KINDS)
async def test_update_round_trips_every_field(kind):
    async with _repo(kind) as repo:
        saved = await repo.add(_cfg(extra={"x": "1"}))
        updated = await repo.update(dataclasses.replace(
            saved, name="renamed", api_base="https://llm", temperature=0.7,
            max_tokens=2048, enabled=False, extra={"y": "2"},
        ))
        fetched = await repo.get(saved.id)
        assert (updated.name, updated.api_base, updated.temperature, updated.max_tokens) == (
            "renamed", "https://llm", 0.7, 2048,
        )
        assert fetched.enabled is False
        assert fetched.api_key == "k"
        assert fetched.extra == {"y": "2"}


@pytest.mark.parametrize("kind", KINDS)
async def test_remove_reports_whether_a_row_was_deleted(kind):
    async with _repo(kind) as repo:
        saved = await repo.add(_cfg())
        assert await repo.remove(saved.id) is True
        assert await repo.get(saved.id) is None
        assert await repo.remove(saved.id) is False
        assert await repo.remove(999) is False


@pytest.mark.parametrize("kind", KINDS)
async def test_enable_is_single_select_and_disable_is_always_allowed(kind):
    async with _repo(kind) as repo:
        a = await repo.add(_cfg(name="A", enabled=True))
        b = await repo.add(_cfg(name="B", enabled=False))

        switched = await repo.enable_provider(b.id)
        assert switched.enabled is True
        assert (await repo.get(a.id)).enabled is False
        assert [p.name for p in await repo.list() if p.enabled] == ["B"]

        disabled = await repo.disable_provider(b.id)
        assert disabled.enabled is False
        assert [p.name for p in await repo.list() if p.enabled] == []

        with pytest.raises(LookupError):
            await repo.enable_provider(999)
        with pytest.raises(LookupError):
            await repo.disable_provider(999)


async def test_sql_reads_a_corrupt_extra_cell_as_empty_not_a_crash():
    async with in_memory_session() as session:
        session.add(AIProviderRow(
            name="x", provider="openai", model="m", api_key="k", extra_json="{not json",
        ))
        await session.commit()
        repo = SQLAIProviderRepository(session)
        assert (await repo.list())[0].extra == {}
