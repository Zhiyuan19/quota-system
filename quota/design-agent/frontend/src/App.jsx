import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createUniverInstance, disposeUniver } from './univer.js';
import AgentChatDock from './AgentChatDock.jsx';

const CMD_SET_RANGE_VALUES = 'sheet.command.set-range-values';
const CMD_CLEAR_CONTENT = 'sheet.command.clear-selection-content';
const CMD_SET_SELECTIONS = 'sheet.operation.set-selections';
const CMD_UNDO = 'univer.command.undo';
const CMD_REDO = 'univer.command.redo';

const api = async (url, opts = {}) => {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail || JSON.stringify(j); } catch (e) { /* ignore */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

function colLetter(col0) {
  let s = '';
  let n = col0;
  while (n >= 0) {
    s = String.fromCharCode(65 + (n % 26)) + s;
    n = Math.floor(n / 26) - 1;
  }
  return s;
}
const coordOf = (row0, col0) => `${colLetter(col0)}${row0 + 1}`;

const expandRange = (range) => {
  if (!range) return [];
  const r0 = range.startRow ?? range.row;
  const r1 = range.endRow ?? r0;
  const c0 = range.startColumn ?? range.col;
  const c1 = range.endColumn ?? c0;
  if (![r0, r1, c0, c1].every((n) => Number.isInteger(n))) return [];
  const cells = [];
  for (let r = r0; r <= r1; r += 1) for (let c = c0; c <= c1; c += 1) cells.push({ row: r, col: c });
  return cells;
};
const matrixCells = (matrix) => {
  if (!matrix || typeof matrix !== 'object' || Array.isArray(matrix)) return [];
  const cells = [];
  for (const [rowKey, cols] of Object.entries(matrix)) {
    if (!cols || typeof cols !== 'object' || Array.isArray(cols)) return [];
    for (const colKey of Object.keys(cols)) {
      const row = Number(rowKey);
      const col = Number(colKey);
      if (!Number.isInteger(row) || !Number.isInteger(col)) return [];
      cells.push({ row, col });
    }
  }
  return cells;
};
const cellsOfCommand = (params) => {
  if (!params) return [];
  if (Array.isArray(params.ranges) && params.ranges.length) return params.ranges.flatMap(expandRange);
  if (params.range) {
    const cells = expandRange(params.range);
    if (cells.length) return cells;
  }
  return matrixCells(params.value);
};

function buildBaseline(snapshot) {
  const base = new Map();
  const formulas = new Set();
  const idToName = new Map();
  for (const [sid, sheet] of Object.entries(snapshot?.sheets || {})) {
    idToName.set(sid, sheet.name);
    for (const [r, cols] of Object.entries(sheet.cellData || {})) {
      for (const [c, cell] of Object.entries(cols || {})) {
        const key = `${sheet.name}!${coordOf(Number(r), Number(c))}`;
        const hasF = cell.f !== undefined && cell.f !== null && cell.f !== '';
        if (hasF) formulas.add(key);
        base.set(key, { v: cell.v ?? null, f: cell.f || null });
      }
    }
  }
  return { base, formulas, idToName };
}

const normVal = (v) => (v === undefined || v === null || v === '' ? null : v);

function collectDirtyFromUniver(univerAPI, snapshot, base, formulas) {
  const dirty = new Map();
  const wb = univerAPI?.getActiveWorkbook?.();
  if (!wb || !snapshot) return dirty;
  for (const sid of snapshot.sheetOrder || []) {
    const sh = snapshot.sheets?.[sid];
    if (!sh) continue;
    const fws = wb.getSheetByName?.(sh.name);
    if (!fws) continue;
    const maxR = Math.min(sh.rowCount || 0, 300);
    const maxC = Math.min(sh.columnCount || 0, 80);
    if (!maxR || !maxC) continue;
    let values;
    try { values = fws.getRange(0, 0, maxR, maxC).getValues(); } catch (e) { continue; }
    for (let r = 0; r < maxR; r += 1) {
      const row = values?.[r];
      if (!row) continue;
      for (let c = 0; c < maxC; c += 1) {
        const coord = coordOf(r, c);
        const key = `${sh.name}!${coord}`;
        if (formulas.has(key)) continue;
        const cur = normVal(row[c]);
        const b = base.get(key);
        if (b) {
          if (cur !== normVal(b.v)) dirty.set(key, { sheet: sh.name, coord, value: cur });
        } else if (cur !== null) {
          dirty.set(key, { sheet: sh.name, coord, value: cur });
        }
      }
    }
  }
  return dirty;
}

const badgeCls = (st) => {
  const s = String(st || '沿用');
  if (s.includes('新增')) return 'badge st-new';
  if (s.includes('改配') || s.includes('扩容')) return 'badge st-chg';
  if (s.includes('搬迁')) return 'badge st-move';
  if (s.includes('编辑')) return 'badge st-edit';
  return 'badge st-base';
};
const fmtState = (st) => {
  if (!st) return '(空)';
  if (st.formula) return st.formula;
  if (st.value === null || st.value === undefined || st.value === '') return '(空)';
  return typeof st.value === 'string' ? st.value : JSON.stringify(st.value);
};

const DIFF_KIND_LABEL = {
  device_summary: '设备规格 / 设备清单（汇总）', rack_device: '机柜设备 / 功耗表 / 引用表',
  rack_slot: '机柜正视图机位', port: '分类型端口表', link: '布线表', material: '耗材表', change_log: '变更日志',
};
function renderDiffHtml(d) {
  const t = d.totals || {};
  const b = d.baseline || {};
  const c = d.current || {};
  let html = `<div class="stat-row">
    <span class="pos">新增<b>${t.added || 0}</b></span>
    <span>修改<b>${t.changed || 0}</b></span>
    <span>删除<b>${t.removed || 0}</b></span>
    <span>在线编辑<b>${d.online_edits_count || 0}</b></span>
    <span>基线<b>${b.devices || 0}</b>设备 · <b>${b.rack_devices || 0}</b>机柜设备 · <b>${b.rack_slots || 0}</b>机位 · <b>${b.ports || 0}</b>端口 · <b>${b.links || 0}</b>布线</span>
    <span>当前<b>${c.devices || 0}</b>设备 · <b>${c.rack_devices || 0}</b>机柜设备 · <b>${c.rack_slots || 0}</b>机位 · <b>${c.ports || 0}</b>端口 · <b>${c.links || 0}</b>布线</span>
  </div>`;
  if (!(d.groups || []).length) html += '<div class="empty-note">该变更集与基线无差异（或仅做基线重建）。</div>';
  for (const g of d.groups || []) {
    const title = DIFF_KIND_LABEL[g.kind] || g.kind;
    const rows = [];
    for (const it of g.added || []) {
      if (g.kind === 'change_log') {
        rows.push(`<div class="diff-item"><div class="d-title">[日志 ${esc(it.date || '')}] ${esc(it.summary || '')}</div><div class="d-cite">${esc((it.citations || []).join('；'))}</div></div>`);
      } else {
        rows.push(`<div class="diff-item"><div class="d-title"><span class="badge st-new">新增</span> ${esc(it.title)}</div><div class="d-cite">${esc((it.citations || []).join('；'))}</div></div>`);
      }
    }
    for (const it of g.removed || []) rows.push(`<div class="diff-item"><div class="d-title"><span class="badge st-base">删除</span> ${esc(it.title)}</div><div class="d-cite">${esc((it.citations || []).join('；'))}</div></div>`);
    for (const it of g.changed || []) {
      const chg = (it.changed || []).map((x) => `  ${x.label}：${JSON.stringify(x.old)} → ${JSON.stringify(x.new)}`).join('\n');
      rows.push(`<div class="diff-item"><div class="d-title"><span class="badge st-chg">修改</span> ${esc(it.title)}</div><div class="d-chg">${esc(chg)}</div><div class="d-cite">${esc((it.citations || []).join('；'))}</div></div>`);
    }
    html += `<div class="diff-group"><h4>${esc(title)}<span class="cnt">+${g.counts.added} · ~${g.counts.changed}${g.counts.removed ? ` · -${g.counts.removed}` : ''}</span></h4>${rows.join('')}</div>`;
  }
  return html;
}
function renderValidationHtml(v) {
  const s = v.summary || {};
  const rows = (v.checks || []).map((c) => {
    const cls = c.status === 'fail' ? 'err' : c.status === 'warn' ? 'warn' : 'ok';
    const label = c.status === 'fail' ? '错误' : c.status === 'warn' ? '告警' : '通过';
    const detail = (c.details || []).length ? `<div class="c-detail">${esc(c.details.slice(0, 10).join('\n'))}${c.details.length > 10 ? '\n…' : ''}</div>` : '';
    return `<div class="check-item"><span class="status" style="width:52px;flex:none"><i class="dot ${cls}"></i>${label}</span>
      <div class="c-main"><div class="c-title">${esc(c.title)} <span style="font-weight:400;color:var(--faint)">${esc(c.id)}${c.sheet ? ` · ${esc(c.sheet)}` : ''}</span></div>
      <div class="c-msg">${esc(c.message)}</div>${detail}</div></div>`;
  }).join('');
  return `<div class="stat-row">
    <span>${esc(v.label || '校验')} · 范围 ${esc(v.scope || '-')}</span>
    <span class="ok">通过<b>${s.passed || 0}</b></span>
    <span>告警<b>${s.warnings || 0}</b></span>
    <span class="pos">错误<b>${s.errors || 0}</b></span>
    <span>在线编辑<b>${v.online_edits_count || 0}</b></span>
    <span class="${v.ok ? 'ok' : 'pos'}">${v.ok ? '整体通过' : '存在错误'}</span>
  </div>${rows}`;
}

export default function App() {
  const params = new URLSearchParams(window.location.search);
  const cid = params.get('cid') || '';
  const projectParam = params.get('project') || '';

  const [snapshot, setSnapshot] = useState(null);
  const [meta, setMeta] = useState({ output_name: '', name: '', project_id: projectParam, skipped_sheets: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dirtyCount, setDirtyCount] = useState(0);
  const [selected, setSelected] = useState(null);
  const [cellLoading, setCellLoading] = useState(false);
  const [panel, setPanel] = useState(null);
  const [toast, setToast] = useState('');
  const [buildKey, setBuildKey] = useState(0);
  const [chatOpen, setChatOpen] = useState(() => localStorage.getItem('da_editor_chat_open') !== '0');
  const [sideOpen, setSideOpen] = useState(() => localStorage.getItem('da_editor_side_open') !== '0');

  const containerRef = useRef(null);
  const univerRef = useRef(null);
  const apiRef = useRef(null);
  const baselineRef = useRef(new Map());
  const formulaRef = useRef(new Set());
  const idToNameRef = useRef(new Map());
  const snapshotRef = useRef(null);
  const activeSheetRef = useRef(null);
  const selectedRef = useRef({ sheet: null, coord: null });
  const dirtyRef = useRef(new Map());
  const refreshCellRef = useRef(null);
  const timerRef = useRef(null);
  const toastTimerRef = useRef(null);
  const cellSeqRef = useRef(0);

  const showToast = useCallback((msg, ms = 2600) => {
    setToast(msg);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => setToast(''), ms);
  }, []);

  const refreshCell = useCallback(async (sheet, coord) => {
    if (!cid || !sheet || !coord) return;
    const seq = ++cellSeqRef.current;
    setCellLoading(true);
    try {
      const d = await api(`/api/changesets/${cid}/cell?sheet=${encodeURIComponent(sheet)}&coord=${encodeURIComponent(coord)}`);
      if (seq === cellSeqRef.current) setSelected(d);
    } catch (e) {
      if (seq === cellSeqRef.current) setSelected(null);
    } finally {
      if (seq === cellSeqRef.current) setCellLoading(false);
    }
  }, [cid]);
  useEffect(() => { refreshCellRef.current = refreshCell; }, [refreshCell]);

  const loadSnapshot = useCallback(async (keepActive = true) => {
    const [cs, snapRes] = await Promise.all([
      api(`/api/changesets/${cid}`),
      api(`/api/changesets/${cid}/univer-snapshot?t=${Date.now()}`),
    ]);
    if (keepActive && selectedRef.current.sheet) activeSheetRef.current = selectedRef.current.sheet;
    setMeta({
      output_name: snapRes.output_name || cs.output_name || '',
      name: cs.name || '',
      project_id: cs.project_id || projectParam,
      skipped_sheets: snapRes.skipped_sheets || [],
      edits_count: snapRes.edits_count || 0,
    });
    snapshotRef.current = snapRes.snapshot;
    setSnapshot(snapRes.snapshot);
    return snapRes;
  }, [cid, projectParam]);

  useEffect(() => {
    if (!cid) { setError('缺少 changeset id（URL 需带 ?cid=...）'); setLoading(false); return; }
    let cancelled = false;
    (async () => {
      try {
        await loadSnapshot(false);
        if (!cancelled) setLoading(false);
      } catch (e) {
        if (!cancelled) { setError(`加载图纸快照失败：${e.message}`); setLoading(false); }
      }
    })();
    return () => { cancelled = true; };
  }, [cid, loadSnapshot]);

  // ------------------------------------------------------------ Univer 实例生命周期
  useEffect(() => {
    if (!snapshot || !containerRef.current) return undefined;
    let disposed = false;
    setReady(false);
    let univer;
    let univerAPI;
    const disposables = [];
    const snap = snapshot;
    const { base, formulas, idToName } = buildBaseline(snap);
    baselineRef.current = base;
    formulaRef.current = formulas;
    idToNameRef.current = idToName;
    dirtyRef.current = new Map();
    setDirtyCount(0);

    try {
      const inst = createUniverInstance(containerRef.current, snap);
      univer = inst.univer;
      univerAPI = inst.univerAPI;
    } catch (e) {
      console.error('[Univer] 初始化失败', e);
      setError(`Univer 初始化失败：${e.message}`);
      return undefined;
    }
    univerRef.current = univer;
    apiRef.current = univerAPI;
    const wb = univerAPI.getActiveWorkbook?.();
    const exposeDebug = new URLSearchParams(window.location.search).has('debug');
    if (exposeDebug) { window.__univerAPI = univerAPI; window.__univer = univer; }

    // 默认打开有数据的「设备清单」，避免首屏停在空白的「组网」表
    try {
      const sheetNames = Object.values(snap.sheets || {}).map((x) => x.name);
      const initialName = activeSheetRef.current
        || (sheetNames.includes('设备清单') ? '设备清单' : sheetNames.find((n) => n !== '平面图') || sheetNames[0]);
      if (initialName) wb?.getSheetByName?.(initialName)?.activate?.();
    } catch (e) { /* ignore */ }

    const sheetNameOfParams = (p) => {
      const sub = p?.subUnitId || p?.unitId;
      if (sub) {
        if (idToNameRef.current.has(sub)) return idToNameRef.current.get(sub);
        if (snap.sheets?.[sub]) return snap.sheets[sub].name;
        try {
          const n = univerAPI.getActiveWorkbook?.()?.getSheetBySheetId?.(sub)?.getSheetName?.();
          if (n) return n;
        } catch (e) { /* ignore */ }
      }
      try { return univerAPI.getActiveWorkbook?.()?.getActiveRange?.()?.getSheetName?.() || ''; } catch (e) { return ''; }
    };
    const touchesFormula = (p) => {
      const sheetName = sheetNameOfParams(p);
      if (!sheetName) return false;
      return cellsOfCommand(p).some(({ row, col }) => formulaRef.current.has(`${sheetName}!${coordOf(row, col)}`));
    };
    const scanDirty = () => {
      if (disposed) return;
      try {
        const d = collectDirtyFromUniver(univerAPI, snap, baselineRef.current, formulaRef.current);
        dirtyRef.current = d;
        setDirtyCount(d.size);
      } catch (e) { /* ignore scan errors */ }
    };
    const readSelection = () => {
      if (disposed) return;
      try {
        const range = univerAPI.getActiveWorkbook?.()?.getActiveRange?.();
        if (!range) return;
        const sheetName = range.getSheetName?.();
        const row = range.getRow?.();
        const col = range.getColumn?.();
        if (!sheetName || !Number.isInteger(row) || !Number.isInteger(col)) return;
        const coord = coordOf(row, col);
        activeSheetRef.current = sheetName;
        if (selectedRef.current.sheet !== sheetName || selectedRef.current.coord !== coord) {
          selectedRef.current = { sheet: sheetName, coord };
          refreshCellRef.current?.(sheetName, coord);
        }
      } catch (e) { /* ignore */ }
    };
    const schedule = (delay = 60) => {
      if (disposed) return;
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => { scanDirty(); readSelection(); }, delay);
    };
    const beforeHandler = (event) => {
      const id = event?.id;
      if (id === CMD_SET_RANGE_VALUES || id === CMD_CLEAR_CONTENT) {
        if (touchesFormula(event?.params)) {
          // 公式单元格默认只读保护（与后端 allow_formula 契约一致）
          event.cancel = true;
          showToast('公式单元格默认只读（保护公式链）；可直接编辑普通数值/文本单元格', 2800);
          return;
        }
      }
    };
    const afterHandler = (event) => {
      const id = event?.id;
      if (id === CMD_SET_RANGE_VALUES || id === CMD_CLEAR_CONTENT || id === CMD_SET_SELECTIONS
        || id === CMD_UNDO || id === CMD_REDO) {
        schedule(id === CMD_SET_SELECTIONS ? 30 : 80);
      }
    };
    try {
      disposables.push(univerAPI.addEvent(univerAPI.Event.BeforeCommandExecute, beforeHandler));
      disposables.push(univerAPI.addEvent(univerAPI.Event.CommandExecuted, afterHandler));
      disposables.push(univerAPI.addEvent(univerAPI.Event.ActiveSheetChanged, () => schedule(40)));
      if (wb?.onSelectionChange) disposables.push(wb.onSelectionChange(() => schedule(30)));
    } catch (e) { /* events optional */ }

    // 首帧后恢复选区刷新
    setTimeout(() => {
      if (disposed) return;
      setReady(true);
      readSelection();
      // 若之前已选中某格（保存/放弃重建后），按当前活动格再刷新一次
      if (selectedRef.current.sheet) refreshCellRef.current?.(selectedRef.current.sheet, selectedRef.current.coord);
    }, 160);

    return () => {
      disposed = true;
      if (timerRef.current) clearTimeout(timerRef.current);
      for (const d of disposables) { try { d?.dispose?.(); } catch (e) { /* ignore */ } }
      if (exposeDebug) { try { delete window.__univerAPI; delete window.__univer; } catch (e) { /* ignore */ } }
      disposeUniver(univer);
      univerRef.current = null;
      apiRef.current = null;
    };
  }, [snapshot, buildKey, showToast]);

  // ------------------------------------------------------------ 操作
  const dirtyEdits = useCallback(() => {
    const apiRefObj = apiRef.current;
    if (!apiRefObj || !snapshotRef.current) return [];
    return [...collectDirtyFromUniver(apiRefObj, snapshotRef.current, baselineRef.current, formulaRef.current).values()];
  }, []);

  const handleSave = async () => {
    if (saving) return;
    const edits = dirtyEdits();
    if (!edits.length) { showToast('没有需要保存的修改'); setDirtyCount(0); return; }
    setSaving(true);
    try {
      const payload = {
        edits: edits.map((e) => ({ sheet: e.sheet, coord: e.coord, value: e.value })),
        editor: 'user',
        note: 'Univer 在线编辑',
      };
      const res = await api(`/api/changesets/${cid}/cells/batch`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      const ok = res.validation?.ok;
      showToast(ok ? `已保存 ${res.saved} 处修改，校验通过` : `已保存 ${res.saved} 处修改，但校验有 ${res.validation?.summary?.errors ?? '?'} 项错误`, 3000);
      setDirtyCount(0);
      dirtyRef.current = new Map();
      // 以服务端最新快照重建（数据区已落盘、公式缓存/合并/样式与服务端一致）
      await loadSnapshot(true);
      setBuildKey((k) => k + 1);
    } catch (e) {
      showToast(`保存失败：${e.message}`, 4200);
    } finally {
      setSaving(false);
    }
  };

  const handleDiscard = () => {
    if (!dirtyCount) return;
    dirtyRef.current = new Map();
    setDirtyCount(0);
    setBuildKey((k) => k + 1);
    showToast('已放弃未保存修改');
  };

  const handleRevert = async (editId) => {
    if (!window.confirm(`确认撤销编辑 #${editId}？将恢复修改前内容并保留撤销记录。`)) return;
    try {
      await api(`/api/changesets/${cid}/edits/${editId}/revert`, { method: 'POST' });
      showToast(`已撤销编辑 #${editId}`);
      await loadSnapshot(true);
      if (selectedRef.current.sheet && selectedRef.current.coord) refreshCell(selectedRef.current.sheet, selectedRef.current.coord);
      setBuildKey((k) => k + 1);
    } catch (e) {
      showToast(`撤销失败：${e.message}`, 4200);
    }
  };

  const openPanelAsync = async (title, loader) => {
    setPanel({ title, html: '<div class="empty-note">加载中…</div>' });
    try {
      const html = await loader();
      setPanel({ title, html });
    } catch (e) {
      setPanel({ title, html: `<div class="error-box">加载失败：${esc(e.message)}</div>` });
    }
  };
  const showDiff = () => openPanelAsync('变更差异（基线 → 当前）', async () => renderDiffHtml(await api(`/api/changesets/${cid}/diff`)));
  const showValidation = () => openPanelAsync('校验结果（计划 + 产出图纸）', async () => renderValidationHtml(await api(`/api/changesets/${cid}/validation`)));
  const showProvenance = () => openPanelAsync('溯源总览（表 → 变更行 / 依据 / 在线编辑）', async () => {
    const p = await api(`/api/changesets/${cid}/provenance`);
    const s = p.summary || {};
    const rows = (s.sheets || []).map((x) => `<tr><td>${esc(x.sheet)}</td><td>${x.rows}</td><td>${x.changed_rows}</td><td>${x.online_edits}</td>
      <td>${esc((x.citations || []).slice(0, 8).join('；'))}${(x.citations || []).length > 8 ? ' …' : ''}</td></tr>`).join('');
    return `<div class="stat-row">
      <span>行级溯源条目<b>${s.entry_count || 0}</b></span><span class="pos">变更行<b>${s.changed_cells_rows || 0}</b></span>
      <span>在线编辑<b>${s.online_edit_count || 0}</b></span><span>涉及工作表<b>${s.sheet_count || 0}</b></span></div>
      <div class="empty-note">${esc(p.scope_note || '')}</div>
      <table class="prov-table"><thead><tr><th>工作表</th><th>记录行数</th><th>变更行数</th><th>在线编辑</th><th>引用依据</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5">暂无溯源记录</td></tr>'}</tbody></table>
      ${(p.by_file || []).length ? `<div class="panel-label" style="margin-top:12px">按输入文件反查（该文件影响了哪些表 / 行）</div>
      <table class="prov-table"><thead><tr><th>引用文件 / 依据</th><th>影响行数</th><th>变更行</th><th>涉及工作表</th><th>样例</th></tr></thead>
      <tbody>${p.by_file.map((f) => `<tr><td>${esc(f.citation)}</td><td class="num">${f.count}</td><td class="num">${f.changed}</td>
        <td>${(f.sheets || []).map((x) => `${esc(x.sheet)}(${x.rows})`).join('、')}</td>
        <td>${esc((f.samples || []).map((x) => `${x.sheet}!r${x.row} ${x.status}`).join('；'))}</td></tr>`).join('')}</tbody></table>` : ''}`;
  });
  const showRecalc = () => openPanelAsync('LibreOffice headless 重算校验', async () => {
    const r = await api(`/api/changesets/${cid}/recalc`, { method: 'POST' });
    if (!r.ok) return `<div class="check-item"><span class="status" style="width:52px;flex:none"><i class="dot err"></i>失败</span><div class="c-main"><div class="c-title">LibreOffice 重算未完成</div><div class="c-msg">${esc(r.error || '未知错误')}</div></div></div>`;
    const s = r.summary || {};
    const rows = (s.samples || []).map((x) => `<tr><td>${esc(x.sheet)}!${esc(x.coord)}</td><td class="sample-formula">${esc(x.formula || '')}</td><td>${esc(String(x.value ?? '(空)'))}</td></tr>`).join('');
    const sheetRows = Object.entries(s.by_sheet || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${v.formulas}</td><td class="num">${v.computed}</td><td class="num">${v.empty}</td></tr>`).join('');
    return `<div class="stat-row">
      <span class="ok">重算成功</span><span>耗时<b>${esc(String(r.elapsed_seconds))}</b>秒</span>
      <span>扫描公式<b>${s.formula_cells_scanned || 0}</b></span><span class="ok">已算出值<b>${s.computed_nonempty || 0}</b></span>
      <span>空值<b>${s.computed_empty || 0}</b></span><span>副本<b>${Math.round((r.output_size || 0) / 1024)}</b>KB</span></div>
      <div class="empty-note">原始产出图纸不被修改；重算副本含 LibreOffice 计算后的缓存值，可直接在 Excel/WPS 中查看结果。<br/>引擎：${esc(r.soffice || '')}</div>
      <div><div class="panel-label">关键单元格重算结果样例</div><table class="prov-table"><thead><tr><th>单元格</th><th>公式</th><th>重算值</th></tr></thead><tbody>${rows || '<tr><td colspan="3">无样例</td></tr>'}</tbody></table></div>
      <div><div class="panel-label">各表公式 / 重算统计</div><table class="prov-table"><thead><tr><th>工作表</th><th>公式数</th><th>已算出值</th><th>空值</th></tr></thead><tbody>${sheetRows}</tbody></table></div>
      <div><a class="btn primary download-link" href="${r.download_url}" target="_blank" rel="noreferrer">下载重算副本 xlsx</a></div>`;
  });
  const toggleSide = () => {
    setSideOpen((v) => {
      localStorage.setItem('da_editor_side_open', v ? '0' : '1');
      return !v;
    });
  };
  const toggleChat = () => {
    setChatOpen((v) => {
      localStorage.setItem('da_editor_chat_open', v ? '0' : '1');
      return !v;
    });
  };
  const handleDownload = () => { window.open(`/api/changesets/${cid}/download`, '_blank'); };

  const backHref = meta.project_id ? `/?project=${encodeURIComponent(meta.project_id)}&view=workbench` : '/';
  const skippedNote = (meta.skipped_sheets || []).length ? ` · 隐藏超重表 ${meta.skipped_sheets.join('、')} 未在预览加载（数据仍在 xlsx 中）` : '';

  const renderSelected = () => {
    if (cellLoading && !selected) return <div className="empty-note">读取单元格溯源…</div>;
    if (!selected) {
      return (
        <div className="empty-note">
          点击左侧网格任意单元格：<br />
          · 查看这一格的当前值、写回依据与编辑历史<br />
          · 直接在网格里改普通单元格，改动先暂存为未保存修改<br />
          · 公式单元格只读保护，点「保存修改」统一落盘并校验
        </div>
      );
    }
    const prov = selected.provenance || [];
    const edits = selected.edits || [];
    return (
      <>
        <div>
          <div className="panel-label">
            当前内容
            {selected.is_formula ? <span className="badge st-chg" style={{ marginLeft: 8 }}>{selected.is_array ? '数组公式' : '公式'}</span> : null}
            {selected.merged?.merged ? <span className="badge st-base" style={{ marginLeft: 8 }}>合并区 {selected.merged.range}</span> : null}
          </div>
          <div className="current-box">{selected.display === null || selected.display === undefined || selected.display === ''
            ? <span style={{ color: 'var(--faint)' }}>(空)</span> : String(selected.display)}</div>
        </div>
        <div className="section-divider">
          <div className="panel-label">写回溯源</div>
          {prov.length ? prov.map((p, i) => (
            <div className="prov-item" key={i}>
              <div className="p-key">{p.key || ''}</div>
              <div className="p-cite">依据 {p.citation || '（无）'} · {p.kind || ''}{p.row_start !== p.row_end ? ` · 行 ${p.row_start}-${p.row_end}` : ` · 行 ${p.row_start}`}</div>
              {p.remark ? <div className="p-remark">{p.remark}</div> : null}
            </div>
          )) : <div className="empty-note">该单元格未命中数据行溯源（表头 / 空白区 / 模板区域）。</div>}
        </div>
        <div className="section-divider">
          <div className="panel-label">本单元格修改记录（{edits.length}）</div>
          {edits.length ? edits.map((e) => (
            <div className="hist-item" key={e.id}>
              <div className="hist-top">
                <span className="id">#{e.id}</span>
                <span className="who">{e.editor || 'user'} · {(e.created_at || '').replace('T', ' ').slice(0, 16)}</span>
                <span style={{ flex: 1 }} />
                <button className="btn link" onClick={() => handleRevert(e.id)}>撤销</button>
              </div>
              <div className="hist-diff">{`原：${fmtState(e.old_state)}\n新：${fmtState(e.new_state)}`}</div>
              <div className="hist-meta">{e.note || '在线编辑'}{e.revision_file ? ` · 备份 ${e.revision_file}` : ''}</div>
            </div>
          )) : <div className="empty-note">暂无在线编辑记录</div>}
        </div>
      </>
    );
  };

  return (
    <div className="app">
      <header className="topbar">
        <a className="topbar-back" href={backHref}>
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8.5 3L4.5 7L8.5 11" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>
          图纸工作台
        </a>
        <span className="topbar-sep" />
        <span className="topbar-title">设计图纸在线编辑</span>
        <span className="topbar-sub" title={meta.output_name}>{meta.output_name}</span>
        <span className="topbar-state">数据区可编辑 · 公式只读 · 改动本地暂存{skippedNote}</span>
      </header>

      <div className="app-body">
      <div className="workspace">
        <div className="toolbar-row">
          <div className="toolbar">
            <button className="btn primary" disabled={saving || dirtyCount === 0} onClick={handleSave}>
              {saving ? '保存中…' : '保存修改'}<span className="n">{dirtyCount}</span>
            </button>
            <button className="btn link" disabled={saving || dirtyCount === 0} onClick={handleDiscard}>放弃修改</button>
            <span className="toolbar-sep" />
            <button className="btn link" disabled={saving || loading} onClick={handleDownload}>下载 xlsx</button>
            <button className="btn link" disabled={loading || saving} onClick={showDiff}>变更差异</button>
            <button className="btn link" disabled={loading || saving} onClick={showValidation}>校验结果</button>
            <button className="btn link" disabled={loading || saving} onClick={showProvenance}>溯源总览</button>
            <button className="btn link" disabled={loading || saving} onClick={showRecalc}>LibreOffice 重算</button>
          </div>
          <div className="toolbar-right">
            <button className="btn" disabled={!projectParam} onClick={toggleChat}>设计助手</button>
          </div>
        </div>

        <div className="content">
          <div className="canvas-card">
            {error ? <div className="error-box">{error}</div> : null}
            <div ref={containerRef} className="univer-container" />
            {(loading || !ready) && !error ? (
              <div className="loading-mask">
                <div className="spinner" />
                <div>{loading ? '正在加载图纸快照…' : '正在初始化 Univer 表格…'}</div>
              </div>
            ) : null}
          </div>

          {sideOpen ? (
            <aside className="side-panel">
              <div className="side-head">
                <span className={selected ? 'side-title' : 'side-title idle'}>{selected ? selected.coord : '单元格'}</span>
                <span className="side-sheet">{selected ? selected.sheet : '点击网格查看溯源'}</span>
                {selected?.mark ? <span className="side-mark">{selected.mark.status}</span> : null}
                <button className="btn icon" onClick={toggleSide} title="收起溯源面板" aria-label="收起溯源面板">
                  <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M5.5 3L9.5 7L5.5 11" stroke="#5A5F6A" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>
                </button>
              </div>
              <div className="side-body">{renderSelected()}</div>
              <div className="side-foot">
                原始 xlsx 由确定性写回引擎生成；在线修改通过批量接口落盘，保存前自动备份到 revisions/，每次保存都会重新校验。
              </div>
            </aside>
          ) : (
            <aside className="side-panel collapsed">
              <div className="side-collapsed">
                <button className="btn icon" onClick={toggleSide} title="展开溯源面板" aria-label="展开溯源面板">
                  <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8.5 3L4.5 7L8.5 11" stroke="#5A5F6A" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>
                </button>
                <div className="side-vert">单元格</div>
              </div>
            </aside>
          )}
        </div>
      </div>
      <AgentChatDock
        projectId={projectParam}
        open={chatOpen}
        onToggle={toggleChat}
        currentCid={cid}
        refreshKey={meta.output_name || meta.edits_count || ''}
      />
      </div>

      {panel ? (
        <div className="modal-mask" onClick={(e) => { if (e.target === e.currentTarget) setPanel(null); }}>
          <div className="modal-card">
            <div className="modal-head">
              <b>{panel.title}</b>
              <button className="btn" onClick={() => setPanel(null)}>关闭</button>
            </div>
            <div className="modal-body" dangerouslySetInnerHTML={{ __html: panel.html }} />
          </div>
        </div>
      ) : null}

      {toast ? <div className="toast">{toast}</div> : null}
    </div>
  );
}
