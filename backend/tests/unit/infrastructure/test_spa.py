"""单进程托管构建产物的行为契约：一个端口、一个源；dist 不在就不挂。

**这里有一组测试专门盯住「默认路径」。** 别的测试都把 `_DIST` monkeypatch
成临时目录 —— 那是必要的（CI 不构建前端，产物不一定在），但它只回答了
「给定一个 dist 会怎样」，没回答「默认的 dist 在哪」。

而后者正是那个 bug 的藏身处：`_DIST` 写的是 `parents[2]`，也就是
`backend/app`，而产物在**仓库根**的 `frontend/dist`。那个路径永远不存在，
于是「单进程托管前端」从来没有真正生效过 —— dist 不在 → 什么都不挂 →
页面导航 404。功能没报错，只是没工作。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.infrastructure.web import spa


# ── 默认路径 ──────────────────────────────────────────────────────────────
def test_the_default_dist_is_the_built_frontend_at_the_repo_root():
    """`_DIST` 必须指向仓库根的 `frontend/dist`。

    不依赖 dist 是否真的构建过（CI 的后端 job 不构建前端），只断言**路径** ——
    路径对了，构建与否才是另一件事。
    """
    assert spa._REPO_ROOT is not None, "the package does not live in a repository"
    assert spa._DIST == spa._REPO_ROOT / "frontend" / "dist"
    assert spa._INDEX == spa._DIST / "index.html"
    assert spa._ASSETS == spa._DIST / "assets"


def test_the_repo_root_is_found_by_a_marker_not_a_fixed_depth():
    """向上找标记文件，而不是 `parents[N]`。

    固定索引是这类 bug 的直接成因：挪一层目录就错，而错了不报错，只是
    「功能没生效」。标记文件（`frontend/package.json`）只有仓库根才有。
    """
    from pathlib import Path as _Path

    from app.infrastructure.web.spa import _find_repo_root

    root = _find_repo_root(_Path(spa.__file__).resolve())
    assert root is not None
    assert (root / "frontend" / "package.json").is_file()
    assert (root / "backend" / "app").is_dir()


def test_a_directory_without_the_marker_has_no_repo_root(tmp_path: Path):
    """不在仓库里 → 找不到根 → 什么都不挂，而不是指着一个错的地方。"""
    from app.infrastructure.web.spa import _find_repo_root

    assert _find_repo_root(tmp_path) is None


def test_the_marker_accepts_a_frontend_that_only_has_the_build_output(tmp_path: Path):
    """镜像里可能只拷构建产物，没有 package.json。

    所以标记是两个之一：`frontend/package.json`（源码部署）或
    `frontend/dist/`（只拷了产物）。两个都没有就不是仓库根。
    """
    from app.infrastructure.web.spa import _find_repo_root

    (tmp_path / "backend" / "app").mkdir(parents=True)
    (tmp_path / "frontend" / "dist").mkdir(parents=True)
    assert _find_repo_root(tmp_path) == tmp_path


def test_the_marker_requires_the_backend_package_too(tmp_path: Path):
    """只有 frontend/ 而没有 backend/app 的目录不是仓库根。

    这条把候选目录钉住：别处一个恰好带了 `frontend/` 的目录不该被当成根。
    """
    from app.infrastructure.web.spa import _find_repo_root

    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text("{}")
    assert _find_repo_root(tmp_path) is None


def test_the_default_dist_and_the_marker_agree():
    """两个口径不许分叉：`_DIST` 必须等于「根 + frontend/dist」。"""
    assert spa._DIST.parent.name == "frontend"
    assert spa._DIST.name == "dist"
    assert spa._DIST.parent.parent == spa._REPO_ROOT


@pytest.fixture()
def built_dist(tmp_path: Path, monkeypatch):
    """一份最小的构建产物：index.html + assets 指纹文件 + 顶层 logo。"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>Culprit</html>")
    (dist / "assets" / "app.abc123.js").write_text("console.log(1)")
    (dist / "logo.svg").write_text("<svg/>")
    monkeypatch.setattr(spa, "_DIST", dist)
    monkeypatch.setattr(spa, "_INDEX", dist / "index.html")
    monkeypatch.setattr(spa, "_ASSETS", dist / "assets")
    return dist


@pytest.fixture()
def client(built_dist):
    app = FastAPI()
    spa.mount_frontend(app)
    return TestClient(app)


def test_root_serves_the_spa_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Culprit" in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_unknown_frontend_route_falls_back_to_index(client):
    r = client.get("/pods/default/web-0")
    assert r.status_code == 200
    assert "Culprit" in r.text


def test_hashed_asset_is_served_with_its_content_type(client):
    r = client.get("/assets/app.abc123.js")
    assert r.status_code == 200
    assert "console.log(1)" in r.text


def test_missing_asset_is_404_not_the_spa_shell(client):
    # 指纹资源不存在 = 真 404：把 index.html 当 JS 返回是「白屏但 200」。
    assert client.get("/assets/nope.js").status_code == 404
    assert client.get("/favicon-missing.ico").status_code == 404


def test_directory_traversal_does_not_escape_dist(client, built_dist):
    outside = built_dist.parent / "secret.txt"
    outside.write_text("should not be served")
    r = client.get("/%2e%2e/secret.txt")
    # 落回 SPA 或 404，都不是 dist 外的内容。
    assert r.status_code in (200, 404)
    assert "should not be served" not in r.text


def test_a_sibling_directory_named_like_dist_is_not_reachable(client, built_dist):
    """`dist-evil` 不是 `dist` 的子目录，但它的字符串以 `dist` 开头。

    原来的检查是 `str(candidate).startswith(str(_DIST))` —— 前缀比对按**字符**
    而不是按**路径段**，所以 `…/dist-evil/secret.txt` 被当成了 dist 里的文件，
    于是 `dist` 外的内容被读了出来。`is_relative_to` 比的是路径段。
    """
    sibling = built_dist.parent / f"{built_dist.name}-evil"
    sibling.mkdir()
    (sibling / "secret.txt").write_text("SIBLING-SECRET")
    try:
        r = client.get(f"/%2e%2e/{built_dist.name}-evil/secret.txt")
        assert "SIBLING-SECRET" not in r.text
    finally:
        (sibling / "secret.txt").unlink()
        sibling.rmdir()


def test_a_top_level_static_file_is_served_with_its_own_content(client, built_dist):
    """顶层静态文件（logo.svg）要拿到**它自己**的内容，不是 index.html。

    这个用例之前没人写，所以它坏着也没人知道：目录检查拿未解析的 `_DIST`
    去比解析过的 candidate，而 macOS 上 `/tmp` 与 `/var` 都是符号链接 ——
    两边不可比，于是每一个静态文件都被误判成「越界」而回退到 index.html。
    """
    r = client.get("/logo.svg")
    assert r.status_code == 200
    assert "<svg/>" in r.text
    assert "Culprit" not in r.text  # 不是 SPA 壳


def test_a_static_file_is_served_when_dist_is_reached_through_a_symlink(
    built_dist, monkeypatch
):
    """`_DIST` 本身是符号链接时，静态文件仍然拿得到。

    这才是上面那条规则的真正考点：pytest 的 `tmp_path` **已经是解析过的**
    路径，所以它测不出「一边解析、一边没解析」的不可比。用一个指向真目录
    的符号链接当 `_DIST`，比较的两边才会真的形态不同 ——
    `candidate` 解析后是真实路径，而 `_DIST` 仍是链接路径。
    """
    link = built_dist.parent / "dist-link"
    link.symlink_to(built_dist, target_is_directory=True)
    monkeypatch.setattr(spa, "_DIST", link)
    monkeypatch.setattr(spa, "_INDEX", link / "index.html")
    monkeypatch.setattr(spa, "_ASSETS", link / "assets")

    app = FastAPI()
    spa.mount_frontend(app)
    client = TestClient(app)

    r = client.get("/logo.svg")
    assert r.status_code == 200
    assert "<svg/>" in r.text
    assert "Culprit" not in r.text


def test_a_static_file_outside_dist_is_not_served(client, built_dist):
    """对照：dist 外的文件仍然拿不到。"""
    outside = built_dist.parent / "logo.svg"
    outside.write_text("<svg>OUTSIDE</svg>")
    try:
        r = client.get("/%2e%2e/logo.svg")
        assert "OUTSIDE" not in r.text
    finally:
        outside.unlink()


def test_non_get_navigation_is_rejected(client):
    assert client.post("/pods/default/x").status_code == 405


def test_a_typo_in_the_api_path_is_a_missing_endpoint_not_the_spa(client):
    """打错的接口路径不能说成「一个页面」。

    SPA 兜底路由是 `/{full_path:path}`，它会接住任何没被注册的 GET ——
    包括 `/api/v1/typo`。回退到 index.html 的话，读者拿到的是 200 和一段
    HTML，前端于是把 HTML 当 JSON 解析失败，报出一个跟真实原因无关的错
    （「接口读不出来」，而真实原因是「这个接口不存在」）。

    所以 API 前缀下的路径要说自己不存在。
    """
    r = client.get("/api/v1/typo")
    assert r.status_code == 404
    # 是 JSON，不是那个 SPA 壳。
    assert "application/json" in r.headers.get("content-type", "")
    assert "<html" not in r.text.lower()


def test_a_typo_in_the_api_version_is_also_a_missing_endpoint(client):
    """版本段打错也算 API 路径 —— `/api/v2/...` 不是页面导航。"""
    r = client.get("/api/v2/pods")
    assert r.status_code == 404
    assert "<html" not in r.text.lower()


def test_the_api_root_itself_is_not_a_page(client):
    """`/api` 算 API 路径。

    有人请求 `/api` 就是想找 API，不是想找一个叫 "api" 的页面。
    """
    r = client.get("/api")
    assert r.status_code == 404
    assert "<html" not in r.text.lower()


def test_a_page_whose_name_starts_with_api_is_still_a_page(client):
    """别把前缀判断写得太宽：`/api-docs` 是一个页面，不是 API。

    之前那版用 `path.startswith("api/")`，所以 `/api-docs` 不受影响；
    现在改成按路径段判（`api` 或 `api/…`），`/api-docs` 仍然是页面。
    """
    r = client.get("/api-docs")
    assert r.status_code == 200
    assert "Culprit" in r.text


def test_a_page_navigation_still_gets_the_spa(client):
    """守住另一半：真正的页面导航仍然回退到 index.html。"""
    r = client.get("/pods/default/web-0")
    assert r.status_code == 200
    assert "Culprit" in r.text


def test_without_dist_nothing_is_mounted(tmp_path: Path, monkeypatch):
    # 开发形态（dist 不存在）必须保持「只起后端」：一个 fallback 都不挂。
    monkeypatch.setattr(spa, "_INDEX", tmp_path / "dist" / "index.html")
    app = FastAPI()
    spa.mount_frontend(app)
    assert not any(getattr(r, "path", "") == "/{full_path:path}" for r in app.routes)
