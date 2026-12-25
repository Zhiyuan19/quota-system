# -*- coding: utf-8 -*-
"""产出图纸的进程内缓存（P5 性能修复）。

问题：design-agent 的在线编辑接口此前每次请求都 `openpyxl.load_workbook(3.6MB 产出 xlsx)`，
实测单次 5.3~5.5 秒 —— 切工作表、点单元格、点校验都要等 5 秒，表现为"卡住没响应"。

本模块把「已打开的 openpyxl Workbook」「预览网格」「校验结果」按 changeset 缓存在进程内：
- 切表 / 点单元格：不再读盘，毫秒级
- 在线编辑保存后：复用同一个 Workbook 写盘，只清掉派生缓存（预览网格/校验/快照）
- 其他进程改了文件（mtime/size 变化）：自动重新加载，不会读到旧数据

注意：缓存的 Workbook 是可变对象，所有读写都走 `store.lock` 串行化；FastAPI 同步端点
在线程池里执行也安全。单进程单 worker 部署即可（uvicorn 目前就是单进程）。
"""
import copy
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Optional

import openpyxl


class _Entry:
    __slots__ = ("cid", "path", "mtime_ns", "size", "wb", "sheet_meta", "previews", "validation", "snapshot")

    def __init__(self, cid: str, path: Path):
        self.cid = cid
        self.path = path
        st = path.stat()
        self.mtime_ns = st.st_mtime_ns
        self.size = st.st_size
        self.wb = None
        self.sheet_meta = None
        self.previews: dict[Any, Any] = {}
        self.validation: Optional[dict] = None
        self.snapshot: dict[Any, Any] = {}


class WorkbookStore:
    def __init__(self, max_entries: int = 4):
        self.max_entries = max_entries
        self.lock = threading.RLock()
        self._entries: "OrderedDict[str, _Entry]" = OrderedDict()
        # 性能统计（便于诊断接口/测试断言缓存命中）
        self.stats = {"loads": 0, "hits": 0, "preview_builds": 0, "preview_hits": 0,
                      "validation_computes": 0, "validation_hits": 0, "snapshot_builds": 0, "snapshot_hits": 0,
                      "load_seconds_total": 0.0}

    def _fp_matches(self, e: _Entry, path: Path) -> bool:
        try:
            st = path.stat()
            return e.path == path and e.mtime_ns == st.st_mtime_ns and e.size == st.st_size
        except OSError:
            return False

    def _evict_if_needed(self):
        while len(self._entries) > self.max_entries:
            _, old = self._entries.popitem(last=False)
            try:
                if old.wb is not None:
                    old.wb.close()
            except Exception:
                pass

    def _load(self, cid: str, path: Path) -> _Entry:
        t0 = time.time()
        wb = openpyxl.load_workbook(path, data_only=False)
        meta = []
        for n in wb.sheetnames:
            ws = wb[n]
            meta.append({"name": n, "state": ws.sheet_state, "rows": ws.max_row, "cols": ws.max_column})
        e = _Entry(cid, path)
        e.wb = wb
        e.sheet_meta = meta
        self.stats["loads"] += 1
        self.stats["load_seconds_total"] += round(time.time() - t0, 3)
        self._entries[cid] = e
        self._entries.move_to_end(cid)
        self._evict_if_needed()
        return e

    def get(self, cid: str, path: Path | str) -> openpyxl.Workbook:
        """取缓存的 Workbook；文件不存在抛 FileNotFoundError。调用方无需 close。"""
        path = Path(path)
        with self.lock:
            if not path.is_file():
                raise FileNotFoundError(str(path))
            e = self._entries.get(cid)
            if e is not None and e.wb is not None and self._fp_matches(e, path):
                self.stats["hits"] += 1
                self._entries.move_to_end(cid)
                return e.wb
            e = self._load(cid, path)
            return e.wb

    def get_entry(self, cid: str, path: Path | str) -> _Entry:
        self.get(cid, path)
        return self._entries[cid]

    # ---------------------------------------------------------------- 编辑保存后同步
    def commit_saved(self, cid: str, path: Path | str, wb) -> None:
        """在线编辑已把 wb 写回 path：保留内存 Workbook，刷新指纹并清派生缓存。"""
        path = Path(path)
        with self.lock:
            e = self._entries.get(cid)
            if e is None or e.wb is not wb:
                # 非缓存对象写入：直接失效即可，下次访问重新加载
                self.invalidate(cid)
                return
            st = path.stat()
            e.mtime_ns = st.st_mtime_ns
            e.size = st.st_size
            e.previews.clear()
            e.validation = None
            e.snapshot.clear()
            self._entries.move_to_end(cid)

    def invalidate(self, cid: str) -> None:
        with self.lock:
            e = self._entries.pop(cid, None)
            if e is not None:
                try:
                    if e.wb is not None:
                        e.wb.close()
                except Exception:
                    pass

    def invalidate_derived(self, cid: str) -> None:
        with self.lock:
            e = self._entries.get(cid)
            if e is not None:
                e.previews.clear()
                e.validation = None
                e.snapshot.clear()

    # ---------------------------------------------------------------- 派生缓存
    def preview(self, cid: str, path: Path | str, key: tuple, builder: Callable[[Any], Any]) -> Any:
        with self.lock:
            e = self.get_entry(cid, path)
            if key in e.previews:
                self.stats["preview_hits"] += 1
                return copy.deepcopy(e.previews[key])
            data = builder(e)
            e.previews[key] = data
            self.stats["preview_builds"] += 1
            return copy.deepcopy(data)

    def validation(self, cid: str, path: Path | str, builder: Callable[[Any], Optional[dict]]) -> Optional[dict]:
        with self.lock:
            e = self.get_entry(cid, path)
            if e.validation is not None:
                self.stats["validation_hits"] += 1
                return copy.deepcopy(e.validation)
            data = builder(e)
            if data is not None:
                e.validation = data
                self.stats["validation_computes"] += 1
            return copy.deepcopy(data)

    def put_validation(self, cid: str, path: Path | str, data: dict) -> None:
        with self.lock:
            try:
                e = self.get_entry(cid, path)
                e.validation = data
            except Exception:
                pass

    def snapshot(self, cid: str, path: Path | str, key: tuple, builder: Callable[[Any], Any]) -> Any:
        with self.lock:
            e = self.get_entry(cid, path)
            if key in e.snapshot:
                self.stats["snapshot_hits"] += 1
                return copy.deepcopy(e.snapshot[key])
            data = builder(e)
            e.snapshot[key] = data
            self.stats["snapshot_builds"] += 1
            return copy.deepcopy(data)

    def clear_all(self):
        with self.lock:
            for cid in list(self._entries):
                self.invalidate(cid)


# 全局单例（create_app 时也可绑定到 app.state.workbook_store，测试里共用同一个即可）
workbook_store = WorkbookStore()
