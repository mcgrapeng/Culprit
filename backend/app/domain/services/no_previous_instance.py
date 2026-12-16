"""「这个容器没有上一轮的日志」—— 一个领域事实，不是传输层错误。

问「上一个实例的日志」（`kubectl logs --previous`）而容器从没重启过时，
apiserver 回 400。把它当「Pod 不存在」是错的：Pod 好端端在那儿，只是
没有更早的一次运行可比。

这件事本来只活在 apiserver 的错误码里，而那个码是 transport 层的细节。
放在这一层，是为了让「读不到上一轮」成为一个**领域里说得清的事实**：
上层不必知道 Kubernetes 用哪个状态码表示它，也不必把它翻译成
「对象不存在」—— 那会让读者去查一个根本不存在的问题。

不属于这里的东西：权限不足（那是 access control 的事）、Pod 真没了
（那是对象生命周期的事）。这里只回答一个问题：**没有更早的那一轮**。
"""
from __future__ import annotations


class NoPreviousInstanceError(Exception):
    """这个容器没有更早的实例可以读日志。

    `container` 是出问题的那个容器名（可能为空 —— 单容器 Pod 时）。
    """

    def __init__(self, container: str | None = None) -> None:
        self.container = container or ""
        super().__init__(
            f"容器 {self.container} 没有上一个实例的日志（它从未重启过）"
            if self.container
            else "这个 Pod 没有上一个实例的日志（它从未重启过）"
        )
