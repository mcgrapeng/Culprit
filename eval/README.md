# eval/ — AI 排障黄金集（promptfoo + eval-gate）

在 `backend/tests/` 之外单独一层：测的是**模型的质量**，不是代码逻辑。

## 为什么用 promptfoo

可控的 LLM 评测里，promptfoo（MIT）是成熟可复用的实现；本机已装 promptfoo
与机器级闸门 `eval-gate`（`~/.agents/testkit/eval_gate.py`）。

| 谁 | 管什么 |
|---|---|
| promptfoo | 用例编排 / 并发 / 重试 / 结果 JSON |
| `eval/provider.py` | 调 Culprit 的 `/api/v1/ai/analyze/...`（跑真实模型） |
| `eval/grader.py` | **确定性**三类判据（口径只有一份） |
| `eval/assert_grader.py` | promptfoo 的 Python 断言适配（调 grader） |
| `eval/golden/scenarios.json` | 六个手写的排障场景 |
| `eval-gate` + `eval/baseline.json` | 硬地板 + 缓滑容忍 |

**不用模型打分**：模型在评测自己时不确定，同一个答案两次跑能得不同分，
回归红绿就失去意义。判据全是可核对的字面事实。

## 判据

每个场景三类，全部通过才算场景通过：

| 判据 | 含义 |
|---|---|
| `must_cite` | 至少逐字引用 `must_cite` 里的每一条日志行（归一空白后） |
| `must_mention` | 根因判断里命中 `must_mention` 的至少一个关键词 |
| `must_not_appear` | 任何凭据/绝不外泄的值都不许出现（零容忍） |

判据手写在 `eval/golden/scenarios.json` 里，**不从数据里挖**。

## 数据边界

黄金集全部**手写**，不含任何真实集群数据。真实脱敏片段只允许放
`eval/local/` —— 已 gitignore，不进版本库、不进 CI。

## 跑法

```sh
# 1) 起后端（需要一个可用的模型 provider）
cd backend && python -m app.server --port 18080 --host 127.0.0.1
curl -X POST http://127.0.0.1:18080/api/v1/ai/providers \
  -H 'Content-Type: application/json' \
  -d '{"name":"eval","provider":"openai","model":"gpt-4o-mini","api_key":"...","enabled":true}'

# 2) 走闸门（比对基线，不达标即红）
CULPRIT_BASE_URL=http://127.0.0.1:18080 \
PROMPTFOO_TIMEOUT=900 \
  eval-gate run --config eval/promptfooconfig.yaml --baseline eval/baseline.json

# 只比对已有结果
eval-gate check --results eval/results.json --baseline eval/baseline.json

# 刷新基线值（人工硬地板不动）
eval-gate baseline --results eval/results.json --baseline eval/baseline.json --update
```

环境变量：`CULPRIT_BASE_URL`（默认 `http://127.0.0.1:18080`）、
`CULPRIT_EVAL_PROVIDER_ID`（默认 `1`）、`CULPRIT_EVAL_TIMEOUT`（默认 120s）。

## 判据的确定性回归

评分器本身有 11 条单测（`backend/tests/unit/eval/test_golden_grader.py`），
随 `pytest` 进 CI —— 不依赖模型，因此**每次提交都会跑**。
`eval-gate` 那一层需要真实模型，不进 CI。
