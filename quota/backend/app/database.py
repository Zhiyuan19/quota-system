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


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # ── 轻量迁移：新增字段 ──
    async with engine.begin() as conn:
        def _migrate(conn):
            tables = [row[0] for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()]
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
        await conn.run_sync(_migrate)
