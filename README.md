# INNO-VERIFY

创新创业方案反向质询评估系统 —— 面向大学生参赛者的 Web MVP，属于 TRAE AI 全国大学生创造力大赛「学习科研」赛道个人作品。

> 当前为**阶段 2.2：AI 实际调用与反向质询**。已具备完整的假设拆解 + 四角色质询业务闭环，但尚未完成**真实外部 API 连通性验证**（需在 `backend/.env` 中配置 API Key 后手工触发）。

## 项目简介

INNO-VERIFY 帮助青年创业者对自己的创新方案做一次「反向的压力测试」：
- 输入你的产品假设、目标用户、竞争格局
- 系统像一个挑剔的评委，从需求真实性、证据充分性、风险暴露面三条线追问
- 最终得到一份可带走的质询报告，用于打磨方案或参赛答辩

## 技术栈

| 层级    | 技术                                          |
| ------- | --------------------------------------------- |
| 前端    | React 19 + TypeScript + Vite 8 + Tailwind 3   |
| 后端    | Python 3.12 + FastAPI + Pydantic + SQLAlchemy |
| 数据    | SQLite（文件式本地存储，固定在 `backend/data/inno_verify.db`） |
| 测试    | pytest + httpx（端到端走 TestClient，隔离内存 SQLite；所有外部 HTTP 调用用 MockTransport 拦截，**不消耗真实 API 余额**） |
| AI 服务 | DeepSeek 官方 API（OpenAI 兼容接口，当前版本 `deepseek-chat`） |

## 目录结构

```
INNO-VERIFY/
├── .gitignore
├── README.md
├── backend/
│   ├── .env.example            # API Key 配置模板（不含真实密钥）
│   ├── .env                    # 运行时配置（必须自己创建，被 .gitignore 忽略）
│   ├── requirements.txt
│   ├── run.py                  # python run.py 启动（自动 init_db）
│   ├── data/inno_verify.db     # SQLite 本地库（.gitignore 忽略）
│   ├── .venv/                  # 本地 venv（.gitignore 忽略）
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_projects_api.py     # 阶段 1：方案 CRUD（29 项）
│   │   ├── test_ai_connection.py    # 阶段 2.1：AI 连接测试（17 项）
│   │   └── test_challenges.py       # 阶段 2.2：Challenge 业务（12 项）
│   └── app/
│       ├── __init__.py
│       ├── config.py           # pydantic-settings + python-dotenv 配置
│       ├── db.py               # 引擎 / SessionLocal / Base / init_db
│       ├── models.py           # SQLAlchemy ORM（Project + Challenge）
│       ├── schemas.py          # Pydantic 契约（阶段 1 Project + 阶段 2.2 Challenge）
│       ├── crud.py             # 业务逻辑层（Project + Challenge）
│       ├── main.py             # FastAPI 入口（版本 0.2.2）
│       ├── services/
│       │   ├── __init__.py
│       │   └── deepseek_client.py  # DeepSeek 客户端（连接测试 + analyze_project + 安全异常映射）
│       └── routers/
│           ├── __init__.py
│           ├── projects.py     # /api/projects CRUD
│           ├── ai.py           # /api/ai/connection-test
│           └── challenges.py   # /api/projects/{id}/challenges + /api/challenges/{id}
└── frontend/
    └── （App.tsx + ProjectList + ProjectForm + ProjectDetail 全部支持阶段 2.2）
```

## API 清单

| Method | Path                  | 说明                           |
| ------ | --------------------- | ------------------------------ |
| GET    | `/health`             | 健康检查（版本号 0.2.2） |
| GET    | `/`                   | 根信息（阶段 0 保留 + endpoints 列表） |
| GET    | `/api/projects`      | 方案列表（阶段 1）              |
| POST   | `/api/projects`      | 创建方案（阶段 1）              |
| GET    | `/api/projects/{id}` | 方案详情（阶段 1）              |
| PUT    | `/api/projects/{id}` | 更新方案（阶段 1）              |
| DELETE | `/api/projects/{id}` | 删除方案（阶段 1）              |
| POST   | `/api/ai/connection-test` | **阶段 2.1**：DeepSeek 连通性检查 |
| **POST** | **`/api/projects/{id}/challenges`** | **阶段 2.2**：开始 AI 反向质询 |
| **GET**  | **`/api/projects/{id}/challenges`** | **阶段 2.2**：列出某方案的历史质询 |
| **GET**  | **`/api/challenges/{challenge_id}`** | **阶段 2.2**：查看某次质询完整结果 |
| GET    | `/docs`               | Swagger UI                     |

### 阶段 2.2 Challenge 接口行为

#### `POST /api/projects/{project_id}/challenges`

| 条件 | 状态码 | 响应 |
|------|--------|------|
| Project 不存在 | 404 | `{status:"error", code:"not_found", message:"方案 #xxxxx 不存在"}` |
| **未配置 API Key** | 400 | `{status:"error", code:"not_configured", ...}` — **不写 DB** |
| DeepSeek 鉴权失败 | 401 | `{status:"error", code:"auth_failed", ...}` — 写一条 failed 记录 |
| 上游限流 | 429 | `{status:"error", code:"rate_limited", ...}` — 写一条 failed 记录 |
| AI 返回无效 JSON | 502 | `{status:"error", code:"invalid_response", ...}` — 写一条 failed 记录 |
| AI 返回字段缺失/类型不对 | 502 | `{status:"error", code:"invalid_response", ...}` — 写一条 failed 记录 |
| 超时 | 504 | `{status:"error", code:"timeout", ...}` — 写一条 failed 记录 |
| 网络不可达 | 502 | `{status:"error", code:"network", ...}` — 写一条 failed 记录 |
| **成功** | **201** | ChallengeResponse — 写一条 status="succeeded" 的记录 |

#### ChallengeResponse 数据结构

```jsonc
{
  "id": 42,
  "project_id": 7,
  "project_name": "大学生校园二手书",
  "status": "succeeded",            // succeeded | failed
  "model_name": "deepseek-chat",
  "created_at": "2026-01-07T12:30:00Z",
  "error_message": null,           // 仅 failed 时有值（已 redact）

  // 假设拆解（3-12 条）
  "hypotheses": [
    {
      "content": "大学生愿意为二手书支付原价的 30-50%",
      "hypothesis_type": "demand",       // demand | user | market | technology | cost | operation
      "why_needed": "价格敏感度决定平台定价",
      "current_evidence": "8 人访谈中 6 人表示接受",
      "evidence_level": "partial",       // sufficient | partial | missing
      "suggestion": "发问卷 + 小规模试卖"
    }
  ],

  // 四角色质询（4-12 条）
  "questions": [
    {
      "role": "user",                    // user | market | technology | operation
      "question": "为什么现有闲鱼/转转上已经能买到书，你还能让大学生改用你的平台？",
      "reason": "替代方案已存在，差异化不清晰",
      "risk": "用户被头部平台锁死",
      "evidence_needed": "目标用户对'校园专属'标签的敏感度调研",
      "verification_method": "对照组 A/B 测试"
    }
  ]
}
```

#### 四角色含义

| role | 中文名 | 质询角度 |
|------|--------|----------|
| `user` | 用户需求 | 目标用户是否真的存在这个问题？是否愿意使用或付费？ |
| `market` | 市场竞争 | 是否存在替代方案？项目的差异化是否成立？ |
| `technology` | 技术实现 | 核心技术是否可实现？是否存在技术障碍？ |
| `operation` | 运营成本 | 成本、资源和运营方式是否合理？ |

## Challenge 数据库模型

```sql
CREATE TABLE challenges (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id       INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  status           VARCHAR NOT NULL,              -- 'succeeded' | 'failed'
  hypotheses_json  TEXT,                          -- 完整 ChallengeOutput JSON
  questions_json   TEXT,                          -- 预留列，当前为 NULL
  model_name       VARCHAR NOT NULL,
  created_at       DATETIME NOT NULL,
  error_message    TEXT                           -- 仅安全摘要，已 redact
);
```

Project → Challenge 是一对多，`ON DELETE CASCADE`（删方案自动删所有质询记录）。

## DeepSeek 调用流程

```
POST /api/projects/{7}/challenges
    │
    ├─ 1. db.get(Project, 7)  → 不存在 → 404
    │
    ├─ 2. DeepSeekClient(analyze_project)
    │       ├─ settings.is_configured?  → False → raise AINotConfiguredError → 400（**不写 DB**）
    │       ├─ httpx.Client(timeout=60).post(deepseek-chat, response_format={"type":"json_object"})
    │       ├─ httpx 异常 → AITimeoutError / AINetworkError / AIHttpError
    │       ├─ body["choices"][0]["message"]["content"] 提取 JSON 字符串
    │       ├─ json.loads → dict
    │       └─ ChallengeOutput.model_validate(dict)  ← Pydantic 严格校验（extra="forbid"）
    │
    ├─ 3a. 任何异常 → crud.create_challenge_failed(...) → 返回错误 JSONResponse
    │
    └─ 3b. 成功     → crud.create_challenge_succeeded(...) → 返回 ChallengeResponse（201）
```

**设计原则**：
- **未配置 Key** 不写 DB（避免空壳记录）
- **AI 调用异常**只写 status="failed"，绝对不伪造 succeeded
- **API Key 不出现在任何 HTTP 响应、DB 字段、日志里**（`redact_safe()` 把 `sk-` / `api_key` / `authorization` / `bearer` / `password` / `traceback` 替换成 `[REDACTED]`）
- **输入截断**：方案 JSON 超过 8000 字符自动 warn 但不截断（留给模型自行处理）
- **输出限制**：`max_tokens=2500`，避免不必要的费用
- **禁止无限重试**：httpx 默认不自动 retry，业务层也不 retry

## 配置 DeepSeek API Key

```powershell
# 1. 复制模板
Copy-Item backend\.env.example backend\.env

# 2. 打开 backend/.env，填入真实 Key
# DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# 3. 重启后端
backend\.venv\Scripts\python.exe backend\run.py
```

## 本地启动

```powershell
# 后端（首次）
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 后端（日常）
backend\.venv\Scripts\python.exe backend\run.py
# → http://127.0.0.1:8000/health
# → http://127.0.0.1:8000/api/ai/connection-test

# 前端
npm.cmd install --prefix frontend        # 首次
npm.cmd run dev --prefix frontend        # 开发 → http://localhost:5173/
npm.cmd run build --prefix frontend      # 生产构建

# 后端测试（全部，不消耗真实 API 余额）
backend\.venv\Scripts\python.exe -m pytest backend\tests -v

# 仅 Challenge 业务
backend\.venv\Scripts\python.exe -m pytest backend\tests\test_challenges.py -v
```

## 验收清单

### 阶段 0 ✅
- [x] 工作区初始化，Python 3.12 / Node / npm / Git 可用
- [x] `.gitignore` 就绪

### 阶段 1 ✅
- [x] 8 字段方案 CRUD（5 必填 / 3 选填）
- [x] SQLite 固定落在 `backend/data/inno_verify.db`
- [x] 前端列表 / 详情 / 表单 / 删除二次确认
- [x] pytest **29/29** 全绿

### 阶段 2.1 ✅
- [x] `backend/app/config.py` — pydantic-settings + python-dotenv
- [x] `backend/app/services/deepseek_client.py` — 安全异常层级 + 连接测试
- [x] `backend/app/routers/ai.py` — `POST /api/ai/connection-test`
- [x] `backend/.env.example` — 配置模板
- [x] `.gitignore` 已覆盖 `.env`
- [x] 阶段 1 的 **29 个测试仍然全部通过**
- [x] 阶段 2.1 新增 17 个 pytest → 合计 **46/46 全绿**
- [x] 前端 header 新增 AI 连接测试按钮 + 结果横幅

### 阶段 2.2 ✅（代码 + Mock 测试）
- [x] `backend/app/schemas.py` 新增：`Hypothesis` / `ChallengeQuestion` / `ChallengeOutput` / `ChallengeListItem` / `ChallengeResponse`（全部 `extra="forbid"`）
- [x] `backend/app/models.py` 新增 `Challenge` ORM + Project.challenges 反向关联 + CASCADE 删除
- [x] `backend/app/crud.py` 新增：`list_challenges` / `get_challenge` / `create_challenge_succeeded` / `create_challenge_failed` / 序列化函数
- [x] `backend/app/services/deepseek_client.py` 新增：`analyze_project()` / `_chat()` / `_build_analysis_prompt()` + `AIResponseParseError`
- [x] `backend/app/routers/challenges.py` + `main.py include`（版本升级到 0.2.2）
- [x] 未配置 API Key → 400，**不发送真实网络请求**（2 个测试覆盖）
- [x] AI 调用异常 → **只写 status="failed"，绝对不伪造 succeeded**（4 个失败路径测试覆盖）
- [x] API Key / sk- 前缀 / Authorization 头 / traceback 在任何响应和 DB 字段里**都不泄露**（安全测试覆盖）
- [x] Challenge 模型完全关联已有 Project；Project 删除时 CASCADE 删除 Challenge
- [x] 新增 **12 个 pytest**（全 httpx.MockTransport 拦截，不消耗真实 API）
- [x] **全量回归 58/58 全绿**（阶段 0+1 共 29 + 阶段 2.1 共 17 + 阶段 2.2 共 12）
- [x] 前端 ProjectDetail 新增「🤖 开始 AI 反向质询」入口 + 加载态 + hypotheses 假设卡片 + 四角色问题卡片
- [x] 前端新增「📜 历史质询记录」折叠面板（列表 + 点击展开完整详情）
- [x] 未配置 Key / 鉴权失败 / 超时 / 网络错误 / 返回异常 → 前端显示明确的中文提示
- [x] 前端生产 build 通过（**244.89 kB JS gzip 76.13 kB** + 15.23 kB CSS）

## 当前是否已具备真实 API 调用条件？

| 项 | 状态 |
|----|------|
| 后端 DeepSeek 客户端代码完整 | ✅ |
| 连接测试接口完整 | ✅ |
| Challenge 业务接口完整（创建 / 列表 / 详情） | ✅ |
| 错误分类与安全输出完整 | ✅ |
| pytest 覆盖完整（httpx.MockTransport，不消耗余额） | ✅ |
| **`.env` 配置文件** | ❌ 需要你自己创建（从 `.env.example` 复制） |
| **真实 API Key** | ❌ 需要你申请并填入 |
| 真实外部连通性验证 | ❌ 阶段 2.2 开发过程中未触发（所有测试走 MockTransport） |

## 你需要手动完成的步骤

1. 去 [platform.deepseek.com](https://platform.deepseek.com) 注册并申请 API Key
2. 本地执行 `Copy-Item backend\.env.example backend\.env`
3. 编辑 `backend\.env`，把 `DEEPSEEK_API_KEY=` 后面填上真实 key
4. 重启后端
5. 打开前端 `http://localhost:5173/`，选中一个方案 → 点「🤖 开始 AI 反向质询」按钮
6. 或直接用 curl：
   ```powershell
   # 连接测试
   curl -X POST http://127.0.0.1:8000/api/ai/connection-test

   # 创建质询（假设 Project ID = 1）
   curl -X POST http://127.0.0.1:8000/api/projects/1/challenges

   # 查历史
   curl http://127.0.0.1:8000/api/projects/1/challenges

   # 查某次详情
   curl http://127.0.0.1:8000/api/challenges/1
   ```

## 阶段 2.2 明确不做

真实外部 API 调用（开发阶段）、评分系统、PDF 报告、百炼 API、Docker/Redis/PostgreSQL/向量数据库、用户登录、Git commit/push、向量数据库、既存技术栈升级。
