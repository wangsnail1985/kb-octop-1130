# kb-octop-1130 · 独立知识库服务

从 Octop(`octop-qingshan-kb` 分支)抽取的多租户知识库服务:保留原知识库页面与四阶段混合检索实现,新增公司/部门两级组织隔离与 MCP 检索接口。

## 功能

- **知识库**:创建/编辑/删除、文件夹树、上传文档(md/txt/pdf/office)、在线编辑、分块查看、预览/下载、知识图谱、basic/advanced 检索模式——UI 与实现方式与 Octop 原版一致;
- **组织隔离**:外部用户系统签发身份(系统管理员/公司管理员/部门管理员/部门用户),公司公共库全公司可见,部门库本部门可见,个人库可共享给同公司;
- **MCP 接口**:`POST /mcp/knowledge`(Streamable HTTP),`search_knowledge` 工具,API Key 鉴权,检索范围按 Key 绑定的公司/部门收窄;
- **模型服务**:OpenAI 兼容远程 Provider(嵌入/OCR/重排/图谱 LLM),无本地 ONNX。

## 快速开始

```bash
# 后端
uv venv && uv pip install -e .
# 前端(产物输出到 dashboard/dist,服务自动挂载)
cd dashboard && npm install && npm run build && cd ..

# 配置模型（复制模板为 .env 并填入 Key，启动后自动启用知识库，Key 不落库）
cp .env.example .env

# 启动（自动加载项目根目录 .env；默认 SQLite ./data/kb.db，端口 8100）
uv run kb-octop

# 导入校园 Mock 数据（1 系统管理员 / 5 所学校 / 25 部门 / 125 知识库，详见 mock/README.md）
uv run python scripts/seed_mock.py --reset
```

登录:未配置外部 OIDC 时,`/login` 提供**开发登录**(按外部系统契约填 sub/角色/公司/部门);配置后走 OIDC 授权码流程:

```bash
export KB_OIDC_ISSUER_URL=https://your-idp.example.com
export KB_OIDC_CLIENT_ID=...
export KB_OIDC_CLIENT_SECRET=...
# 可选:KB_OIDC_JWKS_URL、KB_OIDC_USERINFO_FALLBACK=1
```

身份 claim 契约(设计文档 §4.1):

```json
{
  "sub": "u_10086", "name": "张三", "role": "company_admin",
  "company_id": "c_01HXY", "company_name": "青山集团",
  "departments": [{"dept_id": "d_01HAB", "name": "技术部"}]
}
```

## MCP 接入(智能体平台)

1. 系统管理员登录 → 知识库设置抽屉 → 「MCP 接入」分区(或 `POST /api/mcp-api-keys`)签发 API Key,绑定 system/公司/部门;
2. 智能体平台以 Streamable HTTP 接入:

```
POST http://<host>:<port>/mcp/knowledge
Authorization: Bearer ok_xxx
```

工具:`search_knowledge(query, k=8)`——按 Key 绑定身份过滤可见知识库,返回带引用标注的检索片段。

## 角色矩阵

| 角色 | 公司公共库 | 部门库 | 个人库 | 可建库 |
|------|-----------|--------|--------|--------|
| system_admin | 全部 | 全部 | 全部 | 任意 |
| company_admin | 本公司读写 | 本公司只读 | 自己的 | 公司公共库 |
| dept_admin | 本公司读写 | 本部门读写 | 自己的 | 部门库 |
| dept_user | 本公司只读 | 本部门只读 | 自己的 | 个人库 |

## 测试

```bash
uv run pytest tests/          # 21 个用例:角色矩阵/上传索引检索/MCP 隔离与吊销/权限门禁
cd dashboard && npx tsc -b    # 前端类型检查
```

## 目录

```
kb/                    后端(FastAPI)
  knowledge/           检索核心(自 Octop 原样平移)
  auth/                OIDC 适配 / 会话 / Scope 解析
  api/routers/         knowledge-bases、mcp、auth、apikeys、settings
  db/                  连接池 / 迁移 / repos / file_store
  db/migrations/       001 知识库表(含组织范围) 002 API Key/模型 Provider/设置
dashboard/              前端(Vite + React,知识库页面自 Octop 平移)
scripts/seed_provider.py  从 Octop 实例库种子模型配置
tests/                  pytest(内存 SQLite + 假嵌入,无需网络)
```

## 配置项

| 环境变量 | 默认 | 说明 |
|----------|------|------|
| `KB_DATA_DIR` | `./data` | 数据目录(SQLite、文档原文、头像) |
| `KB_DB_PATH` | `kb.db`(相对 data) | SQLite 路径 |
| `KB_DATABASE_URL` | — | PostgreSQL 连接串(设置后启用 PG) |
| `KB_HOST` / `KB_PORT` | `127.0.0.1` / `8100` | 监听地址 |
| `KB_SECRET_KEY` | 派生值 | 会话 JWT 签名密钥(生产必设) |
| `KB_OIDC_*` | — | 外部用户系统 OIDC 配置 |
| `KB_DEFAULT_TIMEZONE` | `Asia/Shanghai` | 展示时区 |
| `KB_ENV_FILE` | `./.env` | 自定义 `.env` 路径（设为空串可禁用自动加载） |
| `KB_MODEL_PROVIDER` | `env` | 模型服务商名称 |
| `KB_MODEL_BASE_URL` | — | OpenAI 兼容模型接口地址 |
| `KB_MODEL_API_KEY` | — | 模型 API Key（仅保留在环境变量/`.env`，不存入数据库） |
| `KB_EMBEDDING_MODEL` | — | 远程向量模型 ID（与上两项配齐后自动启用知识库） |
| `KB_OCR_MODEL` / `KB_RERANK_MODEL` / `KB_GRAPH_MODEL` / `KB_PAGEINDEX_LLM_MODEL` | — | 可选扩展模型（各自支持 `KB_<ROLE>_BASE_URL` / `KB_<ROLE>_API_KEY` 覆盖） |

## 与设计文档的偏差

- `users` 表是**外部身份的本地镜像**(登录时 upsert,无密码/注册),换取平移代码零改动;
- `list_visible` 的部门过滤 SQL 当前为 SQLite 方言(`json_each`),PostgreSQL 部署需换成 `json_array_elements_text`(结构相同);
- 设置抽屉的「MCP 接入」分区 UI 由 API(`/api/mcp-api-keys`)先行支持,抽屉入口在后续小版本接入。
