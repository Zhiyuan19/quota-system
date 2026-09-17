"""`user_llm_configs` 的唯一约束与迁移去重。

设计：`quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md`

隔离：本文件**不使用**共享 `DATA_DIR`，而是把 `app.database` 的模块级 `engine` /
`async_session` 换到 `tmp_path` 下的独立库（手法照抄
`tests/test_budget_entry_sort_order.py:107-119`）。原因：迁移去重会 DELETE/UPDATE 数据，
跑在共享库上会污染其它测试文件。
"""
import sqlite3

import pytest


@pytest.fixture()
def isolated_db(monkeypatch, tmp_path):
    """把 app.database 的 engine / async_session 换到 tmp_path 的独立库，返回其 sessionmaker。"""
    import app.models  # noqa: F401  必须：create_all 只建 metadata 已知的表
    import app.database as db
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    new_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/quota.db")
    new_session = async_sessionmaker(new_engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db, "engine", new_engine)
    monkeypatch.setattr(db, "async_session", new_session)
    return new_session


def _make_legacy_table(db_path):
    """用裸 sqlite3 建一张**没有唯一索引**的 user_llm_configs —— 模拟"加约束之前的老库"。

    为什么不能用 init_db() 建：模型加上 __table_args__ 之后，create_all 会**直接建好**
    唯一索引，重复行根本插不进去，迁移去重就永远测不到了。
    """
    con = sqlite3.connect(str(db_path))
    con.execute(
        "CREATE TABLE user_llm_configs ("
        " id INTEGER PRIMARY KEY,"
        " user_id INTEGER NOT NULL,"
        " provider VARCHAR(64) NOT NULL,"
        " api_key_encrypted TEXT,"
        " base_url VARCHAR(512),"
        " model VARCHAR(128),"
        " is_active BOOLEAN,"
        " updated_at TIMESTAMP"
        ")"
    )
    return con


async def test_migration_dedupes_existing_duplicates(isolated_db, tmp_path):
    """T1：迁把重复行收敛成一条，且保留的是 D3 规则该留的那条。"""
    from sqlalchemy import text

    from app.database import engine, init_db

    con = _make_legacy_table(tmp_path / "quota.db")
    rows = [
        # user 901 / openai：同 provider 两条 ⇒ 该留 active 的那条（id=2）
        (1, 901, "openai", "c", "", "", 0, "2026-01-01 00:00:00"),
        (2, 901, "openai", "c", "", "", 1, "2026-01-02 00:00:00"),
        # user 902 / minimax：同 provider 两条且都 active ⇒ 该留 updated_at 最新的（id=4）
        (3, 902, "minimax", "c", "", "", 1, "2026-03-01 00:00:00"),
        (4, 902, "minimax", "c", "", "", 1, "2026-03-05 00:00:00"),
        # user 903：**不同 provider 但都 active** ⇒ 走"多 active"那条规则，
        #          该留 updated_at 最新的（id=6），另一条被置为非 active
        (5, 903, "openai", "c", "", "", 1, "2026-04-01 00:00:00"),
        (6, 903, "deepseek", "c", "", "", 1, "2026-04-09 00:00:00"),
    ]
    con.executemany(
        "INSERT INTO user_llm_configs (id, user_id, provider, api_key_encrypted,"
        " base_url, model, is_active, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()

    await init_db()

    async with engine.begin() as conn:
        left = (await conn.execute(text(
            "SELECT id, user_id, provider, is_active FROM user_llm_configs ORDER BY id"
        ))).fetchall()

    assert [tuple(r) for r in left] == [
        (2, 901, "openai", 1),      # 同 provider 去重：active 优先
        (4, 902, "minimax", 1),     # 同 provider 去重：updated_at 最新
        (5, 903, "openai", 0),      # 多 active：被置为非 active
        (6, 903, "deepseek", 1),    # 多 active：保留最新的那条
    ], "迁移去重结果与 D3 规则不符"

    # 索引确实建起来了
    async with engine.begin() as conn:
        idx = (await conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND tbl_name='user_llm_configs' AND name LIKE 'uq_%' ORDER BY name"
        ))).fetchall()
    assert [r[0] for r in idx] == [
        "uq_user_llm_configs_active",
        "uq_user_llm_configs_user_provider",
    ]


async def test_unique_constraint_on_user_provider(isolated_db):
    """T2：同一 (user_id, provider) 插第二条 ⇒ IntegrityError。"""
    from sqlalchemy.exc import IntegrityError

    from app.agent.models import UserLLMConfig
    from app.database import init_db

    await init_db()
    async with isolated_db() as db:
        db.add(UserLLMConfig(user_id=911, provider="openai",
                             api_key_encrypted="", base_url="", model=""))
        await db.commit()

        db.add(UserLLMConfig(user_id=911, provider="openai",
                             api_key_encrypted="", base_url="", model=""))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_unique_constraint_on_active(isolated_db):
    """T3：同一 user 插第二条 is_active=1 ⇒ IntegrityError（部分唯一索引生效）。"""
    from sqlalchemy.exc import IntegrityError

    from app.agent.models import UserLLMConfig
    from app.database import init_db

    await init_db()
    async with isolated_db() as db:
        db.add(UserLLMConfig(user_id=912, provider="openai", api_key_encrypted="",
                             base_url="", model="", is_active=True))
        await db.commit()

        db.add(UserLLMConfig(user_id=912, provider="deepseek", api_key_encrypted="",
                             base_url="", model="", is_active=True))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()
