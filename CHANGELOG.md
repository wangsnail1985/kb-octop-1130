# 更新记录

本文件记录 kb-octop-1130 的版本变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

## [0.2.1] - 2026-12-01

### 变更
- **页面标题与副标题**：中文主标题调整为「校级知识库」，副标题调整为「智慧校园数据底座」（同步更新英文文案与浏览器标签标题）。

### 新增
- **智慧校园 Mock 数据集与导入脚本**（`mock/campus_mock.json`、`scripts/seed_mock.py`）：
  - 1 个系统管理员：`admin`（`system_admin`）
  - 5 所学校（`school01`~`school05`），对应学校管理员 `sadmin01`~`sadmin05`（`company_admin`）
  - 每校 5 个部门（共 25 个部门），部门管理员显示名 `padmin01`~`padmin05`（全局唯一登录账号 `s01_padmin01`~`s05_padmin05`，`dept_admin`）
  - 每部门 5 个知识库：`kb01`~`kb05`（共 125 个部门级知识库，`scope=department`）
  - 支持幂等导入（`uv run python scripts/seed_mock.py`）与清空重建（`--reset`，保留模型配置）。

## [0.2.0] - 2026-12-01

### 新增
- **模型配置改由 `.env` 环境变量驱动**（新模块 `kb/model_config.py`）：
  - 核心配置：`KB_MODEL_PROVIDER` / `KB_MODEL_BASE_URL` / `KB_MODEL_API_KEY` / `KB_EMBEDDING_MODEL`，启动时自动同步到 Provider 与知识库设置并启用功能；
  - 可选能力模型：`KB_OCR_MODEL` / `KB_RERANK_MODEL` / `KB_GRAPH_MODEL` / `KB_PAGEINDEX_LLM_MODEL`（各自支持 `KB_<ROLE>_BASE_URL` / `KB_<ROLE>_API_KEY` 指向不同服务商）；
  - API Key 只保留在环境变量 / `.env` 中，数据库 `model_providers.api_key` 不再存储明文，仅记录 `extra_json.api_key_env` 变量名，`ProviderRepo` 读取时动态解析；
  - 新增 `.env.example` 配置模板，支持 `KB_ENV_FILE` 自定义路径（pytest 下自动忽略本地 `.env`）。

### 修复
- **非系统管理员创建知识库后无法上传文档**：`/api/auth/me` 此前缺少 `id` 字段，前端所有者判断 `base.owner_user_id === user.id` 恒为假，导致建库人自己被视为只读；现后端补充返回 `id`，前端做 `id ?? user_id` 兜底映射；
- **Rerank / 知识图谱 / 高级检索模型就绪判定失效**：`rerank.py` / `graph_extract.py` / `page_index.py` 按整型 `int(provider_id)` 查询字符串 ID 的 Provider，恒为未就绪；统一改为字符串查询。

### 测试
- 新增 `tests/test_model_config.py`：`.env` 解析与加载优先级、仅凭环境变量自动启用知识库（五类能力全部就绪）、密钥不落库校验、`/api/auth/me` 的 `id` 与 `user_id` 一致性；全量 30 个用例通过。

## [0.1.0] - 初始版本

- 从 Octop（`octop-qingshan-kb` 分支）抽取的独立多租户知识库服务：
  - 知识库管理（文件夹树 / 上传文档 / 在线编辑 / 分块查看 / 知识图谱 / basic-advanced 检索）；
  - 公司 / 部门两级组织隔离与四角色权限矩阵（system_admin / company_admin / dept_admin / dept_user）；
  - MCP 检索接口（`POST /mcp/knowledge`，Streamable HTTP + API Key 鉴权）；
  - OIDC 外部身份对接与开发登录；OpenAI 兼容远程模型 Provider。
