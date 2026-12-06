# 检索评测（eval）

两层评测，对应《知识库代码检查报告》与《使用说明》第 9 章的结论。
本文说明评测体系与用例格式；数据本身仍在仓库根的 `eval/` 目录。
配套：`BASELINE.md`（业务层基线）、`T2RANKING_REPORT.md`（公开集报告）。

| 层 | 数据 | 用途 |
|---|---|---|
| 业务层 | `eval/campus_eval.jsonl` + `eval/corpus/` | 发版门禁：校园制度问答的定位、拒答、跨文档综合 |
| 离线层 | MIRACL-zh / T2Ranking / BEIR（自行下载） | 比较 embedding 模型与融合参数（RRF 常量、graph_top_n、分块大小） |

## 目录

```
eval/                            （仓库根，数据所在）
  corpus/            4 份校园制度样例（markdown，按标题生成 anchor）
  campus_eval.jsonl  30 条用例：anchor 18 / multi 4 / count 3 / table 2 / reject 3
  t2ranking.jsonl    公开集用例（T2Ranking-1w 抽样，100 条，分层随机）
  t2ranking_corpus/  公开集语料（每段一个 .md，文件名即 passage id）

docs/evaluation/                 （本文档所在）
  README.md          本文件：评测体系与用例格式
  BASELINE.md        业务层基线（修复前后对比 + 泛化验证）
  T2RANKING_REPORT.md 公开集报告（分层结果、失败分析）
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

## T2Ranking-1w（已内置）

`scripts/convert_t2ranking.py` 把 T2Ranking 转成本目录的用例格式与语料。数据来自两个来源，**id 空间一致**（C-MTEB 把 THUIR 的 `pid` 存成字符串，可直接 join）：

| 文件 | 来源 | 内容 |
|---|---|---|
| `data/t2ranking/corpus.parquet` | `C-MTEB/T2Retrieval` | 118,605 段落（`id`, `text`） |
| `data/t2ranking/qrels.dev.tsv` | `THUIR/T2Ranking` | 检索级 qrels（`qid`, `pid`），22,812 条查询 |
| `data/t2ranking/queries.dev.tsv` | `THUIR/T2Ranking` | 查询文本（`qid`, `text`） |

下载（hf-mirror 镜像可用）：

```bash
mkdir -p data/t2ranking
curl -L -o data/t2ranking/corpus.parquet \
  https://hf-mirror.com/datasets/C-MTEB/T2Retrieval/resolve/main/data/corpus-00000-of-00001-8afe7b7a7eca49e3.parquet
curl -L -o data/t2ranking/queries.parquet \
  https://hf-mirror.com/datasets/C-MTEB/T2Retrieval/resolve/main/data/queries-00000-of-00001-930bf3b805a80dd9.parquet
curl -L -o data/t2ranking/qrels.dev.tsv \
  https://hf-mirror.com/datasets/THUIR/T2Ranking/resolve/main/data/qrels.retrieval.dev.tsv
curl -L -o data/t2ranking/queries.dev.tsv \
  https://hf-mirror.com/datasets/THUIR/T2Ranking/resolve/main/data/queries.dev.tsv
```

转换（分层随机抽样，按「相关段落数 × 查询长度」交叉成 6 类，每类等额）：

```bash
.venv/Scripts/python.exe scripts/convert_t2ranking.py --queries 100 --distractors 3000
```

> `--distractors` 是**其他查询的正例**——公开语料只含 qrels 命中的段落，直接取「非正例」是空的；这些段落对当前查询不相关，但同分布，正好充当干扰项。没有干扰样本时，小切片几乎必中，分数没有区分度。

导入**独立知识库**（公开集语料不能混进业务库，否则污染业务评测）：

```bash
.venv/Scripts/python.exe scripts/seed_eval_corpus.py \
    --sub s02_padmin01 --kb "T2Ranking公开集" \
    --corpus-dir eval/t2ranking_corpus --max-documents 5000 --batch-index
```

跑评测：

```bash
.venv/Scripts/python.exe scripts/eval_retrieval.py \
    --eval eval/t2ranking.jsonl --k 8 \
    --user s02_padmin01 --kb "T2Ranking公开集"
```

> `--kb` 按名字限定检索范围：`admin` 能看到所有库，不限定就会把业务语料混进公开集评测。
> `--batch-index` 一次远程请求嵌入整批文档，比逐文档快约 7 倍；不带 `--reset` 时会跳过已 ready 的文档，可断点续跑。
