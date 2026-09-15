"""quota-search 必须同时匹配项目名称与定额编号。

现状（D1）：docstring 写着"匹配项目名称或定额编号"，实现只有 `QuotaEntry.name.like(...)`
—— 用定额编号搜不到。用户很可能按编号检索，故补齐并与 docstring 对齐。
"""
import asyncio


def test_search_matches_quota_no():
    asyncio.run(_search_matches_quota_no())


async def _search_matches_quota_no():
    from app.api.budget_entries import quota_search
    from app.database import async_session, init_db
    from app.models import QuotaEntry

    await init_db()
    async with async_session() as db:
        db.add_all([
            QuotaEntry(book="TSY", quota_no="TSY3-031", name="安装低端局域网交换机",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
            QuotaEntry(book="TSY", quota_no="TSY3-999", name="别的项目",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        hits = await quota_search(q="TSY3-031", budget_type="construction",
                                  limit=30, db=db)
        names = [h.quota_name for h in hits]
        assert "安装低端局域网交换机" in names, "按定额编号搜不到（D1 未修复）"
        assert [h.quota_no for h in hits] == ["TSY3-031"], "应只命中该定额编号"
