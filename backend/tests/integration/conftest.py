"""集成测试的共享夹具。

## 为什么需要清缓存

用例层的缓存是**进程级**的（`ScopedCaches` 模块单例），key 形如
`<scope>|<东西>|<cluster>|<namespace>`。测试里所有 client 都是同一个
`scope`（默认 session），于是：

  1. test_a 用一份带 3 条事件的 fake 跑 `/timeline`，结果进了缓存；
  2. test_b 用另一份 fake 再请求同一个 URL，**拿到的是 step 1 的结果**。

这不是被测代码的 bug —— 线上每个会话的 token 不同，缓存本来就该命中。
但测试之间必须互相看得见自己的 fake：所以每个用例前后把默认 scope 的
缓存清掉。
"""
from __future__ import annotations

import pytest

from app.infrastructure.cache.ttl_cache import invalidate_scope


@pytest.fixture(autouse=True)
def _flush_caches_between_tests():
    """每个集成用例前后清一次缓存，避免互相污染。"""
    # 开发会话的 token 是 `dev`（`session.DEV_TOKEN`）—— 开放的集成测试
    # 都跑在它上。`""` 与 `"test"` 是其它测试用的 scope。
    for scope in ("dev", "", "test"):
        invalidate_scope(scope)
    yield
    for scope in ("dev", "", "test"):
        invalidate_scope(scope)
