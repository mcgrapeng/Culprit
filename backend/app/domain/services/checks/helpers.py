"""检查器规则用的小工具：镜像 tag 解析、selector 匹配。

两条都不是「大概」的解析：

* 镜像里 `registry:5000/nginx` 那个冒号是端口，不是 tag。所以要先切掉
  最后的 `/` 之前的部分，再在剩下的段里找最后一个 `:`。切错了会把
  `registry:5000/nginx` 说成「用了 latest」——一个假阳性。
* selector 匹配是「全部键值相等」。空 selector 在 Kubernetes 里对
  NetworkPolicy / PDB 是「选中整个 namespace」，在 Service 上却表示
  「不选任何 Pod」—— 两条规则的语义不同，所以这里只提供「怎么算匹配」，
  空 selector 的处理留在各自规则里。
"""
from __future__ import annotations


def image_tag(image: str) -> str | None:
    """返回镜像的 tag。`None` 有两个来源：没写 tag，或者是一个 digest。

    调用方要能把这两者分开 —— 「没写 tag」（隐含 latest）和
    「用 digest 钉死了」（最安全）是完全相反的结论。所以 digest 返回
    空串 `""`，没写 tag 返回 `None`。
    """
    if not image:
        return None
    if "@" in image:
        return ""
    last_slash = image.rfind("/")
    tail = image[last_slash + 1:]
    if ":" in tail:
        return tail.rsplit(":", 1)[1]
    return None


def is_digest_pinned(image: str) -> bool:
    return bool(image) and "@" in image


def selector_matches(
    selector_labels: dict[str, str], target_labels: dict[str, str],
) -> bool:
    """selector 的每个键值都出现在 target labels 里。

    空 selector 在这里返回 True（空集是任何集合的子集）—— 这是「怎么算
    匹配」的正确答案，但是否该用空 selector 覆盖全 namespace 由规则决定。
    """
    return all(target_labels.get(k) == v for k, v in selector_labels.items())
