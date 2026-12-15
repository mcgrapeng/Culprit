"""单进程托管前端构建产物：FastAPI 直接 serve `frontend/dist`。

「本地托管」的产品承诺不是"起两个进程"——构建之后应该只跑一个后端，
同一个端口、同一个源，CORS 和代理都不需要。

- dist 不存在（没构建过）时什么都不挂，开发形态照旧。
- API 路由优先；SPA 回退只接 GET/HEAD 的页面导航（没有后缀的请求），
  带后缀但找不到的资源是 404，不是 index.html。
- **API 前缀下的路径不走 SPA。** 打错的接口路径应该说自己不存在，而不是
  200 + 一个 SPA 壳 —— 前端会把 HTML 当 JSON 解析失败，报出一个跟真实
  原因无关的错。
- `index.html` 不缓存（发版即换 hash）；`assets/` 下的指纹文件强缓存。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles


def _find_repo_root(start: Path) -> Path | None:
    """The directory that holds `frontend/` and `backend/` — or None.

    **为什么是「找标记」而不是 `parents[N]`。** 这个文件以前写的是
    `parents[2]`，也就是 `backend/app` —— 而产物在**仓库根**的
    `frontend/dist`。于是 `_DIST` 指向 `backend/app/frontend/dist`，
    那个目录永远不存在，于是「单进程托管前端」这个功能**从来没有真正
    生效过**：dist 不在 → 什么都不挂 → 页面导航 404。

    没人发现，是因为测试把 `_DIST` monkeypatch 成了临时目录 —— 测的是
    「给定一个 dist 会怎样」，不是「默认的 dist 在哪」。

    固定索引是这类 bug 的直接成因（挪一层目录就错，而且错了不报错，
    只是「功能没生效」）。所以这里向上找**标记**：

    - `backend/app` 必须在 —— 它是后端包的固定位置（settings.py 里的
      `parents[2]` 就是它），这一条把候选目录钉死在仓库根，不会是一个
      恰好带了 `frontend/` 的别处。
    - `frontend/` 要么有 `package.json`（源码部署），要么有 `dist/`
      （镜像里只拷构建产物）。

    两个都凑不齐就返回 None —— 那样 `_DIST` 指向一个不存在的路径，
    `mount_frontend` 什么都不挂，开发形态照旧，而不是指着一个错的地方。
    """
    for candidate in [start, *start.parents]:
        if not (candidate / "backend" / "app").is_dir():
            continue
        frontend = candidate / "frontend"
        if (frontend / "package.json").is_file() or (frontend / "dist").is_dir():
            return candidate
    return None


#: The repository root, or None when this file does not live in one.
_REPO_ROOT = _find_repo_root(Path(__file__).resolve())

#: Where the built SPA lives. Missing → development mode, nothing mounted.
_DIST = (_REPO_ROOT / "frontend" / "dist") if _REPO_ROOT is not None else (
    Path(__file__).resolve().parents[2] / "frontend" / "dist"
)
_INDEX = _DIST / "index.html"
_ASSETS = _DIST / "assets"


#: Paths the API owns. A typo under here is a missing endpoint, not a page.
#: The API is mounted at `/api/v1` (see `interface/api/v1/router.py`), but
#: the prefix is matched at `/api` so a typo in the version segment
#: (`/api/v2/...`) is still reported as a missing API rather than as a
#: page navigation.
_API_PREFIX = "api"


def _is_api_path(path: str) -> bool:
    """Whether this path belongs to the API rather than to the page router.

    `/api` on its own counts: it is the API's root, and a request to it is
    a caller who meant the API, not someone navigating to a page named
    "api".
    """
    return path == _API_PREFIX or path.startswith(_API_PREFIX + "/")


def mount_frontend(app: FastAPI) -> None:
    """Serve the built SPA from this process, if it has been built."""
    if not _INDEX.is_file():
        return

    if _ASSETS.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=_ASSETS),
            name="spa-assets",
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(request: Request, full_path: str):  # noqa: ARG001
        # 只接页面导航：API 走 v1_router（先注册），没后缀的 GET 是前端路由。
        if request.method not in ("GET", "HEAD"):
            return PlainTextResponse(status_code=405)
        path = full_path.lstrip("/")
        # API 下的路径不是页面导航。回退到 index.html 会给出一个 200 和一
        # 段 HTML —— 前端于是把 HTML 当 JSON 解析失败，读者看到的是「接口
        # 读不出来」，而真实原因是「这个接口不存在」。
        if _is_api_path(path):
            return JSONResponse(
                status_code=404, content={"detail": "Not Found"}
            )
        candidate = (_DIST / path).resolve()
        # 目录穿越（/../）落回 SPA，不泄露 dist 之外的东西。
        #
        # **用 is_relative_to，不用字符串前缀。** 前缀比对把「同名的兄弟目录」
        # 当成子目录：`_DIST` 是 `…/dist` 时，`…/dist-evil/secret.txt` 的字符串
        # 以 `…/dist` 开头，于是检查放行了一个根本不在 dist 里的文件。
        # `is_relative_to` 比的是路径段。
        #
        # **两边都要 resolve。** macOS 上 `/tmp` 与 `/var` 都是符号链接：
        # 未解析的 `_DIST` 是 `/var/folders/…/dist`，而 `candidate` 解析后是
        # `/private/var/folders/…/dist/logo.svg` —— 两者不可比，于是每一个
        # 静态文件都被误判成「越界」而回退到 index.html。旧代码用字符串前缀
        # 时同样如此（顶层 `logo.svg` 一直是坏的，只是没有测试覆盖到）。
        if not candidate.is_relative_to(_DIST.resolve()):
            candidate = _DIST / "index.html"
        if candidate.is_file() and candidate.suffix:
            return FileResponse(candidate)
        if path and Path(path).suffix:
            return PlainTextResponse(status_code=404)
        return FileResponse(_INDEX, headers={"Cache-Control": "no-cache"})
