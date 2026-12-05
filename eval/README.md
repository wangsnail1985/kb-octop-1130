# 检索评测（eval）

两层评测，对应《代码检查报告》与《使用说明》第 9 章的结论：

| 层 | 数据 | 用途 |
|---|---|---|
| 业务层 | 本目录 `campus_eval.jsonl` + `corpus/` | 发版门禁：校园制度问答的定位、拒答、跨文档综合 |
| 离线层 | MIRACL-zh / T2Ranking / BEIR（自行下载） | 比较 embedding 模型与融合参数（RRF 常量、graph_top_n、分块大小） |

## 目录

```
eval/
  corpus/            4 份校园制度样例（markdown，按标题生成 anchor）
  campus_eval.jsonl  30 条用例：anchor 18 / multi 4 / count 3 / table 2 / reject 3
```

## 快速开始

```bash
# 1) 导入语料到部门库（需要 .env 已配置嵌入模型）
.venv/Scripts/python.exe scripts/seed_eval_corpus.py --reset

# 2) 跑评测（本地直调检索管线，不经 HTTP）
.venv/Scripts/python.exe scripts/eval_retrieval.py --k 8

# 3) 作为门禁：通过率低于阈值时退出码为 1
.venv/Scripts/python.exe scripts/eval_retrieval.py --min-pass 0.85

# 查看每条用例的预测结果
.venv/Scripts/python.exe scripts/eval_retrieval.py --verbose

# 对比 advanced 模式（PageIndex LLM + 图谱实体扩展）
.venv/Scripts/python.exe scripts/eval_retrieval.py --mode advanced
```

CI 中只运行指标单测与数据集校验（不依赖模型）：

```bash
.venv/Scripts/pytest.exe tests/test_eval_metrics.py tests/test_eval_harness.py
```

## 指标

| 指标 | 定义 |
|---|---|
| `recall@k` | 期望文档出现在前 k 条引用中的比例（k 按文档去重计） |
| `mrr` | 首个期望文档的名次倒数 |
| `anchor` | 期望的页码/条款是否命中该文档的引用位置（多文档用例要求全部命中） |
| `reject` | 无答案用例是否返回空上下文 |
| `pass` | 可答用例：recall > 0 且 anchor 命中；拒答用例：无引用 |

引用来源：检索结果末尾的 `<!--octop-kb-citations:[...]-->` 标记，与前端展示的是同一份数据。

## 用例格式

每行一个 JSON 对象：

```json
{"id":"q01","category":"anchor","query":"优秀教师的评选条件有哪些？",
 "expect":[{"filename":"教师评优办法.md","anchor":"§2.1"}],"answers":true}
```

- `expect`：`filename` 必填；`page`（PDF 页码）与 `anchor`（`§2.1`、`¶3`）可选，命中要求子串匹配；
- `answers=false`：库中无答案，期望不返回任何引用；
- `category` 用于分组统计，建议覆盖 `anchor / multi / count / table / reject`。

> 注意：引用标记对同一文档只保留**一条**（最强位置）。因此同一文档不要 pin 两个 anchor；需要多位置综合时用 `multi`（跨文档）或只 pin 一个代表位置。

## 接入公开集

公开集的评测只需要把 `query / 相关段落 / 相关性标签` 映射成上面的 JSONL。建议流程：

1. 把语料按 `filename + anchor` 落成一个知识库（`T2Ranking` 的 passage 可写作 `标题` 作 anchor）；
2. 用 qrels 生成 `expect`（相关性 ≥ 1 的段落全部列出）；
3. 只保留 `recall@k` / `mrr`，忽略 `anchor`（公开集没有页码语义）。

以 MIRACL-zh 为例（下载后）：

```python
# scripts/convert_miracl.py 的等价逻辑示意
import json
corpus = {docid: text for docid, text in read_jsonl("miracl-zh/corpus.jsonl")}
qrels: dict[str, set[str]] = {}
for row in read_jsonl("miracl-zh/qrels/dev.tsv"):
    qrels.setdefault(row["query-id"], set()).add(row["corpus-id"])
cases = []
for query in read_jsonl("miracl-zh/queries.dev.jsonl"):
    positives = qrels.get(query["_id"], set())
    if not positives:
        continue
    cases.append({
        "id": f"miracl-{query['_id']}",
        "category": "public",
        "query": query["text"],
        # 先按 docid 落库时把 docid 写进 filename，这里直接引用
        "expect": [{"filename": f"{docid}.md"} for docid in positives],
        "answers": True,
    })
```

把结果写到 `eval/miracl_zh.jsonl`，再用 `--eval eval/miracl_zh.jsonl` 跑即可。T2Ranking 的 `qrels` 同构，BEIR 把 `corpus-id` 换成去除 `.md` 的标题即可。

> 公开集语料量大（MIRACL-zh 约 10 万段落），导入前建议只保留 qrels 命中的段落 ± 同文档上下文，避免索引与嵌入成本失控。
