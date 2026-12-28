"""把要发给模型的日志行降噪 —— 更少、更准，但坐标不能丢。

## 为什么值得做

一次真实排查的日志片段里，绝大多数行是**同一行的重复**：一个连接被拒
的 Pod 在 500 行里写 400 行同样的 `connection refused`，或者一个健康检查
每 10 秒写一行 `GET /healthz 200`。把这些堆给模型有两个代价：

1. **贵**：400 行重复占着 token，而模型每多读一行就多一点出错的机会。
2. **不准**：真正的那一行异常被埋在 400 行噪音里，模型的注意力被稀释。

降噪把连续重复的行折成一行 + 重复次数，模型看到的行数与 token 都显著
下降，而「重复了 400 次」这个事实**没有丢** —— 那本身往往就是根因线索
（一个从不停止重试的循环）。这就是「更少更准」：不是删掉信息，而是把
「同一件事说了 400 遍」压成一句「这件事重复了 400 次」。

## 折叠规则

**只折叠相邻的、抹平时间戳后逐字相同的行**。理由：

- **时间戳不算内容**。真实日志里几乎每一行都带自己的时间戳（logrus 的
  `time="…"`、行首 ISO、JSON 里的 `at`），所以按逐字相等比较**一行都
  折不了** —— 降噪对真实数据完全无效。真实集群实测：516 行里 409 行
  是同一句话（只是时间戳不同），逐字比较折 0 行，抹平时间戳后折 321 行。
- 其它可变字段（端口号、计数、requestId）**不抹** —— 它们变了就意味
  着那不是同一件事。
- 不相邻的重复不折叠 —— 那两行的中间发生过别的事，把它们合成一条会
  抹掉「中间那件事发生在这 400 次重试之间」这一事实。
- 不折叠「长得像但不完全相同」的行（不同端口号的 connection refused）——
  那需要语义判断，而这一步是纯函数。模型自己看得见那几行是相似的。
- 空白差异不算不同。日志里常见的对齐空格不该让两行「不同」。

## 坐标不能丢

引用角标靠「整行精确相等」挂行号（`aiCitations.ts`），而模型引用的是
**发出去的**那一行。所以降噪之后必须把「发出去的第 i 行对应原来的第几行」
一起给出来 —— 否则：

- 角标指的行号会整体错位（折叠掉的行让后面每一行都提前了）；
- 点角标跳到日志里会找不到那一行。

`DenoisedLines.source` 就是那张表：`source[i]` 是 `lines[i]` 在原始列表里
的下标。折叠后的那一行的 `source` 是它**第一行**的原下标（最旧的那次）。

## 遮蔽在它之前

`redact_lines` 先跑，所以折叠是在**遮蔽后的行**上判定的。这是对的：模型
能看到的只有遮蔽后那份，而那两行被遮成同一个样子之后对模型来说就是同一
行。反过来（先折再遮）会把「原文里有 `password=***` 和 `password=***`」
当成不重复 —— 而那个区别对模型本来就不存在，也不该存在。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 时间戳在行里的三种真实形态（都在真实集群里见过）：
#
#   time="2026-09-08T16:24:31Z" level=info msg=…      logrus
#   2026-12-02T10:08:31.542Z …                        ISO 开头
#   {"at":"2026-12-02T10:08:31.542Z","event":…}     JSON 里的 at/ts/time
#
# 为什么要认它们：**真实日志里几乎每一行都有自己的时间戳**。按逐字相等
# 比较时，「同一句话说了 400 遍」根本不会相等 —— 降噪对真实数据完全
# 无效。真实集群上实测：516 行里 409 行是同一句话（只是时间戳不同），
# 逐字比较折 0 行，去掉时间戳后折 321 行（78%）。
_ISO = r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})?"
#: logrus 的 `time="…"`（键名也可能是 ts / timestamp）。
_LOG_TIME_KEY = re.compile(rf'(?P<k>\b(?:time|ts|timestamp)=")(?:{_ISO})(?P<q>")')
#: 行首的 ISO 时间戳（后面跟空白）。
_LEAD_ISO = re.compile(rf'^\s*(?:{_ISO})(?=\s)')
#: JSON 里的时间字段（`"at":"…"` / `"ts":"…"` / `"time":"…"`）。
_JSON_TIME = re.compile(rf'(?P<k>"(?:at|ts|time)"\s*:\s*")(?:{_ISO})(?P<q>")')
#: 归属前缀后面紧跟的**第二个**时间戳。
#:
#: AI 日志证据的每一行都带归属前缀（`<ISO> [<LEVEL>] [<container 或
#: pod/container>] <内容>`），而 `_LEAD_ISO` 只能抹**行首**那一个。应用自己
#: 在内容开头又写了一个时间戳时（`2026-12-02T10:08:31Z [error] [app]
#: 2026-12-02T10:08:30Z boom`），两个时间戳都变 —— 只抹前面那个的话，「同一
#: 句话说了 400 遍」逐字比较仍然不相等，降噪对带前缀的行**完全失效**。
#:
#: 只认「归属前缀紧跟的那个」：前缀之后的内容属于应用，它的其它可变字段
#: （端口号、计数、requestId）一律不抹 —— 与文件顶部那条纪律一致。
_ATTR_HEAD = re.compile(
    rf'^(?P<head>\s*(?:{_ISO})\s+\[[^\]\n]*\]\s+\[[^\]\n]*\]\s+)(?:{_ISO})(?=\s)'
)


def fold_key(line: str) -> str:
    """把一行里**只变时间**的部分抹平，得到折叠比较用的键。

    只抹时间戳 —— 那不是一句话的内容。端口号、计数、requestId 这些都
    不动（它们变就意味着那两行不是同一件事）。

    日志里没有时间戳的（裸消息）原样返回。
    """
    s = line.strip()
    if not s:
        return s
    s = _LOG_TIME_KEY.sub(lambda m: m.group("k") + "<ts>" + m.group("q"), s)
    s = _JSON_TIME.sub(lambda m: m.group("k") + "<ts>" + m.group("q"), s)
    s = _ATTR_HEAD.sub(lambda m: m.group("head") + "<ts>", s)
    s = _LEAD_ISO.sub("<ts>", s)
    return s


@dataclass(frozen=True, slots=True)
class DenoisedLines:
    """降噪之后要发出去的行，以及它们与原始坐标的对应。

    `source[i]` 是 `lines[i]` 在**原始**列表里的下标。`dropped` 是被折掉
    的行数。`collapsed` 是 (原下标, 连续次数) 的列表 —— 前端靠它把自己
    的那份片段重现成模型看到的样子（只送记录，不重送全文：降噪的**决定**
    在服务端，前端只是机械地应用它）。
    """

    lines: list[str]
    source: list[int]
    dropped: int
    collapsed: tuple[tuple[int, int], ...] = ()

    @property
    def changed(self) -> bool:
        return self.dropped > 0

    def saved_chars(self, original: list[str]) -> int:
        """折叠省下了多少个字符（可度量的减噪收益）。"""
        sent = sum(len(l) for l in self.lines)
        raw = sum(len(l) for l in original)
        return max(0, raw - sent)


def denoise_lines(
    original: list[str], *, min_repeats: int = 2,
) -> DenoisedLines:
    """把相邻的重复行折成一行 + 次数标记。

    `min_repeats` 是「折」的门槛：1 表示一行也折（那等于什么也没做，因为
    只有一次出现没有东西可折）。默认 2 —— 出现两次及以上才值得说「重复」。
    """
    n = len(original)
    if n == 0:
        return DenoisedLines(lines=[], source=[], dropped=0)

    lines: list[str] = []
    source: list[int] = []
    collapsed: list[tuple[int, int]] = []
    i = 0
    while i < n:
        key = fold_key(original[i])
        j = i + 1
        while j < n and fold_key(original[j]) == key:
            j += 1
        run = j - i
        if run >= min_repeats:
            # 折叠：保留第一次出现的文本，并说清楚它重复了几次。
            #
            # 标记写成 `  (xN)` 而不是改一行格式：它足够短（省 token）并且
            # 逐字出现在发出去的文本里，模型引用它时角标仍能整行匹配。
            lines.append(f"{original[i]}  (x{run})")
            source.append(i)
            collapsed.append((i, run))
        else:
            # 未到门槛：这一整段原样保留。只追第一行会把其余的行丢掉 ——
            # `min_repeats=4` 下三行相同就只剩一行了。
            for k in range(i, j):
                lines.append(original[k])
                source.append(k)
        i = j

    return DenoisedLines(
        lines=lines, source=source, dropped=n - len(lines),
        collapsed=tuple(collapsed),
    )
