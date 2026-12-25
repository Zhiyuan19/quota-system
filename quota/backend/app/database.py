from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from app.config import DATABASE_URL

engine = create_async_engine(DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()


def _backfill_budget_entry_sort_order(conn) -> int:
    """按 (agent_session_id, budget_type) 分组、id 升序，把 sort_order 回填成 1 起始序号。

    为什么用相关子查询而不是 UPDATE...FROM：SQLite 的 UPDATE...FROM 需要 3.33+，
    相关子查询在更老版本也成立；这里数据量是单表千行级，代价可接受。
    为什么用 `IS` 而不是 `=`：NULL session_id 归到同一组（`= NULL` 恒为假会把它们各自成组）。

    返回被赋予序号的**全表行数**（本 UPDATE 无 WHERE，故等于表行数；SQLite 下 rowcount 可靠）。
    """
    cur = conn.execute(text(
        "UPDATE budget_entries AS b SET sort_order = ("
        "  SELECT COUNT(*) FROM budget_entries AS x"
        "  WHERE x.agent_session_id IS b.agent_session_id"
        "    AND x.budget_type IS b.budget_type"
        "    AND x.id <= b.id"
        ")"
    ))
    return cur.rowcount or 0


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # ── 轻量迁移：新增字段 ──
    async with engine.begin() as conn:
        def _migrate(conn):
            tables = [row[0] for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()]
            if "users" in tables:
                cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(users)")
                ).fetchall()]
                if "email" not in cols:
                    conn.execute(text(
                        "ALTER TABLE users ADD COLUMN email VARCHAR(128)"
                    ))
                    conn.execute(text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"
                    ))
            if "agent_sessions" in tables:
                cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(agent_sessions)")
                ).fetchall()]
                if "project_name" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN project_name VARCHAR(256) DEFAULT ''"
                    ))
                if "materials_confirmed" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN materials_confirmed TEXT DEFAULT '[]'"
                    ))
                if "equipment_budget_config" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN equipment_budget_config TEXT DEFAULT '{}'"
                    ))
                # 耗材表选择（P1）：候选清单 + 用户勾选结果
                if "material_sheets" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN material_sheets TEXT DEFAULT '[]'"
                    ))
                if "material_sheet_choice" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN material_sheet_choice TEXT DEFAULT '[]'"
                    ))
                # 临时部署计列口径（include/exclude，空=未确认）
                if "temp_policy" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN temp_policy VARCHAR(16) DEFAULT ''"
                    ))
                # 布线表 ODF 汇总（对测数量口径）
                if "odf_summary" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN odf_summary TEXT DEFAULT '{}'"
                    ))
            if "budget_entries" in tables:
                # 表三甲分段用的机房列（放在 agent_sessions 的 cols 里判断会永远成立 →
                # 每次启动都 ALTER，第二次就 duplicate column name: room）
                be_cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(budget_entries)")
                ).fetchall()]
                if "room" not in be_cols:
                    conn.execute(text(
                        "ALTER TABLE budget_entries ADD COLUMN room VARCHAR(128) DEFAULT ''"
                    ))
                if "deploy_phase" not in be_cols:
                    conn.execute(text(
                        "ALTER TABLE budget_entries ADD COLUMN deploy_phase VARCHAR(16) DEFAULT ''"
                    ))
            if "equipment_mappings" in tables:
                cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(equipment_mappings)")
                ).fetchall()]
                if "step_type" not in cols:
                    conn.execute(text(
                        "ALTER TABLE equipment_mappings ADD COLUMN step_type VARCHAR(32) DEFAULT ''"
                    ))
                if "conditions" not in cols:
                    conn.execute(text(
                        "ALTER TABLE equipment_mappings ADD COLUMN conditions TEXT DEFAULT '{}'"
                    ))
                    # 从现有 grade 回填 conditions
                    conn.execute(text(
                        "UPDATE equipment_mappings SET conditions = '{\"grade\": \"' || grade || '\"}' "
                        "WHERE grade IS NOT NULL AND grade != ''"
                    ))
            # 简化路由器安装步骤名称：去掉多余的 (厂家调测)/(工程队调测) 后缀
            if "equipment_mappings" in tables:
                conn.execute(text(
                    "UPDATE equipment_mappings SET process_name='路由器机箱安装' "
                    "WHERE equipment_type='router' AND quota_no='TSY3-022' AND step_type='install'"
                ))
                conn.execute(text(
                    "UPDATE equipment_mappings SET process_name='路由器接口板安装' "
                    "WHERE equipment_type='router' AND quota_no='TSY3-023' AND step_type='install'"
                ))
            # BudgetEntry 增加 agent_session_id 列 + project_id 改 nullable
            if "budget_entries" in tables:
                cols_info = conn.execute(text(
                    "PRAGMA table_info(budget_entries)"
                )).fetchall()
                col_names = [row[1] for row in cols_info]
                col_notnull = {row[1]: row[3] for row in cols_info}
                if "agent_session_id" not in col_names:
                    conn.execute(text(
                        "ALTER TABLE budget_entries ADD COLUMN agent_session_id INTEGER REFERENCES agent_sessions(id)"
                    ))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS ix_budget_entries_agent_session_id "
                        "ON budget_entries (agent_session_id)"
                    ))
                # 新增 machine_name / machine_qty / machine_price 列（表三丙明细）
                for col_name, col_type in [("machine_name", "VARCHAR(256)"),
                                            ("machine_qty_per_unit", "FLOAT"),
                                            ("machine_unit_price", "FLOAT"),
                                            ("calc_note", "VARCHAR(512)")]:
                    if col_name not in col_names:
                        conn.execute(text(
                            f"ALTER TABLE budget_entries ADD COLUMN {col_name} {col_type} DEFAULT ''"
                        ))

                # budget_entries 增加 sort_order（显式行顺序，1 起始）
                # NOT NULL DEFAULT 0 必须与模型声明一致，否则「迁移来的生产库」与
                # 「create_all 建的新鲜库」列定义分叉（一个允许 NULL、一个没有默认值）。
                if "sort_order" not in col_names:
                    conn.execute(text(
                        "ALTER TABLE budget_entries ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"
                    ))
                    # 仅在本列刚被加上时回填一次，保证迁移前后视觉顺序不变。
                    # 这个门槛不能去掉、也不能挪到 if 外：_migrate 每次启动都会跑，
                    # 回填函数本身幂等（重复调用结果相同），但它按 id 重排，会冲掉
                    # 用户手工调过的顺序。
                    n = _backfill_budget_entry_sort_order(conn)
                    print(f"[migration] budget_entries 按 id 顺序赋 sort_order，共 {n} 行")

                # project_id 改 nullable（SQLite 不能直接 ALTER，必须重建表）
                # 当前实现仅在表为空时重建（生产有数据要更复杂的迁移）
                if col_notnull.get("project_id") == 1:
                    row_count = conn.execute(text(
                        "SELECT COUNT(*) FROM budget_entries"
                    )).scalar()
                    if row_count == 0:
                        conn.execute(text("ALTER TABLE budget_entries RENAME TO budget_entries_old"))
                        conn.execute(text(
                            "CREATE TABLE budget_entries ("
                            "id INTEGER PRIMARY KEY,"
                            "project_id INTEGER REFERENCES projects(id),"
                            "agent_session_id INTEGER REFERENCES agent_sessions(id),"
                            "quota_no VARCHAR(32) NOT NULL,"
                            "quota_name VARCHAR(512) NOT NULL,"
                            "unit VARCHAR(32) NOT NULL,"
                            "quantity FLOAT DEFAULT 0,"
                            "skilled_days FLOAT DEFAULT 0,"
                            "unskilled_days FLOAT DEFAULT 0,"
                            "labor_cost FLOAT DEFAULT 0,"
                            "material_cost FLOAT DEFAULT 0,"
                            "machine_cost FLOAT DEFAULT 0,"
                            "instrument_cost FLOAT DEFAULT 0,"
                            "total_cost FLOAT DEFAULT 0,"
                            "budget_type VARCHAR(16) DEFAULT 'construction',"
                            "item_match_id INTEGER REFERENCES item_matches(id)"
                            ")"
                        ))
                        conn.execute(text("DROP TABLE budget_entries_old"))
                        conn.execute(text(
                            "CREATE INDEX IF NOT EXISTS ix_budget_entries_agent_session_id "
                            "ON budget_entries (agent_session_id)"
                        ))
                    else:
                        # 有数据的情况需要更复杂迁移（手动 review）；当前打 warning
                        print(f"[migration WARNING] budget_entries 有 {row_count} 行数据，"
                              "project_id 仍是 NOT NULL，需要人工迁移")

            # ── 表四：主材表 ──
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS budget_material_entries ("
                "id INTEGER PRIMARY KEY,"
                "agent_session_id INTEGER REFERENCES agent_sessions(id),"
                "material_name VARCHAR(512) NOT NULL,"
                "material_spec VARCHAR(512) DEFAULT '',"
                "unit VARCHAR(32) DEFAULT '',"
                "quantity FLOAT DEFAULT 0,"
                "unit_price FLOAT DEFAULT 0,"
                "supply_type VARCHAR(16) DEFAULT '甲供材料',"
                "material_category VARCHAR(16) DEFAULT '其他',"
                "remark VARCHAR(512) DEFAULT '',"
                "sort_order INTEGER DEFAULT 0,"
                "created_at TIMESTAMP"
                ")"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_budget_material_entries_agent_session_id "
                "ON budget_material_entries (agent_session_id)"
            ))

            # ── 表四：设备表 ──
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS budget_equipment_entries ("
                "id INTEGER PRIMARY KEY,"
                "agent_session_id INTEGER REFERENCES agent_sessions(id),"
                "equipment_name VARCHAR(512) NOT NULL,"
                "equipment_spec VARCHAR(512) DEFAULT '',"
                "unit VARCHAR(32) DEFAULT '',"
                "quantity FLOAT DEFAULT 0,"
                "unit_price FLOAT DEFAULT 0,"
                "material_code VARCHAR(64) DEFAULT '',"
                "needs_installation BOOLEAN DEFAULT 1,"
                "category_group VARCHAR(16) DEFAULT '',"
                "remark VARCHAR(512) DEFAULT '',"
                "sort_order INTEGER DEFAULT 0,"
                "created_at TIMESTAMP"
                ")"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_budget_equipment_entries_agent_session_id "
                "ON budget_equipment_entries (agent_session_id)"
            ))
            # budget_equipment_entries 增加 equipment_category 列
            if "budget_equipment_entries" in tables:
                eq_cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(budget_equipment_entries)")
                ).fetchall()]
                if "equipment_category" not in eq_cols:
                    conn.execute(text(
                        "ALTER TABLE budget_equipment_entries ADD COLUMN equipment_category VARCHAR(16) DEFAULT ''"
                    ))

                # ── 回填现有 equipment_category（按 equipment_confirmed 的 type/status）──
                # 仅当有行且 equipment_category 全空时一次性回填（幂等）
                empty_cnt = conn.execute(text(
                    "SELECT COUNT(*) FROM budget_equipment_entries WHERE equipment_category IS NULL OR equipment_category = ''"
                )).scalar()
                total_cnt = conn.execute(text(
                    "SELECT COUNT(*) FROM budget_equipment_entries"
                )).scalar()
                if total_cnt > 0 and empty_cnt == total_cnt:
                    from app.services.equipment_category import category_map
                    import json as _json
                    # 对每个有 equipment_confirmed 的 session 回填
                    for sess in conn.execute(text(
                        "SELECT id, equipment_confirmed FROM agent_sessions "
                        "WHERE equipment_confirmed IS NOT NULL AND equipment_confirmed != '[]'"
                    )).fetchall():
                        sess_id, ec_json = sess
                        try:
                            confirmed = _json.loads(ec_json) if isinstance(ec_json, str) else (ec_json or [])
                        except Exception:
                            continue
                        # 按 sort_order 顺序匹配（seed 时 sort_order = index）
                        for idx, eq in enumerate(confirmed):
                            if not isinstance(eq, dict):
                                continue
                            cat = category_map(eq.get("equipment_type", ""), eq.get("purchase_status", ""))
                            conn.execute(text(
                                "UPDATE budget_equipment_entries SET equipment_category = :cat "
                                "WHERE agent_session_id = :sess_id AND sort_order = :idx"
                            ), {"cat": cat, "sess_id": sess_id, "idx": idx})
                    print(f"[migration] 回填 {empty_cnt} 条 equipment_category")

            # ── user_llm_configs：去重 + 唯一约束 ──
            if "user_llm_configs" in tables:
                # 1) 同 (user_id, provider) 只保留一行：
                #    is_active 优先 → updated_at 最新 → id 最小（确定性）
                #    仅在有重复时才 DELETE（常规启动零写入）
                dup = conn.execute(text(
                    "SELECT user_id, provider, COUNT(*) FROM user_llm_configs "
                    "GROUP BY user_id, provider HAVING COUNT(*) > 1"
                )).fetchall()
                for user_id, provider, cnt in dup:
                    keep = conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND provider = :p "
                        "ORDER BY is_active DESC, updated_at DESC, id ASC LIMIT 1"
                    ), {"u": user_id, "p": provider}).scalar()
                    # 打印的必须是**实际**被删的 id 与 DELETE 的 rowcount：
                    # 用 cnt - 1 推算的话，将来 DELETE 谓词与 GROUP BY 谓词一旦不一致，
                    # 日志就会说谎（设计 D3 要求每一组都列出被删/被改的 id）。
                    deleted_ids = [row[0] for row in conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND provider = :p AND id != :keep"
                    ), {"u": user_id, "p": provider, "keep": keep}).fetchall()]
                    del_cur = conn.execute(text(
                        "DELETE FROM user_llm_configs "
                        "WHERE user_id = :u AND provider = :p AND id != :keep"
                    ), {"u": user_id, "p": provider, "keep": keep})
                    print(f"[migration] user_llm_configs 重复行 (user={user_id}, "
                          f"provider={provider}) 共 {cnt} 行，保留 id={keep}，"
                          f"删除 {del_cur.rowcount} 行：id={deleted_ids}")

                # 2) 同一用户多条 active：保留 updated_at 最新的一条，其余置 0
                multi = conn.execute(text(
                    "SELECT user_id, COUNT(*) FROM user_llm_configs "
                    "WHERE is_active = 1 GROUP BY user_id HAVING COUNT(*) > 1"
                )).fetchall()
                for user_id, cnt in multi:
                    keep = conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND is_active = 1 "
                        "ORDER BY updated_at DESC, id ASC LIMIT 1"
                    ), {"u": user_id}).scalar()
                    # 同上：列出实际被置为非 active 的 id，并用 UPDATE 的 rowcount。
                    deactivated_ids = [row[0] for row in conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND is_active = 1 AND id != :keep"
                    ), {"u": user_id, "keep": keep}).fetchall()]
                    upd_cur = conn.execute(text(
                        "UPDATE user_llm_configs SET is_active = 0 "
                        "WHERE user_id = :u AND is_active = 1 AND id != :keep"
                    ), {"u": user_id, "keep": keep})
                    print(f"[migration] user={user_id} 有 {cnt} 条 active，"
                          f"保留 id={keep}，置为非 active 的 {upd_cur.rowcount} 条："
                          f"id={deactivated_ids}")

                # 3) 建唯一索引（幂等）
                # ⚠️ 必须在 1)/2) 之后：有重复时先建索引会直接抛 IntegrityError，
                #    导致 init_db 失败、服务起不来。
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_user_provider "
                    "ON user_llm_configs (user_id, provider)"
                ))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_active "
                    "ON user_llm_configs (user_id) WHERE is_active = 1"
                ))
        await conn.run_sync(_migrate)
