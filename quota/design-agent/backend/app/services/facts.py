# -*- coding: utf-8 -*-
"""从解析结果中抽取项目事实（规则版 P1）：项目名、机房、需求条目、表格调查行。"""
import json
import re
from dataclasses import dataclass

from .parsers import ParsedDocument

ROOM_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,16}(?:机房|机楼|IDC|数据中心))")
REQ_KEYWORDS = re.compile(
    r"(新增|扩容|替换|更换|拆除|搬迁|利旧|改配|上调|接入|上联|堆叠|"
    r"\d+\s*(?:台|套|块|个|组|条|架|路|PB|TB|GB|G|GE|10GE|40GE|100GE|U)|"
    r"机柜|机架|端口|光模块|服务器|交换机|存储|功耗|电源|用电|配置要求|建设内容)"
)
SURVEY_HEADER_HINTS = ("机房", "设备", "型号", "数量", "规模", "功耗", "功率", "机架", "机柜", "地址", "地市")
MAX_REQUIREMENTS = 40
MAX_SURVEY_ROWS = 150


@dataclass
class FactDraft:
    category: str
    name: str
    value: str
    evidence: str
    confidence: float = 0.6


def _clean_name(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0]
    stem = re.sub(r"[\\/]+", " ", stem)
    return stem.strip()[:120]


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"[\n；;。]+", text)
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p and p.strip()]


def extract_facts(parsed: ParsedDocument, filename: str) -> list[FactDraft]:
    facts: list[FactDraft] = []
    seen_req: set[str] = set()
    seen_rooms: set[str] = set()

    # 1) 项目名候选
    facts.append(FactDraft(
        category="project", name="项目名称候选", value=_clean_name(filename),
        evidence="filename", confidence=0.5,
    ))

    # 2) 需求条目（长文本块）
    req_count = 0
    for b in parsed.blocks:
        if b.block_type not in ("paragraph", "slide", "page"):
            continue
        for sent in _split_sentences(b.text):
            if len(sent) < 6 or len(sent) > 240:
                continue
            if not REQ_KEYWORDS.search(sent):
                continue
            if sent in seen_req:
                continue
            seen_req.add(sent)
            facts.append(FactDraft(
                category="requirement", name="需求/约束条目", value=sent,
                evidence=b.locator, confidence=0.55,
            ))
            req_count += 1
            if req_count >= MAX_REQUIREMENTS:
                break
        if req_count >= MAX_REQUIREMENTS:
            break

    # 3) 机房/地点
    texts = [b.text for b in parsed.blocks if b.block_type in ("paragraph", "slide", "page", "sheet_header", "sheet_row")]
    for t in texts:
        for m in ROOM_RE.finditer(t):
            room = m.group(1)
            if room in seen_rooms or len(room) > 20:
                continue
            seen_rooms.add(room)
            facts.append(FactDraft(
                category="site", name="机房/地点", value=room,
                evidence="text", confidence=0.5,
            ))
            if len(seen_rooms) >= 12:
                break
        if len(seen_rooms) >= 12:
            break
    # 把 site evidence 细化到首个命中的 block locator
    if len(facts) and seen_rooms:
        loc_by_room = {}
        for b in parsed.blocks:
            for m in ROOM_RE.finditer(b.text):
                loc_by_room.setdefault(m.group(1), b.locator)
        for f in facts:
            if f.category == "site" and f.value in loc_by_room:
                f.evidence = loc_by_room[f.value]

    # 4) 表格调查行：表头包含业务关键词的 sheet 逐行沉淀
    if parsed.kind == "spreadsheet":
        headers = {}
        for s in parsed.meta.get("sheets", []):
            if s.get("header_row") and s.get("columns"):
                headers[s["name"]] = " ".join(s["columns"].values())
        counts = {}
        for b in parsed.blocks:
            if b.block_type != "sheet_row":
                continue
            sheet = (b.meta or {}).get("sheet")
            hdr = headers.get(sheet, "")
            if not hdr or not any(h in hdr for h in SURVEY_HEADER_HINTS):
                continue
            cells = (b.meta or {}).get("cells") or {}
            if len(cells) < 2:
                continue
            counts[sheet] = counts.get(sheet, 0) + 1
            if counts[sheet] > MAX_SURVEY_ROWS:
                continue
            first_val = next(iter(cells.values()), "")
            facts.append(FactDraft(
                category="survey_item", name=(first_val or sheet)[:60],
                value=json.dumps(cells, ensure_ascii=False)[:1500],
                evidence=b.locator, confidence=0.65,
            ))
    return facts
