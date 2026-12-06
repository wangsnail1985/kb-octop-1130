# 整理 / 清理 / 瘦身报告 — school-kb-1206

> 分支：`school-kb-1206`　提交：`61c20df`　版本：`202.4.2`
> 范围：只做结构与清理，**不改功能、不改对外接口**（HTTP 路由表逐条比对一致）。

---

## 1. 结论

| 问题 | 结论 |
|---|---|
| 分支建了吗 | 已建并推送到 GitHub：`origin/school-kb-1206` |
| 是整理后的代码吗 | 是。后端按职责分 6 个子包，路由拆包，前端大页面拆分 |
| 有报告吗 | 本文件 + `docs/history/修改记录.md` 的 202.4.2 条目 |
| 方便 AI 读取 / 维护吗 | 是。新增 `AGENTS.md`（协作契约）与根 `README.md`（30 秒定位） |
| 文件结构清晰吗 | 是。每个目录一条职责，无平铺大杂烩，无无主文件 |

---

## 2. 前后对比（量化）

### 2.1 体积

| 指标 | 整理前 | 整理后 | 变化 |
|---|---:|---:|---|
| 前端生产产物 `dashboard/dist` | ≈36 MB | **11 MB** | **-69%** |
| └ 其中无引用的 Monaco 资产 | 25 MB（实测 `dist/monaco`） | 0 | 全部移除 |
| `package-lock.json` | 576 KB | 326 KB | **-43%** |
| 前端依赖总数（运行 + 开发） | 63 | **37** | **-26** |
| Git 跟踪文件数 | 240 | 254 | +14（拆分产生） |
| 净代码行数（diff） | — | — | **-5,640 行** |

> 文件数略增是拆包的必然结果（1 个 1376 行文件 → 6 个职责单一的文件），
> 换来的是每个文件都能一次读完。

### 2.2 单体文件拆分

| 文件 | 整理前 | 整理后 |
|---|---:|---|
| `kb/api/routers/knowledge_bases.py` | 1376 行 / 47 KB（1 个文件） | 6 个文件，最大 412 行 |
| `dashboard/src/pages/KnowledgeBases/index.tsx` | 4483 行 | 3459 行 + `baseHelpers.tsx`(130) + `FeatureSettingsDrawer.tsx`(923) |

### 2.3 后端模块重组

`kb/knowledge/` 从 28 个平铺模块变为「6 个子包 + 2 个顶层文件」：

| 子包 | 行数 | 职责 |
|---|---:|---|
| `retrieval/` | 2481 | 召回 → 融合 → 重排 → 引用（14 个模块） |
| `ingest/` | 1356 | 解析 → 分块 → 索引任务（4 个） |
| `graph/` | 1247 | 图谱抽取、存储、一跳扩展（3 个） |
| `storage/` | 196 | 原文落盘与相对路径（3 个） |
| `mcp/` | 211 | MCP 网关与工具描述（2 个） |
| `evaluation/` | 181 | 评测指标（纯函数） |
| 顶层 | — | `service.py`（业务服务层）、`__init__.py` |

三个模块按用途更名：`index.py`→`vector_index.py`、`pg_index.py`→`pg_vector_index.py`、
`plane.py`→`backend.py`。

---

## 3. 具体清理了什么

### 3.1 删除的死代码（经引用分析确认无调用方）

| 文件 | 为什么是死的 |
|---|---|
| `kb/knowledge/default_open.py` | 唯一函数 `merge_knowledge_base_ids` 全仓库无调用方 |
| `dashboard/scripts/gen-asset-index.mjs` | 依赖 `public/assets/` 目录，该目录不存在 |
| `dashboard/vite/monaco.ts` | 产 25 MB Monaco 资产，但前端无任何代码引用 `/monaco/vs` |
| `dashboard/vitest.config.ts` | 引用不存在的 `src/test/setup.ts` 与 `src/pages/Agent/Memory/**`；仓库无任何前端测试 |
| `src/`（空目录） | 没有任何文件 |

**额外发现并删除**：拆包后旧的 `kb/api/routers/knowledge_bases.py`（47 KB）
仍留在磁盘上，与新的同名包并存。Python 优先加载目录，所以测试一直能过——
这正是 AI 维护最容易踩的陷阱，已一并删除。

### 3.2 移除的 26 个前端依赖

**运行时（16）**：`@ant-design/icons`、`@mermaid-js/parser`、`@monaco-editor/react`、
`@xterm/xterm`、`@xterm/addon-fit`、`@xterm/addon-web-links`、`ahooks`、
`antd-style`、`build`、`dayjs`、`monaco-editor`、`motion`、`qrcode.react`、
`react-json-view-lite`、`react-virtuoso`、`recharts`

**开发（10）**：`vite-plugin-pwa`（未注册）、`vitest`、`@vitest/coverage-v8`、
`jsdom`、`@testing-library/react`、`@testing-library/jest-dom`、
`@testing-library/user-event`（以上测试栈无测试可跑）、`pngjs`、`@types/pngjs`、
`@types/i18next`（i18next 自带类型）

### 3.3 顺带修掉的真实缺陷

- **`tsconfig.app.json` 的 `lib` 是 `ES2020`**，但 `knowledgePath.ts` 用了
  `String.replaceAll`（ES2021）。`npx tsc -b --force` 之前其实是**失败**的，
  被增量缓存掩盖；现已改为 `ES2021`。
- `vite.config.ts` 里指向已删依赖的 `manualChunks` 规则、`optimizeDeps`
  与 xterm 规避注释同步清除。

---

## 4. Mock 数据：补齐了文档声称却不存在的账号

原文档（`使用说明` 第 8 章）写有 `s01_user01` 部门只读用户，但
`campus_mock.json` 里**只有三类管理员，没有任何 `dept_user`** ——
也就是说"只读权限"这条分支从未被真实账号覆盖过。

- 补齐 **25 个只读账号** `s01_user01`~`s05_user05`（用户 31 → **56**）；
- 每个部门的汇总条目新增 `readonly_sub` / `readonly_name`，便于程序化读取；
- 实测可见性：`admin` 125 / `sadmin01` 25 / `s01_padmin01` 5 /
  `s01_user01` 5 / `sadmin02` 25（跨校隔离）；`dept_user` 建库被拒、上传被拒。

测试账号的使用方法见 **[`mock/README.md`](../../mock/README.md)**：
56 个账号的登录对照表、部门 ID 速查、预期可见性矩阵、
不打开浏览器也能验证的 curl 步骤。

---

## 5. 为 AI 读取与维护做了什么

| 措施 | 文件 | 解决什么问题 |
|---|---|---|
| **协作契约** | `AGENTS.md` | 30 秒定位表：改什么去哪；模块边界；不可改的兼容约定；验证命令；提交前自检清单 |
| **总入口** | `README.md` | 项目定位、快速开始、完整目录树、文档索引、角色速查 |
| **职责单一的文件** | 各子包 | 最大文件 412 行，都能一次读完；文件名即职责 |
| **暂存区** | `else/README.md` | 无法归类的文件有明确去处与登记格式，避免"无主文件" |
| **文档归位** | `docs/{guides,architecture,evaluation,history}/` | 不再散落在仓库根 |
| **兼容约定集中记录** | `AGENTS.md` 第 3 节 | 明确哪些 `company`/`octop` 字样是**必须保留**的（改了会破坏已部署数据） |
| **注释规矩** | `AGENTS.md` 第 7 节 | 只写约束不写废话；中文业务注释 + 英文 docstring 的现状风格 |

### 5.1 现在的目录骨架

```
README.md            ← 人 / AI 的第一入口
AGENTS.md            ← AI 维护者的协作契约
kb/                  ← 后端（api / auth / db / knowledge{6 子包} / providers / utils）
dashboard/src/       ← 前端（pages / components / hooks / utils / api）
mock/                ← Mock 数据 + 账号手册
scripts/             ← 4 个一次性/运维脚本
tests/               ← 81 个 pytest 用例
eval/                ← 评测数据
docs/                ← 全部文档
else/                ← 暂存区
```

---

## 6. 如何验证这份整理

```bash
# 1) 分支与提交
git log --oneline -1          # 61c20df refactor(school-kb-202.4.2): 整理瘦身…
git branch -vv                # school-kb-1206 [origin/school-kb-1206]

# 2) 后端：81 用例，无需网络
uv run pytest tests/ -q

# 3) 前端类型检查 + lint + 构建
cd dashboard && npx tsc -b --force && npx eslint . && npm run build

# 4) 路由表未变（32 条，与 main 逐条一致）
uv run python -c "
from kb.app import create_app
from fastapi.routing import APIRoute
def walk(routes, prefix=''):
    for r in routes:
        if isinstance(r, APIRoute): yield prefix + r.path, tuple(sorted(r.methods))
        else:
            ic, orig = getattr(r,'include_context',None), getattr(r,'original_router',None)
            if ic is not None and orig is not None: yield from walk(orig.routes, prefix + (ic.prefix or ''))
app=create_app()
print(len([1 for p,m in walk(app.routes) if p.startswith('/api/knowledge-bases')]), 'kb routes')
"

# 5) 死代码确已删除
ls kb/knowledge/*.py          # 只剩 __init__.py 与 service.py
```

已验证结果：`81 passed`；`tsc -b` 无错误；`eslint` 0 error；`npm run build` 通过；
浏览器实测登录、列表/卡片视图、知识库详情、文档列表、设置抽屉、图谱入口均正常。

---

## 7. 刻意没做的事（以及原因）

| 项 | 原因 |
|---|---|
| 不升级任何依赖版本 | 整理不该掺入行为变化；升级另行评估 |
| 不改错误码的 HTTP 状态 | 例如 `dept_user` 上传返回 400 + `KNOWLEDGE_FORBIDDEN`（而非 403），改状态码可能影响前端分支判断，属于行为变更 |
| 不动 `001–005` 迁移文件与 `octop_knowledge` schema 名 | 已部署库的兼容约定，改了会破坏存量数据（详见 `AGENTS.md` 第 3 节） |
| 不引入 ESLint 自动修 | 已有 4 个 `exhaustive-deps` warning 是历史写法，强行修改可能改变 effect 时序 |
| 不删除 `eval/t2ranking.jsonl` | 用例文件小且是复现公开集结果所必需；占体积的是已被 `.gitignore` 排除的语料 |
| 不合并 `knowledge/service.py` | 它是跨子包的业务编排层，放在顶层才不会制造循环依赖 |

---

## 8. 仍然占体积的部分（不在本次范围）

| 路径 | 大小 | 说明 |
|---|---:|---|
| `data/` | ~273 MB | 运行时数据库、文档原文、索引 sidecar；**已 gitignore，不入库** |
| `data/t2ranking/` | 159 MB | 公开集原始下载，可直接删除，需要时脚本重新生成 |
| `data/knowledge/` | 110 MB | 各库的分块索引；删 `index.sqlite` 即可重建 |
| `.venv/` | — | 虚拟环境，本地产物 |

也就是说：**仓库代码本身已经从 240 个文件 / 净 -5640 行瘦下来**，
真正占盘的是本地运行数据，它们不在 Git 里，删掉不影响仓库。
