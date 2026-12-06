# school-kb · 校级知识库（智慧校园数据底座）

面向智慧校园场景的**多租户独立知识库服务**：以「学校（school）— 部门（department）」
两级组织为隔离单元，提供知识库管理、文档索引与混合检索，并通过 MCP 标准接口
向外部智能体平台输出检索工具。

- **网页端（SPA）**：校管理员、部门管理员、部门用户；
- **MCP 端点**：智能体平台 / 自研 Agent 以 API Key 调用；
- **无注册无密码**：身份由外部系统（OIDC）签发，本地仅保存镜像。

---

## 快速开始

```bash
# 后端（uv 方式；或 pip install -e .）
uv venv && uv pip install -e .

# 前端（产物输出 dashboard/dist，由后端静态挂载）
cd dashboard && npm install && npm run build && cd ..

# 配置模型（复制模板为 .env 并填写，详见 docs/guides/使用说明.md 第 4 节）
cp .env.example .env

# 启动（自动加载 .env；默认 SQLite ./data/kb.db，端口 8100）
uv run school-kb
```

- 访问 `http://127.0.0.1:8100`，健康检查 `GET /api/health`；
- 登录：未配置 OIDC 时走 `/login` 开发登录；配置 OIDC 后开发登录自动关闭；
- **测试账号**：见 [`mock/README.md`](mock/README.md)（含 56 个校园 Mock 账号与登录对照表）。

```bash
# 导入校园 Mock 数据（幂等；--reset 先清空用户与知识库）
uv run python scripts/seed_mock.py --reset

# 测试（81 用例，无需网络）
uv run pytest tests/
cd dashboard && npx tsc -b
```

---

## 目录结构

```
kb/                          后端包（Python 3.12+ / FastAPI）
├── app.py                   应用工厂：路由挂载、CORS、静态资源、/api/health
├── launch.py                入口（school-kb 命令 → uvicorn）
├── config.py                环境变量/.env → AppConfig
├── model_config.py          .env 模型配置 → Provider/设置同步（密钥不落库）
├── errors.py / i18n.py      统一错误码与双语错误文案
├── api/
│   ├── routers/
│   │   ├── auth.py          dev-login / OIDC 回调 / 会话 / me
│   │   ├── org.py           学校/部门选择器列表
│   │   ├── apikeys.py       MCP API Key 签发/列表/吊销（系统管理员）
│   │   ├── settings.py      模型与能力开关设置
│   │   ├── mcp.py           /mcp/knowledge Streamable HTTP（JSON-RPC）
│   │   └── knowledge_bases/ 知识库主 API（按职责拆分）
│   │       ├── capability.py 实例级能力与模型选项
│   │       ├── bases.py      知识库 CRUD 与头像
│   │       ├── documents.py  上传/浏览/编辑/移动/重建索引
│   │       ├── graph.py      实体图谱查看/构建/清除
│   │       ├── schemas.py    请求/响应模型
│   │       └── support.py    载荷构造、错误映射、作用域规则
│   ├── common/              上传限额、Content-Disposition
├── auth/                    identity / oidc / session / scope / deps
├── db/                      pool / migrate / migrations / repos / file_store
├── knowledge/               检索核心
│   ├── service.py           业务服务层（权限门禁 + 上限校验）
│   ├── retrieval/           召回 → 融合 → 重排 → 引用
│   │   ├── retrieve.py      编排入口（四阶段混合）
│   │   ├── backend.py       存储后端选择（SQLite sidecar / pgvector）
│   │   ├── vector_index.py  SQLite sidecar 向量索引
│   │   ├── pg_vector_index.py pgvector 后端
│   │   ├── page_index.py    PageIndex 树检索（advanced）
│   │   ├── tree.py          标题层级树构建
│   │   ├── fuse.py          RRF 融合
│   │   ├── rerank.py        重排（双路由形态自适应）
│   │   ├── embed.py         远程向量（退避重试）
│   │   ├── lexicon.py       词法精确匹配
│   │   ├── gate.py          能力闸门
│   │   ├── params.py        实例级索引/检索参数
│   │   ├── citations.py     引用标注协议
│   │   └── factroute.py     事实型查询路由
│   ├── ingest/              解析 → 分块 → 索引任务
│   │   ├── jobs.py          异步索引任务（启动续跑 pending）
│   │   ├── parse.py         多格式解析（pypdf/docx/openpyxl/firecrawl）
│   │   ├── chunk.py         分块
│   │   └── ocr.py           OCR（可开关，降级不阻断）
│   ├── storage/             文档原文落盘
│   │   ├── blobs.py         本地目录 / PostgreSQL 文件表
│   │   ├── files.py         文件系统布局
│   │   └── relpath.py       相对路径
│   ├── graph/               知识图谱
│   │   ├── graph.py         建图与检索期一跳扩展
│   │   ├── graph_extract.py 实体关系抽取
│   │   └── graph_store.py   实体/关系存储
│   ├── mcp/                 MCP 网关
│   │   ├── gateway.py       JSON-RPC 方法分发
│   │   └── tools.py         工具描述与目录
│   └── evaluation/          metrics.py（纯函数，recall@k / MRR / anchor / 拒答）
├── providers/               OpenAI 兼容客户端（嵌入/chat/rerank）
└── utils/                   ulid、头像存储、locale 等

dashboard/src                前端源码（Vite + React 18 + TS + antd 5）
├── main.tsx / App.tsx       入口与路由（/login、/knowledge-bases）
├── api/modules/             仅保留 auth / knowledgeBases / org / settings / textAssist
├── api/request.ts           统一 fetch（JWT bearer、401 事件）
├── pages/KnowledgeBases/    知识库主页面
│   ├── index.tsx            页面主体（状态与 JSX）
│   ├── FeatureSettingsDrawer.tsx 实例级能力设置抽屉
│   ├── baseHelpers.tsx      纯函数助手（权限、文件名、图标）
│   ├── KnowledgeGraphModal.tsx / TextDocumentEditorModal.tsx
│   └── knowledgeFolder.ts / knowledgeIcons.ts / mdOutline.ts / …
├── components/              头像选择器、文档预览、Markdown、空状态等
├── hooks/ utils/            8 个 hooks 与精简后的工具集
└── locales/ zh/en           i18n 文案包（各 448 键）

mock/                       校园 Mock 数据集 + 测试账号说明
scripts/                    seed_mock / seed_eval_corpus / eval_retrieval / convert_t2ranking
tests/                      pytest 81 用例
eval/                       评测用例与语料（业务层 30 条 + 公开集 100 条）
docs/                       全部说明文档
else/                       暂存区：暂时无法归类的文件
```

---

## 文档索引

| 文档 | 内容 |
|---|---|
| [`docs/guides/使用说明.md`](docs/guides/使用说明.md) | 快速开始、角色与权限、模型配置、MCP 接入、Mock 数据、检索评测 |
| [`docs/architecture/代码结构说明.md`](docs/architecture/代码结构说明.md) | 模块划分、数据模型、关键流程、待完善项 |
| [`docs/architecture/校级知识库优化报告.md`](docs/architecture/校级知识库优化报告.md) | **性能实测与优化方案**（含真实索引基准、堵点排序、P0–P2 路线） |
| [`docs/需求文档.md`](docs/需求文档.md) | 功能/非功能需求与未完成部分 |
| [`docs/evaluation/README.md`](docs/evaluation/README.md) | 两层评测体系与公开集接入方式 |
| [`docs/evaluation/BASELINE.md`](docs/evaluation/BASELINE.md) | 业务层基线（修复前后对比 + 泛化验证） |
| [`docs/evaluation/T2RANKING_REPORT.md`](docs/evaluation/T2RANKING_REPORT.md) | 公开集报告（分层结果、失败分析） |
| [`mock/README.md`](mock/README.md) | **测试账号与登录对照表** |
| [`docs/history/整理报告-school-kb-1206.md`](docs/history/整理报告-school-kb-1206.md) | **整理/清理/瘦身报告**（前后对比、AI 可维护性、验证步骤） |
| [`docs/history/修改记录.md`](docs/history/修改记录.md) | 全部版本变更 |
| [`else/README.md`](else/README.md) | 暂存区约定 |

---

## 角色与权限速查

| 角色 | 标识 | 可见范围 | 可建库 |
|---|---|---|---|
| 系统管理员 | `system_admin` | 全部知识库 | 任意 |
| 学校管理员 | `school_admin` | 本校校级库读写 + 本校部门库只读 | 校级公共库 |
| 部门管理员 | `dept_admin` | 本部门库读写 + 校级库只读 | 部门库 |
| 部门用户 | `dept_user` | 本部门库 + 校级库（只读） | 不可 |

---

## 给 AI 维护者的说明

见 [`AGENTS.md`](AGENTS.md)：模块边界、不可改动的兼容约定、验证命令与提交前检查清单。
