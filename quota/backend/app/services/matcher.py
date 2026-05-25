"""
定额匹配引擎 - 三级匹配策略
一级：精确映射（MappingRule）
二级：关键词搜索
三级：LLM 语义匹配
"""
from typing import List, Optional
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import MappingRule, QuotaEntry, ProjectItem, ItemMatch


async def quick_match(
    item: ProjectItem, session: AsyncSession
) -> List[tuple[QuotaEntry, float, str]]:
    """
    一级匹配：在映射规则表中查找
    返回 (QuotaEntry, confidence, reason) 列表
    """
    name = item.source_name.strip()
    result = await session.execute(
        select(MappingRule).where(MappingRule.source_name == name)
    )
    rules = result.scalars().all()

    matches = []
    for rule in rules:
        quota = await session.get(QuotaEntry, rule.quota_id)
        if quota:
            matches.append((quota, rule.confidence, f"映射规则匹配 (置信度{rule.confidence})"))
    return matches


async def keyword_match(
    item: ProjectItem, session: AsyncSession, top_k: int = 5
) -> List[tuple[QuotaEntry, float, str]]:
    """
    二级匹配：关键词模糊匹配
    从物料名称中提取关键词，在定额库中搜索
    """
    name = item.source_name
    spec = item.specification if item.specification else ""

    # 简单分词：按常见分隔符切分
    import re
    tokens = re.split(r'[\s,，、/／()（）（）\[\]【】\-\u4e00-\u9fff]+', name)
    tokens = [t for t in tokens if len(t) >= 2]

    # 同时提取中文关键词（单个词）
    chinese_words = re.findall(r'[\u4e00-\u9fff]{2,}', name + spec)
    keywords = list(set(tokens + chinese_words))

    # 按关键词搜索定额名称
    matches = []
    for kw in keywords[:10]:  # 最多10个关键词
        result = await session.execute(
            select(QuotaEntry).where(QuotaEntry.name.like(f"%{kw}%"))
        )
        for quota in result.scalars().all():
            matches.append(quota)

    # 去重并按匹配度排序
    seen = set()
    unique = []
    for quota in matches:
        if quota.id not in seen:
            seen.add(quota.id)
            # 计算简单匹配度：关键词命中数
            score = sum(1 for kw in keywords if kw in quota.name)
            unique.append((quota, score / max(len(keywords), 1),
                          f"关键词匹配: 命中{score}个关键词"))

    unique.sort(key=lambda x: x[1], reverse=True)
    return unique[:top_k]


async def llm_match(
    item: ProjectItem, session: AsyncSession, top_k: int = 3
) -> List[tuple[QuotaEntry, float, str]]:
    """
    三级匹配：调用 LLM 进行语义匹配
    """
    from app.config import OPENAI_API_KEY, LLM_MODEL, LLM_MATCH_ENABLED, OPENAI_BASE_URL

    if not LLM_MATCH_ENABLED or not OPENAI_API_KEY:
        return []

    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL or None)

        # 获取所有定额列表的摘要
        result = await session.execute(
            select(QuotaEntry.quota_no, QuotaEntry.name, QuotaEntry.book, QuotaEntry.unit)
            .order_by(QuotaEntry.id).limit(2000)
        )
        all_quotas = result.all()

        # 分批发送给 LLM
        quota_summary = "\n".join(
            [f"{q.quota_no} | {q.book} | {q.name} | 单位:{q.unit}" for q in all_quotas]
        )

        prompt = f"""你是通信工程概预算专家。请根据输入的物料/设备名称，从以下定额库中找出最匹配的定额条目。

物料名称: {item.source_name}
规格型号: {item.specification}
数量: {item.quantity} {item.unit}

定额库（定额编号 | 册名 | 名称 | 单位）:
{quota_summary}

请返回最匹配的1-3条定额，格式为JSON数组，每个元素包含:
- quota_no: 定额编号
- confidence: 0-1之间的置信度
- reason: 匹配理由（中文）

只返回JSON数组，不要其他文字。"""

        response = await client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=500,
        )

        content = response.choices[0].message.content.strip()

        # 解析 JSON
        import json
        import re
        json_str = re.search(r'\[.*\]', content, re.DOTALL)
        if json_str:
            result = json.loads(json_str.group())
        else:
            result = json.loads(content)

        matches = []
        for r in result:
            q_result = await session.execute(
                select(QuotaEntry).where(QuotaEntry.quota_no == r["quota_no"])
            )
            quota = q_result.scalar_one_or_none()
            if quota:
                matches.append((quota, r.get("confidence", 0.5), r.get("reason", "")))

        return matches[:top_k]

    except Exception as e:
        print(f"LLM匹配失败: {e}")
        return []


async def match_item(
    item: ProjectItem, session: AsyncSession
) -> List[ItemMatch]:
    """对单个物料条目执行三级匹配"""
    from app.services.budget import create_item_match

    # 清空旧匹配结果
    old = await session.execute(
        select(ItemMatch).where(ItemMatch.item_id == item.id)
    )
    for m in old.scalars().all():
        await session.delete(m)
    await session.flush()

    # 一级：精确映射
    result = await quick_match(item, session)
    if result:
        for quota, conf, reason in result:
            im = create_item_match(item, quota, conf, reason)
            session.add(im)
        await session.flush()
        return await get_item_matches(item, session)

    # 二级：关键词
    result = await keyword_match(item, session)
    if result:
        for quota, conf, reason in result:
            im = create_item_match(item, quota, conf, reason)
            session.add(im)
        await session.flush()
        return await get_item_matches(item, session)

    # 三级：LLM
    result = await llm_match(item, session)
    for quota, conf, reason in result:
        im = create_item_match(item, quota, conf, reason)
        session.add(im)
    await session.flush()

    return await get_item_matches(item, session)


async def get_item_matches(item: ProjectItem, session: AsyncSession) -> List[ItemMatch]:
    result = await session.execute(
        select(ItemMatch).where(ItemMatch.item_id == item.id)
        .order_by(ItemMatch.confidence.desc())
    )
    return result.scalars().all()
