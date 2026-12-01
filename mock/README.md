# 智慧校园 Mock 数据集使用说明

本目录提供一套可复现的多租户智慧校园测试数据，用于在本地快速验证校级知识库的组织隔离、角色权限、界面展示与检索流程。

- **数据文件**：`mock/campus_mock.json`
- **导入脚本**：`scripts/seed_mock.py`

## 1. 数据集结构

| 维度 | 数量 | 说明 |
|------|------|------|
| 系统管理员 | 1 | `admin`（`system_admin`），可查看并管理全部 5 所学校共 125 个知识库 |
| 学校（公司） | 5 | `school01`～`school05`（第一实验学校～第五实验学校），每校 1 位校管理员 `sadmin01`～`sadmin05`（`company_admin`） |
| 部门 | 25 | 每校固定 5 个部门：`dept01` 教务处、`dept02` 德育处、`dept03` 信息中心、`dept04` 科研处、`dept05` 总务处 |
| 部门管理员 | 25 | 全局唯一登录账号 `s01_padmin01`～`s05_padmin05`（`dept_admin`），显示名 `padmin01`～`padmin05` |
| 知识库 | 125 | 每部门 5 个部门级知识库 `kb01`～`kb05`（`scope = department`，图标轮换 `book-open` / `graduation-cap` / `database` / `folder-kanban` / `file-text`） |

> 总计 **31 个用户**、**125 个知识库**。由于 `users.sub` 全局唯一，不同学校的部门管理员使用 `sXX_` 前缀区分（例如第二实验学校信息中心管理员为 `s02_padmin03`）。

## 2. 导入与重置命令

在项目根目录（`kb-octop-1130`）执行以下任一命令。

### 幂等导入（保留已有数据，跳过已存在项）

```bash
# 使用 uv
uv run python scripts/seed_mock.py

# 或直接使用本地虚拟环境（Windows Git Bash）
.venv/Scripts/python.exe scripts/seed_mock.py
```

### 清空并重置为干净的校园 Mock 数据（推荐测试前执行）

```bash
# 使用 uv
uv run python scripts/seed_mock.py --reset

# 或直接使用本地虚拟环境（Windows Git Bash）
.venv/Scripts/python.exe scripts/seed_mock.py --reset
```

`--reset` 会清空 `users`、`knowledge_bases`、`knowledge_documents`、`knowledge_base_members` 四张业务表后重新写入 31 个用户和 125 个知识库，**保留模型 Provider 与系统设置**。执行成功后终端输出：

```text
seeded mock data: users=31 kbs_created=125 kbs_skipped=0 kbs_total=125
```

### 重新生成标准 JSON 文件

```bash
uv run python scripts/seed_mock.py --write-json
```

## 3. 学校与账号速查

### 学校与校管理员

| `company_id` | 学校名称 (`company_name`) | 校管理员 `sub` | 角色 (`role`) |
|---|---|---|---|
| `school01` | 第一实验学校 | `sadmin01` | `company_admin` |
| `school02` | 第二实验学校 | `sadmin02` | `company_admin` |
| `school03` | 第三实验学校 | `sadmin03` | `company_admin` |
| `school04` | 第四实验学校 | `sadmin04` | `company_admin` |
| `school05` | 第五实验学校 | `sadmin05` | `company_admin` |

### 部门编码与部门管理员命名规则（以 `school01` 为例）

| 部门编码 (`dept_id`) | 部门名称 | 部门管理员 `sub` | 显示姓名 (`name`) | 所属知识库 |
|---|---|---|---|---|
| `school01_dept01` | 教务处 | `s01_padmin01` | `padmin01` | `kb01`～`kb05` |
| `school01_dept02` | 德育处 | `s01_padmin02` | `padmin02` | `kb01`～`kb05` |
| `school01_dept03` | 信息中心 | `s01_padmin03` | `padmin03` | `kb01`～`kb05` |
| `school01_dept04` | 科研处 | `s01_padmin04` | `padmin04` | `kb01`～`kb05` |
| `school01_dept05` | 总务处 | `s01_padmin05` | `padmin05` | `kb01`～`kb05` |

其他学校按同样规则替换编号，例如第三实验学校科研处为 `school03_dept04`、管理员 `s03_padmin04`。

## 4. 开发登录（`/login`）填写指南

> **重要提醒**：开发登录（`POST /api/auth/dev-login`）模拟外部身份系统签发声明，提交时会用表单中的 `role`、`company_id`、`company_name`、`departments` **覆盖更新**本地 `users` 镜像表。
>
> 登录页默认预填了 `company_id = c_demo`、`company_name = 演示公司`。登录 Mock 账号时**务必按下方对照修改为对应的学校与部门**；若不修改直接提交，会把该账号的所属学校覆盖为 `c_demo`，导致登录后看不到对应学校的知识库（若误操作，用正确参数重新登录或重新运行 `--reset` 即可恢复）。

### 场景 A：系统管理员（查看并管理全部 125 个知识库）

- **用户 ID (sub)**：`admin`
- **姓名**：`admin`
- **角色**：系统管理员（`system_admin`）
- **公司 ID**：留空
- **公司名称**：留空
- **部门(JSON 数组)**：留空

### 场景 B：学校管理员（查看本校 5 个部门共 25 个知识库）

以第一实验学校为例：

- **用户 ID (sub)**：`sadmin01`
- **姓名**：`sadmin01`
- **角色**：公司管理员（`company_admin`）
- **公司 ID**：`school01`
- **公司名称**：`第一实验学校`
- **部门(JSON 数组)**：留空

### 场景 C：部门管理员（读写本部门 5 个知识库）

以第一实验学校教务处为例：

- **用户 ID (sub)**：`s01_padmin01`
- **姓名**：`padmin01`
- **角色**：部门管理员（`dept_admin`）
- **公司 ID**：`school01`
- **公司名称**：`第一实验学校`
- **部门(JSON 数组)**：

```json
[{"dept_id":"school01_dept01","name":"教务处","company_id":"school01","company_name":"第一实验学校"}]
```

### 场景 D：部门普通用户（测试只读视角，可临时新建任意 `sub`）

- **用户 ID (sub)**：`s01_user01`
- **姓名**：`张老师`
- **角色**：部门用户（`dept_user`）
- **公司 ID**：`school01`
- **公司名称**：`第一实验学校`
- **部门(JSON 数组)**：

```json
[{"dept_id":"school01_dept01","name":"教务处","company_id":"school01","company_name":"第一实验学校"}]
```

## 5. 各角色预期测试结果

| 登录账号 | 预期可见知识库数 | 可新建知识库范围 | 对部门知识库卡片权限 |
|---|---:|---|---|
| `admin` | 125（全校） | 任意 | 可编辑、可删除、可上传文档 |
| `sadmin01` | 25（本校 5 部门） | 公司公共库 | 对部门库只读（卡片无编辑/更多按钮），对自建公司库可读写 |
| `s01_padmin01` | 5（本部门） | 部门库 | 可编辑、可删除、可上传文档 |
| `s01_user01` | 5（本部门） | 不可建库（纯只读） | 只读查看与检索 |

## 6. 快速接口校验

确认本地服务运行后，可用 `curl` 快速校验 Mock 数据与权限过滤是否正常：

```bash
# 1. 健康检查（应看到 users_loaded: 31）
curl -s http://127.0.0.1:8100/api/health

# 2. 用 sadmin01 换取会话 Token
TOKEN=$(curl -s -X POST http://127.0.0.1:8100/api/auth/dev-login \
  -H "Content-Type: application/json" \
  -d '{"sub":"sadmin01","name":"sadmin01","role":"company_admin","company_id":"school01","company_name":"第一实验学校","departments":[]}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['token'])")

# 3. 查询可见知识库数量（sadmin01 应返回 25 个）
curl -s http://127.0.0.1:8100/api/knowledge-bases \
  -H "Authorization: Bearer $TOKEN" \
  | python -c "import sys,json; print(len(json.load(sys.stdin)))"
```
