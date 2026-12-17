"""Contract tests for PermissionRepositoryPort: the in-memory fake and the
SQL implementation must stay behaviourally aligned.

Use-case tests run against the fake while production runs the SQL repo; drift
between the two would make green tests lie. Every test marked `impl` runs
against both. SQL-only semantics (fail-closed JSON, seeding) live below the
contract suite.
"""
from __future__ import annotations

import dataclasses
from contextlib import asynccontextmanager

import pytest

from app.domain.entities.permissions import AppUser, Role
from app.domain.value_objects.permissions import BUILTIN_ROLES
from app.infrastructure.persistence.models.orm import RoleRow
from app.infrastructure.persistence.repositories.permission_repo import (
    SQLPermissionRepository,
    seed_builtin_roles,
)
from tests.fakes import FakePermissionRepo, in_memory_session


@asynccontextmanager
async def _repo(impl: str):
    if impl == "fake":
        yield FakePermissionRepo()
    else:
        async with in_memory_session() as session:
            yield SQLPermissionRepository(session)


# ── contract: both implementations must agree ───────────────────────────


@pytest.mark.parametrize("impl", ["fake", "sql"])
async def test_add_role_round_trips_through_id_and_name(impl):
    async with _repo(impl) as repo:
        saved = await repo.add_role(
            Role(id=None, name="dev", description="developers", permissions=("logs:read",))
        )
        assert saved.id is not None
        assert await repo.get_role(saved.id) == saved
        assert await repo.get_role_by_name("dev") == saved


@pytest.mark.parametrize("impl", ["fake", "sql"])
async def test_update_role_persists_the_changes(impl):
    async with _repo(impl) as repo:
        saved = await repo.add_role(Role(id=None, name="dev", permissions=("logs:read",)))
        updated = await repo.update_role(
            dataclasses.replace(saved, name="dev2", permissions=("logs:read", "ai:use"))
        )
        assert updated.name == "dev2"
        fetched = await repo.get_role(saved.id)
        assert fetched.name == "dev2"
        assert fetched.permissions == ("logs:read", "ai:use")


@pytest.mark.parametrize("impl", ["fake", "sql"])
async def test_remove_role_reports_whether_something_was_deleted(impl):
    async with _repo(impl) as repo:
        saved = await repo.add_role(Role(id=None, name="dev"))
        assert await repo.remove_role(saved.id) is True
        assert await repo.get_role(saved.id) is None
        assert await repo.remove_role(saved.id) is False
        assert await repo.remove_role(999) is False


@pytest.mark.parametrize("impl", ["fake", "sql"])
async def test_upsert_user_creates_then_updates_the_same_username(impl):
    async with _repo(impl) as repo:
        created = await repo.upsert_user(AppUser(id=None, username="alice", roles=("viewer",)))
        assert created.id is not None
        assert (await repo.get_user("alice")).roles == ("viewer",)

        updated = await repo.upsert_user(
            AppUser(id=None, username="alice", roles=("admin",), disabled=True)
        )
        assert updated.id == created.id
        fetched = await repo.get_user("alice")
        assert fetched.roles == ("admin",)
        assert fetched.disabled is True


@pytest.mark.parametrize("impl", ["fake", "sql"])
async def test_lists_hold_everything_that_was_added(impl):
    async with _repo(impl) as repo:
        await repo.add_role(Role(id=None, name="b"))
        await repo.add_role(Role(id=None, name="a"))
        await repo.upsert_user(AppUser(id=None, username="zoe", roles=("viewer",)))
        await repo.upsert_user(AppUser(id=None, username="amy", roles=("viewer",)))

        # Order is not part of the contract; membership is.
        assert sorted(r.name for r in await repo.list_roles()) == ["a", "b"]
        assert sorted(u.username for u in await repo.list_users()) == ["amy", "zoe"]
        assert await repo.get_user("nobody") is None
        assert await repo.get_role_by_name("nobody") is None
        assert await repo.get_role(999) is None


# ── SQL-only semantics ──────────────────────────────────────────────────


async def test_a_malformed_permissions_cell_fails_closed_not_open():
    """Unreadable permission data means "no permissions" (403), never "all"."""
    async with in_memory_session() as session:
        session.add(RoleRow(name="broken", permissions="not json", builtin=False))
        await session.commit()
        repo = SQLPermissionRepository(session)
        role = await repo.get_role_by_name("broken")
        assert role.permissions == ()


async def test_a_non_list_permissions_cell_fails_closed_too():
    async with in_memory_session() as session:
        session.add(RoleRow(name="obj", permissions='{"a": 1}', builtin=False))
        await session.commit()
        repo = SQLPermissionRepository(session)
        assert (await repo.get_role_by_name("obj")).permissions == ()


async def test_seed_builtin_roles_is_idempotent_and_keeps_operator_edits():
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        assert await seed_builtin_roles(session) == len(BUILTIN_ROLES)
        assert await seed_builtin_roles(session) == 0

        viewer = await repo.get_role_by_name("viewer")
        await repo.update_role(dataclasses.replace(viewer, description="tuned"))
        await seed_builtin_roles(session)
        again = await repo.get_role_by_name("viewer")
        assert again.description == "tuned"
        assert again.id == viewer.id


async def test_update_of_a_missing_role_raises():
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        with pytest.raises(ValueError):
            await repo.update_role(Role(id=999, name="ghost"))


async def test_builtin_roles_list_before_custom_ones():
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        await seed_builtin_roles(session)
        await repo.add_role(Role(id=None, name="zz-custom"))
        names = [r.name for r in await repo.list_roles()]
        assert names[-1] == "zz-custom"
        assert names[:-1] == sorted(names[:-1])


# ── 新权限码要能补进已存在的内置角色行 ─────────────────────────────────


async def test_a_new_permission_code_is_backfilled_into_an_existing_builtin_role():
    """升级路径：新加的权限码必须出现在已存在的 `user` / `viewer` 行里。

    ## 为什么这条测试存在

    内置角色**不可编辑**（`BuiltinRoleError`），而 `seed_builtin_roles`
    原来的行为是「已存在就跳过」。两件事合起来就是一个升级陷阱：

    1. 这个版本新加 `services.read` 到 `viewer` 的目录里；
    2. 一个已经跑过旧的版本的数据库里，`viewer` 行存着旧的那一份权限；
    3. 启动时 seed 跳过它（因为存在）；
    4. 运维也无法把它加上去（内置角色改不了）。

    于是所有人都永远看不到 Service 页 —— 而权限目录里明明有那个码。

    这条测试就是那个场景：先造一份**旧版本**的 `viewer`（不含新码），
    再跑一次 seed，然后断言新码被补上了。
    """
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        # 旧版本留下的那一行：viewer 的旧权限（没有 services.read）。
        old_viewer = ["clusters.read", "namespaces.read", "pods.read",
                      "nodes.read", "events.read", "favorites.read"]
        await repo.add_role(Role(
            id=None, name="viewer", description="旧版本的 viewer",
            permissions=tuple(old_viewer), builtin=True,
        ))

        await seed_builtin_roles(session)

        row = await repo.get_role_by_name("viewer")
        assert "services.read" in row.permissions, (
            "新加的权限码没有被补进已存在的内置角色 —— 升级后没人能看到 Service 页"
        )
        # 旧的码一个都不能丢。
        for code in old_viewer:
            assert code in row.permissions


async def test_backfilling_keeps_the_operators_own_edits():
    """补码只增不减 —— 运维之前手工加的码、改的描述都保留。"""
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        await repo.add_role(Role(
            id=None, name="viewer", description="我们特意改过的描述",
            permissions=("clusters.read", "pods.read", "custom.kept"),
            builtin=True,
        ))

        await seed_builtin_roles(session)

        row = await repo.get_role_by_name("viewer")
        # 手工加的码还在（虽然它不在目录里 —— seed 不删东西）。
        assert "custom.kept" in row.permissions
        # 描述没被覆盖。
        assert row.description == "我们特意改过的描述"
        # 内置定义里有的都补上了。
        assert "services.read" in row.permissions


async def test_seeding_also_restores_a_code_the_operator_removed():
    """**已知的代价，写下来**：运维特意删掉的码也会被补回。

    这个函数区分不了「新加的码」与「运维删掉的码」—— 两种情况在存储里
    都是「没有这个码」。我们选择补（否则新功能永远不可见），代价是：
    一个故意收紧了内置角色的部署，重启后会被补回内置定义里那几个。

    这条测试存在的意义是**把这个代价钉死**：哪天有人改成「不补」，
    它会红，而那是个需要重新想一遍的决定（改「不补」就得回答「那新加
    的权限码怎么进存量数据库」）。

    要真正收紧某个内置角色，正确的做法是建一个自定义角色 ——
    内置角色按设计不可编辑。
    """
    async with in_memory_session() as session:
        repo = SQLPermissionRepository(session)
        # 一个部署把 viewer 收窄到只剩两个码。
        await repo.add_role(Role(
            id=None, name="viewer", description="",
            permissions=("clusters.read", "namespaces.read"),
            builtin=True,
        ))

        await seed_builtin_roles(session)

        row = await repo.get_role_by_name("viewer")
        # 补回了内置定义里的那些（这是上面说的代价）。
        assert "pods.read" in row.permissions
        assert "services.read" in row.permissions


async def test_seeding_a_fresh_database_still_creates_all_three():
    """全新数据库的路径不变：三个内置角色都建出来。"""
    async with in_memory_session() as session:
        created = await seed_builtin_roles(session)
        assert created == len(BUILTIN_ROLES)
        repo = SQLPermissionRepository(session)
        for name in BUILTIN_ROLES:
            assert await repo.get_role_by_name(name) is not None
