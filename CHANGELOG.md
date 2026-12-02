# 更新记录

本文件记录 kb-octop-1130 的版本变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

## [0.2.3] - 2026-12-02

### 变更
- **知识库列表折叠改版**（`dashboard/src/pages/KnowledgeBases/index.tsx`、`index.module.less`）：
  - 参照 Octop 导航栏折叠按钮（navFold）新增折叠开关，固定在详情工具栏 kb01 路径左侧：展开时为 `«`，收起时同位置变 `»`；
  - 按钮样式为无边框 28×28 圆角浅底（ghost），静止无阴影，悬浮/按下才显示阴影，深浅主题均随主题变量自适应；
  - 左侧列表头部的「创建 / 刷新」按钮改为同款 ghost 样式（无边框 28×28、16px 图标），刷新中图标自动旋转；
  - 折叠状态仍持久化到 localStorage（`octop:knowledge-bases:list-collapsed`）。
- **移除侧栏拖拽调宽与分隔线边缘折叠按钮**：删除 `useHorizontalResize` 侧栏调用、resizeHandle、splitDivider 及相关样式，侧栏宽度固定 280px；改为在侧栏与详情区之间保留 1px 分隔线（`border-right`，收起侧栏时不渲染）。
- **页面布局调整**（`dashboard/src/layouts/PageShell.tsx`）：
  - 页头加高：垂直内边距 14px → 20px（高度 60px → 72px）；
  - 内容区与页头完全贴合，并去掉左/右/下页边距（fill 内边距归零），内容卡铺满页头以下整个视口区域；
  - 顶部图标（折叠 / 创建 / 刷新 / 卡片列表切换）水平中心线对齐。
- **文档卡片信息精简**：meta 行改为「大小 · 创建时间」（使用 `created_at`，移除分块数与原修改时间行）。
- **上传说明移至文件区底部**：从顶部路径行移除，钉在文件面板底部并水平居中，长文案自动换行完整显示，不再截断靠左。
- **列表行「更多」菜单改为直接删除按钮**：`Dropdown + …` 换成垃圾桶图标按钮（悬浮变红），点击弹出删除确认；铅笔编辑按钮保留；顺带移除 `baseMenuItems` / `Dropdown` / `MenuProps` / `MoreHorizontal` 无用引用。
- **区域底色统一**：知识库列表与文件导航底色改用页头同款主题容器色（`var(--ant-color-bg-container)`），浅色主题下整体为白色、深浅模式自适应。

### 修复
- **删除确认弹窗与全局消息无法弹出**：应用从未挂载 antd `<App>` 上下文，`App.useApp()` 返回的 `modal` / `message` 为空；`App.tsx` 现以 `<AntdApp>` 包裹路由，`modal.confirm`、`message` 恢复可用。
- 移除路径导航前的路标（Signpost）图标及其样式。

## [0.2.2] - 2026-12-01

### 变更
- **知识库卡片精简与文件数展示**（`dashboard/src/pages/KnowledgeBases/index.tsx`、`index.module.less`）：
  - 移除卡片标题栏中的短 ID 复制按钮（`CopyableResourceId`）和原底部「X 个文档」标签；
  - 在卡片右下角与「创建者」同行位置以纯数字展示文件数量（悬停保留「X 个文件」提示）；
  - 修正「更多」（`...`）菜单按钮的权限判断为 `canManageKnowledgeBase`，对只读用户不再渲染空白下拉菜单。
- **头像选择器紧凑布局改版**（`dashboard/src/components/AvatarPicker/ResourceAvatarPicker.tsx`、`AvatarPicker.module.less`）：
  - 移除头像上传说明文案（`experts.avatarHint`）与顶部文字上传按钮；
  - 将自定义上传入口改为虚线圆角 `+` 图标按钮，放置在示例图标网格末尾（「文」字图标右侧），已上传时高亮为选中态并在预览下方提供紧凑「移除」按钮；
  - 整体重构为紧凑的左右两栏布局：左侧 60×60 结果预览槽（默认图标带柔和品牌淡底）加竖向分割线，右侧 2 行 × 7 列对称网格（13 个预设图标 + 1 个 `+` 按钮），窄屏自动回落为上下排列。
- **「谁可以使用」选项校园化文案**（`dashboard/src/pages/KnowledgeBases/index.tsx`、`zh.json`、`en.json`）：
  - 「所有人」改为「不限」（`Unlimited`），「管理层」改为「老师」（`Teachers`），「普通员工」改为「学生」（`Students`），同步补充 `fileCount` 及四档可见范围的中英文翻译键。

### 新增
- **智慧校园 Mock 数据使用说明文档**（`mock/README.md`，并在 `README.md` 补充引用）：包含数据集结构、导入/重置命令、5 校 25 部门账号速查表、开发登录页表单填写示例（含避免默认 `c_demo` 覆盖的注意事项）、各角色预期权限结果及 `curl` 校验示例。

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
