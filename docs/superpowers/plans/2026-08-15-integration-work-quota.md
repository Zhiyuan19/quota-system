# 集成工日定额表 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development (recommended) or superpowers:executing-plans.

**Goal:** 新建 integration_work_quota 表并把附件八 6.3实施阶段+收尾阶段的集成工日定额（约90行）入库，含结构化「属性→系数」与原文备注。

**Architecture:** SQLAlchemy 模型（create_all 自动建表）+ 幂等导入脚本（内联种子数据，来自附件八 docx 提炼）。种子数据比脆弱的多态 docx XML 解析更稳、可复核。

**Tech Stack:** Python3 + SQLAlchemy(async, aiosqlite) + openpyxl（模板）；环境 quota/backend/.venv。

**Spec:** docs/superpowers/specs/2026-08-15-integration-work-quota-table-design.md

**分支:** 在 main 上新建分支 feat/integration-quota，小步提交，禁 force-push。

---

## File Structure
| 文件 | 责任 |
|---|---|
| app/models/__init__.py | 新增 IntegrationWorkQuota 模型（末尾追加） |
| app/scripts/integration_quota_seed.py | **新建**：内联种子数据 + 导入函数 import_integration_quota(db)（幂等） |
| (验证用) 一次性脚本 | 校验建表&数据 |

## Task 1: 新增模型

**Files:** Modify app/models/__init__.py（末尾追加）

在 BudgetEquipmentEntry 后追加：

class IntegrationWorkQuota(Base):
    __tablename__ = "integration_work_quota"
    id = Column(Integer, primary_key=True, index=True)
    stage = Column(String(32), nullable=False, default="实施")
    category = Column(String(32), nullable=False)   # 硬件设备类/通用软件类/系统及数据管理类/收尾类
    item_name = Column(String(256), nullable=False) # 设备或工作名称
    grade = Column(String(32), default="")          # 档次
    unit = Column(String(32), default="")
    work_item = Column(String(512), default="")     # X端XX设备 或 步骤
    base_days = Column(Float, default=0)
    attr_new = Column(Float, default=1.0)
    attr_reloc = Column(Float, nullable=True)
    attr_expand = Column(Float, nullable=True)
    attr_online = Column(Float, nullable=True)
    rule_notes = Column(Text, default="")
    source_doc = Column(String(128), default="附件八 6.3实施阶段")

- [ ] **Step1 追加模型**（用 read 拿文件末尾锚点，edit 追加，注意 models/__init__.py 已 import Text）
- [ ] **Step2 验证**：python3 -c "from app.models import IntegrationWorkQuota; print(IntegrationWorkQuota.__tablename__)"
- [ ] **Step3 commit** "feat(integration): 新增 IntegrationWorkQuota 模型"

## Task 2: 种子数据 + 导入脚本

**Files:** Create app/scripts/integration_quota_seed.py

新建模块，含：
- RECORDS: 内联种子数据（list of dict），字段对齐模型；覆盖实施阶段硬件/软件/系统数据 + 收尾；source_doc 标注来源段（如"附件八 6.3实施阶段-硬件设备类"）。
- 数据要点（来自附件八）：
  - 硬件设备类：PC Server(高8/中5/低2.5, expand0.5, online0.1)、网络交换机(20/5/2, expand0.3, online0.1)、路由器(高24/中A16/中B7/低2)、安全设备(8/6/4, expand0.5, online0.3)、4-7层(16/8/4, expand0.5, online0.3)、磁盘阵列(12/8/6, expand0.5)、SAN(8/4/2, expand0.5, online0.3)、OLT(0.2)、KVM(1)、光电转换(插卡4/盒式1)、电脑终端(1)、其它设备(5)。利旧搬迁=attr_reloc 均 1.0。
  - 通用软件：云平台/Linux/Windows 操作系统(步骤人日0.5-10)、高级/一般数据库、高级/中级/分布式集群、中间件、杀毒/备份/其他软件。
  - 系统数据类：系统备份/恢复/演练、数据割接、灾备、网络割接(6分层:出口1.35/核心0.6/汇聚0.2/接入上行0.07/接入下行0.05/新型城域网0.9 per 条)、新增局间链路(0.1/条)。
  - 收尾：系统验收/资料录入/试运行/验收(5/5/10/3)、培训(2)、资产安全防护(—)。
- 导入函数 async def import_integration_quota(db)：
  - 先查是否已有 integration_work_quota 数据；若空则 bulk insert RECORDS；否则跳过（幂等）。或提供 --force 重建。
  - rule_notes 填备注原文；无规则列的对应 attr 为 None。

- [ ] **Step1 建立模块骨架 + 硬件设备类数据**
- [ ] **Step2 补充通用软件类/系统数据类/收尾数据**
- [ ] **Step3 实现 import_integration_quota(db)（幂等插入，async SQLAlchemy）**
- [ ] **Step4 语法检查**：.venv/bin/python -c "import ast; ast.parse(open('app/scripts/integration_quota_seed.py').read())"
- [ ] **Step5 commit** "feat(integration): 集成工日种子数据 + 导入函数"

## Task 3: 建表 + 入库 + 验证

**Files:** 一次性脚本 scripts_import (不提交) 或复用

- [ ] **Step1 建表+入库**：async 脚本调 Base.metadata.create_all(engine) 再 import_integration_quota(db)
  run: .venv/bin/python -c 一次性调用（或临时脚本）
- [ ] **Step2 验证**：
  - PRAGMA table_info(integration_work_quota) 列齐全
  - SELECT COUNT(*) 预期 ≈90（记录实际值）
  - 抽查：PC Server 中档 base_days=5, attr_expand=0.5, attr_online=0.1；网络割接(出口层) base_days=1.35 unit=条；云平台系统 分步骤行存在
- [ ] **Step3 commit**（若脚本入库入库为数据文件则说明；数据本身不入 git 说明）

## 注意
- 本项目文档不可手动改 via grep；模型/种子用 read/edit。
- 测试脚本一次性，不入库。
- 种子 ~90 行，内联 RECORDS；务必每条带 source_doc 便于复核。
- 完成后跑一次 docker/uvicorn 启动确认 create_all 不报错（后端已 .venv/.venv/bin/python -m uvicorn）。
