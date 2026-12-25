"""装架图 sheet 缓存 —— 一次读全部 sheet，多个分析步骤/线程共享。

为什么需要它：原先每个分析步骤都自己 `pd.read_excel(filepath, sheet_name=sn)`
逐张打开（机房推断 2 遍 + 接口板 1 遍 + ODF 1 遍）。pandas 每调一次都会重新打开整个
工作簿，115 张表的图纸（18.8 MB）光读表就要 20 s+/遍。

`pd.read_excel(path, sheet_name=None)` 只打开一次工作簿、一轮读完所有 sheet，
实测 24.4 s → 3.9 s（老装架图 9.1 s → 1.7 s）。这里再按 (路径, mtime, size) 缓存，
并做「单飞」：并行步骤同时要同一张图纸时，只有一个线程真读，其余等它读完直接复用。

注意：返回的 DataFrame 只读使用，不要原地修改（缓存会被后续步骤复用）。
"""
from __future__ import annotations

import threading
from pathlib import Path

import pandas as pd

_MAX_ENTRIES = 2
_cache: dict[tuple, dict[str, pd.DataFrame]] = {}
_order: list[tuple] = []
_loading: dict[tuple, threading.Event] = {}
_lock = threading.Lock()


def _key(filepath: str) -> tuple:
    p = Path(filepath)
    try:
        st = p.stat()
        return (str(p.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(p), 0, 0)


def _read_all(filepath: str) -> dict[str, pd.DataFrame]:
    try:
        # 关键：sheet_name=None → 只打开工作簿一次
        return pd.read_excel(filepath, sheet_name=None, header=None)
    except Exception:
        # 个别 sheet 结构异常时整体读会失败，退回逐张读（保持可用性）
        sheets: dict[str, pd.DataFrame] = {}
        try:
            names = list(pd.ExcelFile(filepath).sheet_names)
        except Exception:
            return {}
        for sn in names:
            try:
                sheets[sn] = pd.read_excel(filepath, sheet_name=sn, header=None)
            except Exception:
                continue
        return sheets


def load_sheets(filepath: str) -> dict[str, pd.DataFrame]:
    """读入全部 sheet（header=None，与各分析步骤的既有用法一致），带缓存 + 单飞。"""
    key = _key(filepath)

    with _lock:
        cached = _cache.get(key)
        if cached is not None:
            return cached
        ev = _loading.get(key)
        owner = ev is None
        if owner:
            ev = threading.Event()
            _loading[key] = ev

    if not owner:
        # 别人正在读同一个文件 → 等它读完直接拿结果，不重复读
        ev.wait()
        with _lock:
            return _cache.get(key, {})

    try:
        sheets = _read_all(filepath)
    finally:
        with _lock:
            _cache[key] = sheets
            _order.append(key)
            while len(_order) > _MAX_ENTRIES:
                _cache.pop(_order.pop(0), None)
            _loading.pop(key, None)
            ev.set()
    return sheets


def clear_cache() -> None:
    """测试/调试用：清空缓存。"""
    with _lock:
        _cache.clear()
        _order.clear()
        _loading.clear()
