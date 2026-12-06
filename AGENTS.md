# AGENTS.md — 给 AI 维护者的指南

本文件是 `school-kb` 仓库的**协作契约**。人类与 AI 维护者都以此为准。

---

## 1. 30 秒定位

| 你要改什么 | 去哪 |
|---|---|
| HTTP 路由 | `kb/api/routers/` |
| 权限判定 | `kb/auth/scope.py`、`kb/db/repos/knowledge.py: list_visible` |
| 检索链路 | `kb/knowledge/retrieval/` |
| 文档入库 | `kb/knowledge/ingest/` |
| 索引/分块存储 | `kb/knowledge/retrieval/vector_index.py`、`pg_vector_index.py` |
| 知识图谱 | `kb/knowledge/graph/` |
| MCP 接入 | `kb/knowledge/mcp/`、`kb/api/routers/mcp.py` |
| 前端页面 | `dashboard/src/pages/KnowledgeBases/` |
| 前端通用件 | `dashboard/src/components/`、`dashboard/src/utils/` |
| 评测 | `kb/knowledge/evaluation/`、`scripts/eval_retrieval.py`、`eval/` |
| 文档 | `docs/` |

完整目录树见 [`README.md`](README.md)。

---

## 2. 模块边界（不要越界）

后端分层是单向依赖，越层引用会制造循环：

```
api/routers  →  auth  →  db/repos  →  db
     ↓
knowledge/service  →  knowledge/{retrieval,ingest,storage,graph}
```

- `kb/knowledge/retrieval/` 只依赖 `storage/`、`ingest/`、`graph/` 的**公开函数**，
  不 import `kb/api/*`；
- `kb/api/routers/knowledge_bases/support.py` 是路由层共享助手（载荷构造、
  错误映射、作用域规则），各子路由模块从它取工具函数，**不要**在各子路由里
  重复实现同一段错误映射；
- `kb/knowledge/service.py` 是业务服务层，路由只调它，不直接碰 repo。

前端同构：

- `dashboard/src/pages/KnowledgeBases/index.tsx` 只放**状态与 JSX**；
  纯函数进 `baseHelpers.tsx`，独立 UI 进同目录的独立组件文件；
- 跨页复用才放 `components/`；只在单页内用就放 `pages/<Page>/` 下。

---

## 3. 不可改动的兼容约定（改了会破坏已部署数据）

以下几处**字面**保留历史命名，是数据兼容需要，不是遗漏：

| 位置 | 内容 | 原因 |
|---|---|---|
| `kb/db/migrations/001–004` | 迁移文件中的 `company` 字样 | schema 演进记录，兼容已部署库 |
| `kb/db/file_store.py` | `octop_knowledge` 旧 schema 名 | 旧版本落盘数据的读取路径 |
| `kb/knowledge/retrieval/citations.py` | `<!--octop-kb-citations:` 标记 | 已存分块的引用线格式 |
| `dashboard/src/utils/parseKnowledgeCitations.ts` | 同一标记 | 前端解析后端输出，必须一致 |
| `kb/db/migrations/005_school_rename.sql` | `company→school` 迁移 | 已执行过的迁移不可重写 |

**迁移文件只增不改**：新变更一律新增编号（`006_*.sql` + `006_*.pg.sql` 两份）。

---

## 4. 权限模型：唯一出口

所有可见性判定只走两处，不要另起炉灶：

- `KnowledgeRepo.list_visible()` —— HTTP 列表接口；
- `resolve_key_scope()` —— MCP Key 鉴权。

角色语义：

- `system_admin` 跨校全部可见；
- `school_admin` 本校校级库读写 + 本校部门库只读；
- `dept_admin` 本部门库读写；
- `dept_user` 纯只读，不建库。

改权限前先读 `tests/test_role_matrix.py` 与 `tests/test_cross_school_dept.py`，
这两组是越权回归网。

---

## 5. 检索与拒答

检索有两层相关性门槛（绝对余弦值，**换嵌入模型必须重新标定**）：

| 配置 | 默认 | 作用 |
|---|---|---|
| `KB_RETRIEVAL_MIN_SIMILARITY` | `0.58` | 库级：该库是否覆盖问题 |
| `KB_RETRIEVAL_MIN_HIT_SIMILARITY` | `0.45` | 命中级：过滤弱命中 |

`basic` = 向量 + 关键词 RRF；`advanced` 叠加 PageIndex + 图谱一跳扩展 + Rerank。

远程模型调用（嵌入、重排）带退避重试；重排的 404 视为**路由答复**而非故障，
按原逻辑切换请求形态，不算失败。

改检索逻辑后跑：

```bash
uv run python scripts/eval_retrieval.py --k 8 --verbose
```

业务层基线 30/30（`docs/evaluation/BASELINE.md`）。低于基线必须说明原因。

---

## 6. 验证命令（提交前必跑）

```bash
# 后端：81 用例，无需网络
uv run pytest tests/ -q

# 前端类型检查 + lint
cd dashboard && npx tsc -b --force && npx eslint .

# 前端生产构建
cd dashboard && npm run build
```

改了 HTTP 路由还要核对**路由表未变**（增删端点时）：

```bash
uv run python -c "
from kb.app import create_app
from fastapi.routing import APIRoute
def walk(routes, prefix=''):
    for r in routes:
        if isinstance(r, APIRoute): yield prefix + r.path, tuple(sorted(r.methods))
        else:
            ic, orig = getattr(r,'include_context',None), getattr(r,'original_router',None)
            if ic is not None and orig is not None: yield from walk(orig.routes, prefix + (ic.prefix or ''))
app = create_app()
for p, m in sorted(walk(app.routes)): print(m, p)
"
```

---

## 7. 改动时的规矩

- **先读再改**：改一个文件前先把它读完，尤其 `kb/knowledge/service.py`、
  `kb/db/repos/knowledge.py` 这类跨层文件；
- **不新增无主文件**：每个新文件都要能被归入既有目录；实在归不了放 `else/`
  并在 `else/README.md` 登记来历与归宿；
- **前端不加死代码**：新增依赖前先确认真的 import 了；
  `npm run build` 通过不代表用到了 —— 用 `grep` 核对引用；
- **注释写约束，不写废话**：只解释「为什么这样写」「不能改成什么」，
  不复述代码在做什么；
- **中文注释与英文 docstring 并存是允许的**：业务规则用中文，
  模块职责用英文 docstring，保持现状风格。

---

## 8. 环境与密钥

- `.env` **不入库**（已在 `.gitignore`）；模板是 `.env.example`；
- 模型 API Key 只存在于 `.env` 与进程内存，**不写入数据库**
  （`model_providers.api_key_env` 只存变量名）；
- MCP Key 只存哈希（`mcp_api_keys.key_hash`），明文仅签发时返回一次；
- 测试不需要网络：conftest 用确定性假向量，并关闭两个相似度阈值。

---

## 9. 数据目录

| 路径 | 内容 | 是否入库 |
|---|---|---|
| `data/` | 运行时数据库、文档原文、索引 sidecar | 否（`.gitignore`） |
| `data/knowledge/<kb_id>/index.sqlite` | 每库独立的分块向量 + PageIndex 树 | 否 |
| `eval/t2ranking_corpus/` | 公开集语料（3,461 段，脚本生成） | 否 |
| `eval/corpus/` | 业务层制度语料（4 份） | 是 |

重建语料时**直接删 `index.sqlite`** 比逐文档清理快得多，也避免与并发上传竞争写锁。

---

## 10. 提交前自检

- [ ] `uv run pytest tests/ -q` 全绿
- [ ] `cd dashboard && npx tsc -b --force` 无错误
- [ ] `cd dashboard && npx eslint .` 无 error（warning 可接受）
- [ ] 新增/移动文件后，`README.md` 的目录树与实际一致
- [ ] 新增依赖确有必要且已被 import
- [ ] 没有把 `.env`、`data/`、公开集语料带进提交
- [ ] 改了权限或检索逻辑，补了对应回归用例
