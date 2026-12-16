"""可选的历史日志后端适配器。

这个包里**每一个**模块都是可选的：默认安装不包含它们依赖的任何东西，
也不配置它们任何一个。它们只在被显式开启时才被 import。

（`victorialogs` 只用 `httpx` —— 已经是默认依赖了 —— 所以它不需要额外的
可选依赖。其他后端（如果加了）可能需要，那些依赖进
`requirements-optional.txt`，不进默认的 `requirements.txt`。）
"""
from __future__ import annotations
