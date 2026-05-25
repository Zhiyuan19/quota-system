# 通信工程概预算定额匹配系统

## 项目概述
装架图(Excel) → AI 解析 → 可编辑表格确认 → 自动匹配定额 → 生成表三甲/表三丙预算表(XLSX)

## 技术栈

### 后端
- **FastAPI** + SQLAlchemy async + aiosqlite
- **DeepSeek v4 flash** via OpenAI-compatible API (api.deepseek.com/v1)
- 支持 DeepSeek thinking 模式 (`reasoning_content` 回传)
- 使用 `openai` Python SDK (AsyncOpenAI)
- 启动: `python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`
- 端口: 8000

### 前端
- **React 19** + **Ant Design 6** + **Vite 8**
- 启动: `npm run dev` (端口 3000, proxy /api → 8000)
- 入口: `tmp-react/src/pages/AgentChatPage.jsx`

## 数据流
1. 上传装架图 Excel → `POST /api/agent/sessions` → 解析设备+耗材
2. 前端可编辑表格确认设备(机房/等级/采购状态/安装方式/算工程量)
3. `POST /confirm-equipment` → 批量写入 `equipment_confirmed`
4. 前端耗材表格确认(类型/规格/数量/单位/接ODF)
5. `POST /confirm-materials` → 批量写入 `materials_confirmed` (dict格式, key=index)
6. `POST /api/agent/sessions/{id}/generate` → 子进程调 `generate_budget.py` → 生成 `预算表.xlsx`
7. `GET /api/agent/sessions/{id}/download` → 下载

### 耗材 ODF 处理
- `materials_confirmed` 存储为 dict `{"0": {"odf": true, "type": "...", ...}}`
- `AgentSessionOut.materials_confirmed` 类型为 `dict` (Pydantic v2 不接受 list→dict)
- `generate_budget.py` 子进程通过 `--materials-confirmed` 传入 JSON
- main() 中按 index 合并到 RackParser 解析的耗材列表 (同时覆盖 type/spec/quantity/unit)
- 映射规则 `odf` 字段: "yes"=仅ODF时触发 / "no"=无ODF时触发 / "any"=始终触发
- `process_materials()` 中: `mat.get("odf", False)` → False 时过滤掉 `odf="yes"` 的候选

## 关键文件

### 后端
| 文件 | 作用 |
|------|------|
| `backend/app/main.py` | FastAPI 入口，注册 router |
| `backend/app/config.py` | 配置(DATABASE_URL/OPENAI_API_KEY等)，自动加载 .env |
| `backend/app/database.py` | SQLAlchemy async engine + session |
| `backend/app/models/__init__.py` | User/QuotaEntry/Project/BudgetEntry 等模型 |
| `backend/app/agent/models.py` | AgentSession/AgentMessage 模型 |
| `backend/app/api/agent.py` | Agent 聊天 API (7个端点) |
| `backend/app/agent/orchestrator.py` | LLM function calling 编排器 |
| `backend/app/agent/schemas.py` | Pydantic 请求/响应模型 |
| `backend/app/scripts/generate_budget.py` | **核心**: 装架图→预算表生成(带定额映射) |
| `backend/app/services/matcher.py` | 三级定额匹配引擎 |
| `backend/app/services/budget.py` | 预算表生成服务 |
| `backend/app/api/mappings.py` | 映射规则管理 API |
| `backend/app/api/auth.py` | JWT 登录注册 |
| `backend/app/api/projects.py` | 项目管理 API |

### 前端
| 文件 | 作用 |
|------|------|
| `tmp-react/src/pages/AgentChatPage.jsx` | Agent 预算助手页面(上传/表格/生成/下载) |
| `tmp-react/src/api.js` | axios 实例，JWT 拦截器 |
| `tmp-react/src/pages/LoginPage.jsx` | 登录页 |
| `tmp-react/src/pages/ProjectsPage.jsx` | 项目列表 |
| `tmp-react/src/pages/ProjectDetailPage.jsx` | 项目详情 |

## 预算生成逻辑 (`generate_budget.py`)

### 核心流程
1. `RackParser` 解析装架图 Excel → 提取设备清单 + 耗材表
2. `BudgetGenerator` 将设备映射到定额(按机房分组)
3. `process_equipment()`: 设备→定额映射，支持`include_in_budget=false`(跳过)/`厂家直装`(工日×30%)
4. `process_demolition()`: 搬迁设备→拆除定额映射(安装工日×30%)，用户搬迁数据覆盖装架图数据
5. `generate_table_3a()` → 表三甲(建筑安装工程预算表)
6. `generate_table_3c()` → 表三丙(仪器仪表使用费预算表，共用 wb)
7. 输出 `预算表.xlsx`(两个 sheet)

### 关键数据结构
- `EQUIPMENT_PROCESS_CHAINS`: 设备类型→[工序链] 映射字典
- `DEMOLITION_PROCESS_CHAINS`: 拆除类型→[工序链] 映射字典
- `_aggregate_per_room()`: 按 (quota_no, is_demo) 聚合去重

### 设备确认字段
- `room`: 机房位置(如 "A2栋四层综合机房06")
- `grade`: 设备等级(high/mid/low)
- `purchase_status`: 采购状态(new/existing/relocation)
- `include_in_budget`: 是否算工程量(bool)
- `install_method`: 安装方式("厂家直装" / "工程队安装")

## 开发命令
```bash
# 后端
cd backend && python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 前端
cd tmp-react && npm run dev

# 直接运行预算生成脚本测试
python3 -m app.scripts.generate_budget --rack <装架图.xlsx> --output-dir ./output --project-name "测试"
```

## 环境变量 (.env)
```
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-v4-flash
```

## 部署
- Docker Compose: `docker-compose.yml`
- 后端 Dockerfile: `Dockerfile.backend`
- nginx 前端代理: `nginx.conf`
