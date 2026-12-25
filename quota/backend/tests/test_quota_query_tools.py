"""定额查询工具的两条契约。

1. `quota_search_quota`：按关键词直接搜定额库 —— 「库里有哪些 XX 定额」必须能答出来，
   不能因为设备映射里没有就下结论说库里没有。
2. `quota_query_mapping`：带 equipment_type/grade 过滤时 SQL 必须正确。
   原先拼接用了 `" AND " + ...`，生成 `FROM equipment_mappings AND ...`，
   报 `OperationalError: near "AND": syntax error`，LLM 只能改成逐条扫描，
   结论因此跑偏（把「有 TXL7 光分路器定额」说成「库里没有」）。
"""
import json
import sqlite3
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "app/agent/hermes"))

from tools.quota import quota_query  # noqa: E402


def _make_db(tmp_path) -> Path:
    db = tmp_path / "quota.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE quota_entries (
        id INTEGER PRIMARY KEY, category_id INTEGER, book TEXT, quota_no TEXT,
        name TEXT, unit TEXT, skilled_labor_days REAL, unskilled_labor_days REAL, "index" INTEGER)""")
    conn.execute("""CREATE TABLE quota_machines (
        id INTEGER PRIMARY KEY, quota_id INTEGER, quota_no TEXT, machine_no INTEGER,
        machine_name TEXT, unit TEXT, quantity REAL, unit_price REAL, fee_type TEXT)""")
    conn.execute("""CREATE TABLE equipment_mappings (
        id INTEGER PRIMARY KEY, equipment_type TEXT, grade TEXT, conditions TEXT,
        process_name TEXT, quota_no TEXT, unit TEXT, per_device REAL, factor REAL,
        step_type TEXT, is_demolition INTEGER, sort_order INTEGER)""")

    conn.executemany(
        "INSERT INTO quota_entries (book,quota_no,name,unit,skilled_labor_days,unskilled_labor_days) "
        "VALUES (?,?,?,?,?,?)",
        [
            ("第4册", "TXL7-028", "机架（箱）内安装光分路器 安装高度 1.5m 以下", "台", 0.2, 0.0),
            ("第4册", "TXL7-031", "光分路器本机测试① 1:2", "套", 0.16, 0.0),
            ("第2册", "TSY3-031", "安装低端局域网交换机", "台", 0.95, 0.0),
            ("第2册", "TSY3-036", "安装调测集线器", "台", 0.3, 0.0),
        ],
    )
    conn.executemany(
        "INSERT INTO equipment_mappings (equipment_type, grade, quota_no, unit, per_device, factor, step_type, is_demolition, sort_order) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        [
            ("switch", "low", "TSY3-031", "台", 1.0, 1.0, "install", 0, 1),
            ("switch", "high", "TSY3-032", "台", 1.0, 1.0, "install", 0, 2),
            ("server", "high", "TSY3-021", "台", 1.0, 1.0, "install", 0, 3),
        ],
    )
    conn.commit()
    conn.close()
    return tmp_path


def test_search_quota_by_keyword(tmp_path, monkeypatch):
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._search_quota({"keyword": "分路器"}))
    assert out["ok"] is True
    assert out["total"] == 2
    nos = {i["quota_no"] for i in out["items"]}
    assert nos == {"TXL7-028", "TXL7-031"}
    # 册别必须带出来，用户要按册核对
    assert {i["book"] for i in out["items"]} == {"第4册"}


def test_search_quota_by_quota_no(tmp_path, monkeypatch):
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._search_quota({"keyword": "TSY3-036"}))
    assert out["count"] == 1
    assert out["items"][0]["name"].startswith("安装调测集线器")


def test_search_quota_empty_hits_has_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._search_quota({"keyword": "不存在的物料"}))
    assert out["count"] == 0
    assert "hint" in out


def test_search_quota_with_machines(tmp_path, monkeypatch):
    tmp = _make_db(tmp_path)
    conn = sqlite3.connect(tmp / "quota.db")
    conn.execute(
        "INSERT INTO quota_machines (quota_no,machine_no,machine_name,unit,quantity,unit_price,fee_type) "
        "VALUES ('TXL7-031',1,'光源','台班',0.25,120,'instrument')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(quota_query, "DATA_DIR", tmp)
    out = json.loads(quota_query._search_quota({"keyword": "本机测试", "with_machines": True}))
    assert out["items"][0]["machines"][0]["machine_name"] == "光源"


def test_query_mapping_with_filters_has_valid_sql(tmp_path, monkeypatch):
    """带 equipment_type 过滤时不能拼出 `FROM equipment_mappings AND ...`。"""
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._query_mappings({"equipment_type": "switch"}))
    assert out["ok"] is True
    assert out["count"] == 2
    assert {r["quota_no"] for r in out["results"]} == {"TSY3-031", "TSY3-032"}


def test_query_mapping_equipment_type_and_grade(tmp_path, monkeypatch):
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._query_mappings({"equipment_type": "switch", "grade": "low"}))
    assert out["count"] == 1
    assert out["results"][0]["quota_no"] == "TSY3-031"


def test_query_mapping_no_filter_returns_all(tmp_path, monkeypatch):
    monkeypatch.setattr(quota_query, "DATA_DIR", _make_db(tmp_path))
    out = json.loads(quota_query._query_mappings({}))
    assert out["count"] == 3
