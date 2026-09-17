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


async def test_model_declares_identical_unique_indexes_as_migration(isolated_db, tmp_path):
    """T5：模型 `__table_args__` 的声明 == 迁移建的索引，逐字相同。

    为什么必须单独有这条：T1/T2/T3 都在 `init_db()`（= create_all + _migrate）之后断言，
    而 `_migrate` 对**新鲜库**也会补建同名唯一索引 ⇒ 把模型里的 `Index(...)` 全删掉，
    T2/T3 仍然全绿，模型侧声明没有任何测试守护。本用例**只**跑 `create_all`
    （**不跑** `_migrate` / `init_db`），并把新鲜库的索引定义与「老库跑完 `init_db()`」
    的同名索引逐字比对，守护「create_all 建的新鲜库 vs 迁移来的生产库定义分叉」
    （见 app/database.py:131-132 的教训）。
    """
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.database import Base, engine, init_db

    uq_names = ["uq_user_llm_configs_active", "uq_user_llm_configs_user_provider"]

    async def _uq_index_sql(eng):
        async with eng.begin() as conn:
            rows = (await conn.execute(text(
                "SELECT name, sql FROM sqlite_master WHERE type='index' "
                "AND tbl_name='user_llm_configs' AND name LIKE 'uq_%' ORDER BY name"
            ))).fetchall()
        return {name: sql for name, sql in rows}

    # 老库（裸表、无唯一索引）跑完整 init_db()：两条唯一索引由 _migrate 建
    _make_legacy_table(tmp_path / "quota.db").close()
    await init_db()
    migrated = await _uq_index_sql(engine)

    # 新鲜库：只 create_all ⇒ 两条唯一索引必须来自模型 __table_args__ 的声明
    fresh_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/fresh.db")
    async with fresh_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    fresh = await _uq_index_sql(fresh_engine)

    assert sorted(fresh) == uq_names, (
        f"模型 __table_args__ 未声明完整唯一索引：新鲜库只有 {sorted(fresh)}"
    )
    for name in uq_names:
        assert fresh[name] == migrated[name], (
            f"索引 {name} 新鲜库定义与迁移库定义分叉：\n"
            f"  create_all: {fresh[name]}\n  _migrate  : {migrated[name]}"
        )


async def test_put_active_survives_concurrent_insert(isolated_db, monkeypatch):
    """T4：并发插入撞唯一约束时，PUT /active 必须 200 且把已存在那条更新掉。

    让 IntegrityError **真的发生**：patch 掉 AsyncSession.commit，第一次调用时先用
    另一个 session 插入一条同 (user_id, provider) 的记录 —— 本 session 的 commit
    随后就会真的撞唯一约束，从而走进重试分支。

    ⚠️ 不要改成"用 asyncio.gather 发两个真并发请求"：SQLite 的写锁会把它们串行化，
    第二个请求多半走 existing_same 正常分支、根本触发不到重试，用例会假绿。
    """
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.agent.models import UserLLMConfig
    from app.database import async_session, engine, init_db
    from app.main import app
    from app.models import User
    from app.services.auth import create_access_token

    await init_db()

    async with async_session() as db:
        user = User(username="settings-unique-t4", hashed_password="", display_name="t4")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        uid = user.id
        token = create_access_token({"sub": str(uid)})

    real_commit = AsyncSession.commit
    state = {"first": True}

    async def commit_with_race(self):
        if state["first"]:
            state["first"] = False
            async with async_session() as other:      # 模拟"另一个请求先提交了"
                other.add(UserLLMConfig(
                    user_id=uid, provider="openai", api_key_encrypted="",
                    base_url="https://raced.example/v1", model="raced-model",
                    is_active=False,
                ))
                await real_commit(other)
        return await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", commit_with_race)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.put(
            "/api/settings/llm/active",
            headers={"Authorization": f"Bearer {token}"},
            json={"provider": "openai", "api_key": "sk-t4-plain-key",
                  "base_url": "https://mine.example/v1", "model": "my-model"},
        )

    assert resp.status_code == 200, resp.text

    from sqlalchemy import text
    async with engine.begin() as conn:
        rows = (await conn.execute(text(
            "SELECT id, is_active, base_url, model FROM user_llm_configs "
            "WHERE user_id = :u"
        ), {"u": uid})).fetchall()

    assert len(rows) == 1, f"该用户应只有一条配置，实际 {[tuple(r) for r in rows]}"
    _, is_active, base_url, model = rows[0]
    assert is_active == 1
    assert base_url == "https://mine.example/v1", "重试分支应把已存在那条改成本次提交的值"
    assert model == "my-model"


async def test_put_active_retry_deactivates_other_active(isolated_db, monkeypatch):
    """T6：重试分支必须把"该用户另一条 active"置非 active，**且要在激活之前落库**。

    构造比 T4 更深的交错（≥3 个写者，真实可达但罕见）：
      - commit 钩子第一次被调用时注入一条**同 provider**（openai）的行 ⇒ 本 session 撞
        `uq_user_llm_configs_user_provider`、进入重试分支；
      - rollback 钩子（在真实 rollback **之后**）再注入一条**另一 provider**（deepseek）
        且 `is_active=True` 的行 ⇒ 此刻该用户已有一条 active。

    重试分支若(1)不把那条 deepseek 置非 active，或(2)置了却没在"激活 row"之前落库
    （SQLAlchemy 的 flush 按**主键升序**发送持久对象，两件事落在同一次 flush 时谁先
    落库由 id 决定），最后的 commit 都会撞部分唯一索引 `uq_user_llm_configs_active` ⇒ 500。
    所以这条用例同时守护"那段 loop 确实必要"与"必须 flush"。
    """
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.agent.models import UserLLMConfig
    from app.database import async_session, engine, init_db
    from app.main import app
    from app.models import User
    from app.services.auth import create_access_token

    await init_db()

    async with async_session() as db:
        user = User(username="settings-unique-t6", hashed_password="", display_name="t6")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        uid = user.id
        token = create_access_token({"sub": str(uid)})

    real_commit = AsyncSession.commit
    real_rollback = AsyncSession.rollback
    state = {"raced": False, "rolled": False}

    async def commit_with_race(self):
        if not state["raced"]:
            state["raced"] = True
            async with async_session() as other:      # 另一个请求先插入了同 provider 的行
                other.add(UserLLMConfig(
                    user_id=uid, provider="openai", api_key_encrypted="",
                    base_url="https://raced.example/v1", model="raced-model",
                    is_active=False,
                ))
                await real_commit(other)
        return await real_commit(self)

    async def rollback_then_race(self):
        await real_rollback(self)
        if not state["rolled"]:
            state["rolled"] = True
            async with async_session() as third:      # 第三个写者：另一 provider 且 active
                third.add(UserLLMConfig(
                    user_id=uid, provider="deepseek", api_key_encrypted="",
                    base_url="https://third.example/v1", model="third-model",
                    is_active=True,
                ))
                await real_commit(third)

    monkeypatch.setattr(AsyncSession, "commit", commit_with_race)
    monkeypatch.setattr(AsyncSession, "rollback", rollback_then_race)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.put(
            "/api/settings/llm/active",
            headers={"Authorization": f"Bearer {token}"},
            json={"provider": "openai", "api_key": "sk-t6-plain-key",
                  "base_url": "https://mine.example/v1", "model": "my-model"},
        )

    assert resp.status_code == 200, resp.text

    from sqlalchemy import text
    async with engine.begin() as conn:
        rows = (await conn.execute(text(
            "SELECT provider, is_active, base_url FROM user_llm_configs "
            "WHERE user_id = :u ORDER BY provider"
        ), {"u": uid})).fetchall()

    by_provider = {r[0]: (r[1], r[2]) for r in rows}
    assert set(by_provider) == {"openai", "deepseek"}, f"两个 provider 都该在，实际 {by_provider}"
    actives = [p for p, (a, _) in by_provider.items() if a == 1]
    assert actives == ["openai"], f"active 应恰为本次提交的 openai，实际 {actives}"
    assert by_provider["openai"][1] == "https://mine.example/v1"
