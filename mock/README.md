# 校园 Mock 数据集与测试账号

`campus_mock.json` 是**可复现的校园组织结构**，用于验证多租户隔离、角色权限与
检索链路是否正常。它由 `scripts/seed_mock.py` 生成（同一份 Python 定义既写 JSON
也写数据库，两侧永不漂移）。

---

## 1. 数据规模

| 维度 | 数量 |
|---|---:|
| 学校 | 5（`school01`~`school05`，第一~第五实验学校） |
| 每校部门 | 5（教务处 / 德育处 / 信息中心 / 科研处 / 总务处） |
| 部门总数 | 25 |
| 用户总数 | **56** = 1 系统管理员 + 5 校管理员 + 25 部门管理员 + 25 部门只读用户 |
| 知识库总数 | **125** = 25 部门 × 5 个部门库（`kb01`~`kb05`） |

每次运行都会打印并写入 `meta` 的统计值就是核对基准。

---

## 2. 导入与重建

```bash
# 幂等导入：已存在的用户/知识库跳过，不动模型配置
uv run python scripts/seed_mock.py

# 清空用户与知识库后重建（模型 Provider 与设置保留）
uv run python scripts/seed_mock.py --reset

# 只重新生成 JSON，不碰数据库
uv run python scripts/seed_mock.py --write-json

# Windows 未装 uv 时
.venv/Scripts/python.exe scripts/seed_mock.py --reset
```

`--reset` 会删除 `users` / `knowledge_bases` / `knowledge_documents` /
`knowledge_base_members` 四张表的**全部行**，不会删除 `model_providers` 与
`settings`，所以重置后不必重新配模型。

---

## 3. 账号命名规律

```
admin                        系统管理员（唯一，无学校归属）

sadmin01 .. sadmin05         学校管理员，对应 school01 .. school05
                             显示名 sadmin01 .. sadmin05，部门为空

s01_padmin01 .. s05_padmin05 部门管理员（25 个）
                             s<校号>_padmin<部门号>
                             显示名统一 padmin01 .. padmin05

s01_user01 .. s05_user05     部门只读用户（25 个）
                             s<校号>_user<部门号>
                             显示名统一 user01 .. user05
```

**为什么带 `sXX_` 前缀**：`users.sub` 全局唯一，而 5 所学校都有「padmin01」
这个显示名。前缀让登录账号全局唯一，同时保留可读的显示名。

---

## 4. 开发登录对照表（重要）

未配置 OIDC 时，访问 `/login` 使用开发登录。**开发登录会用表单值覆盖本地用户
的组织信息**，所以必须按下表填写——尤其「部门(JSON 数组)」这一栏。

> 注意：登录表单选择「部门管理员 / 部门用户」时会自动填入演示值
> `d_demo` / `school_demo`，**必须改掉**，否则该账号会落到一个不存在的部门，
> 看不到任何 Mock 知识库。

### 4.1 系统管理员

| 字段 | 值 |
|---|---|
| 用户 ID(sub) | `admin` |
| 姓名 | `admin` |
| 角色 | 系统管理员 |
| 学校 ID | *留空* |
| 学校名称 | *留空* |
| 部门(JSON 数组) | *留空* |

预期：可见 **125 + 自建** 个知识库，全部可编辑/删除/上传。

### 4.2 学校管理员（以 school01 为例）

| 字段 | 值 |
|---|---|
| 用户 ID(sub) | `sadmin01` |
| 姓名 | `sadmin01` |
| 角色 | 学校管理员 |
| 学校 ID | `school01` |
| 学校名称 | `第一实验学校` |
| 部门(JSON 数组) | *留空* |

预期：可见 **25** 个本校本部门库（只读），自建校级库可读写。
换成 `sadmin03` + `school03` + `第三实验学校` 即第三所学校。

### 4.3 部门管理员（以 school01 教务处为例）

| 字段 | 值 |
|---|---|
| 用户 ID(sub) | `s01_padmin01` |
| 姓名 | `padmin01` |
| 角色 | 部门管理员 |
| 学校 ID | `school01` |
| 学校名称 | `第一实验学校` |
| 部门(JSON 数组) | 见下方代码块 |

```json
[{"dept_id":"school01_dept01","name":"教务处","school_id":"school01","school_name":"第一实验学校"}]
```

预期：可见 **5** 个本部门库（`kb01`~`kb05`），全部可编辑/删除/上传。

### 4.4 部门只读用户（以 school01 教务处为例）

| 字段 | 值 |
|---|---|
| 用户 ID(sub) | `s01_user01` |
| 姓名 | `user01` |
| 角色 | 部门用户 |
| 学校 ID | `school01` |
| 学校名称 | `第一实验学校` |
| 部门(JSON 数组) | 与 4.3 相同（`school01_dept01`） |

预期：可见 **5** 个本部门库，**无**编辑/删除/上传按钮，不能建库。

---

## 5. 部门 ID 速查

换学校/部门只需替换编号，规则恒为 `school0N_dept0M`：

| 部门号 | 部门名 |
|---|---|
| `_dept01` | 教务处 |
| `_dept02` | 德育处 |
| `_dept03` | 信息中心 |
| `_dept04` | 科研处 |
| `_dept05` | 总务处 |

例：`school03_dept04` = 第三实验学校 · 科研处；对应管理员 `s03_padmin04`，
只读用户 `s03_user04`，学校名 `第三实验学校`。

完整映射也可直接从 JSON 读取：

```bash
python -c "
import json
d = json.load(open('mock/campus_mock.json', encoding='utf-8'))
for s in d['schools']:
    print(s['school_id'], s['name'], s['admin_sub'])
    for dept in s['departments']:
        print('  ', dept['dept_id'], dept['name'], dept['admin_sub'], dept['readonly_sub'])
"
```

---

## 6. 预期可见性矩阵（用于人工核对）

| 账号 | 角色 | 可见库数 | 卡片权限 |
|---|---|---:|---|
| `admin` | 系统管理员 | 125 | 编辑 / 删除 / 上传 |
| `sadmin01` | 学校管理员 | 25 | 部门库只读，自建校级库读写 |
| `s01_padmin01` | 部门管理员 | 5 | 编辑 / 删除 / 上传 |
| `s01_user01` | 部门用户 | 5 | 只读（无编辑/删除按钮） |
| `sadmin02` | 其他校管理员 | 25 | 看不到 school01 的任何库（跨校隔离） |

---

## 7. 不打开浏览器也能验证

```bash
# 1) 服务已启动（默认 8100）
curl -s http://127.0.0.1:8100/api/health
# 期望 users_loaded: 56

# 2) 取一个部门管理员的会话
TOKEN=$(curl -s -X POST http://127.0.0.1:8100/api/auth/dev-login \
  -H "Content-Type: application/json" \
  -d '{"sub":"s01_padmin01","name":"padmin01","role":"dept_admin",
       "school_id":"school01","school_name":"第一实验学校",
       "departments":[{"dept_id":"school01_dept01","name":"教务处",
                       "school_id":"school01","school_name":"第一实验学校"}]}' \
  | python -c "import sys,json;print(json.load(sys.stdin)['token'])")

# 3) 数一数可见知识库（期望 5）
curl -s http://127.0.0.1:8100/api/knowledge-bases \
  -H "Authorization: Bearer $TOKEN" \
  | python -c "import sys,json;print(len(json.load(sys.stdin)))"
```

> Windows / Git Bash 下用单行 `python -c` 时注意引号；中文内容建议直接写进
> 一个临时 JSON 文件再用 `--data @file.json` 提交，避免编码问题。

---

## 8. 知识库里有内容才有检索

Mock 数据只建**空知识库**（125 个空壳），不含文档。要测检索，需要往某个库上传
文档，或导入评测语料：

```bash
# 把 4 份制度样例导入 s01_padmin01 的「评测语料库」并等待索引完成
uv run python scripts/seed_eval_corpus.py --reset

# 再跑检索评测
uv run python scripts/eval_retrieval.py --k 8 --verbose
```

语料来源与两层评测说明见 [`../docs/evaluation/README.md`](../docs/evaluation/README.md)。

---

## 9. 修改 Mock 数据

**只改 `scripts/seed_mock.py` 里的常量，然后重新生成**，不要手改 JSON —— JSON
是产物，手改会在下次 `--write-json` 时被覆盖。

| 常量 | 作用 |
|---|---|
| `_SCHOOL_NAMES` | 5 所学校名称 |
| `_DEPT_NAMES` | 每校 5 个部门名称 |
| `_KB_ICONS` | 部门库头像图标轮换表 |

改完执行：

```bash
uv run python scripts/seed_mock.py --write-json   # 重新生成 JSON
uv run python scripts/seed_mock.py --reset        # 重建数据库
```

`tests/test_role_matrix.py` 与 `tests/test_cross_school_dept.py` 是权限回归网，
两者不依赖这份 JSON（它们用 conftest 里的独立小数据集），所以改 Mock 规模不会
拖垮测试。
