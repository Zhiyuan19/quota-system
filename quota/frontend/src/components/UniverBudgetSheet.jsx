import React, { useEffect, useRef } from 'react';
import { Univer, UniverInstanceType, LocaleType } from '@univerjs/core';
import { UniverSheetsPlugin } from '@univerjs/sheets';
import { UniverSheetsUIPlugin } from '@univerjs/sheets-ui';
import { UniverUIPlugin } from '@univerjs/ui';
import { UniverRenderEnginePlugin } from '@univerjs/engine-render';
import { UniverFormulaEnginePlugin } from '@univerjs/engine-formula';
import { UniverSheetsFormulaPlugin } from '@univerjs/sheets-formula';
import { UniverNetworkPlugin } from '@univerjs/network';
import { UniverRPCMainThreadPlugin } from '@univerjs/rpc';
import designZhCN from '@univerjs/design/lib/locale/zh-CN.js';
import sheetsZhCN from '@univerjs/sheets/lib/locale/zh-CN.js';
import sheetsUiZhCN from '@univerjs/sheets-ui/lib/locale/zh-CN.js';
import sheetsFormulaZhCN from '@univerjs/sheets-formula/lib/locale/zh-CN.js';
import uiZhCN from '@univerjs/ui/lib/locale/zh-CN.js';
import '@univerjs/design/lib/index.css';
import '@univerjs/ui/lib/index.css';
import '@univerjs/sheets-ui/lib/index.css';
import api from '../api';

/**
 * Univer 在线 Excel 预算编辑器
 *
 * Props:
 *  - sessionId: agent session id
 *  - budgetType: 'construction' | 'instrument'
 *  - unitId: 子表 ID（每个 type 独立），默认 'budget-{type}'
 *  - height: 编辑区高度（默认 500）
 *
 * 数据流：
 *  - mount: 拉 GET /api/agent/budget-entries/by-session/{id}?budget_type=xxx → 用 snapshot 模式填 Univer
 *  - 编辑: 用户在 Univer 里改 → 防抖 2s → POST bulk-upsert 整表覆盖
 */
const UniverBudgetSheet = ({ sessionId, budgetType = 'construction', unitId, height = 500 }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);

  useEffect(() => {
    if (!sessionId) { console.warn('[Univer] no sessionId'); return; }
    console.log('[Univer] mounting', budgetType, 'session', sessionId, 'ref', containerRef.current);

    let cancelled = false;

    (async () => {
      // 1. 拉后端数据
      let entries = [];
      try {
        const res = await api.get(`/agent/budget-entries/by-session/${sessionId}`, {
          params: { budget_type: budgetType },
        });
        entries = res.data || [];
        console.log('[Univer] fetched', entries.length, 'entries for', budgetType);
      } catch (e) {
        console.error('[Univer] fetch failed', e);
      }
      if (cancelled) return;

      // 2. 转成 AOA（二维数组）
      const headers = ['序号', '定额编号', '项目名称', '单位', '数量',
                       '技工工日', '普工工日', '人工费', '材料费', '机械费', '仪表费', '合计'];
      const rows = [headers];
      entries.forEach((e, i) => {
        rows.push([
          String(i + 1),
          e.quota_no || '',
          e.quota_name || '',
          e.unit || '',
          String(e.quantity ?? 0),
          String(e.skilled_days ?? 0),
          String(e.unskilled_days ?? 0),
          String(e.labor_cost ?? 0),
          String(e.material_cost ?? 0),
          String(e.machine_cost ?? 0),
          String(e.instrument_cost ?? 0),
          String(e.total_cost ?? 0),
        ]);
      });
      if (rows.length === 1) {
        rows.push(['', '', '', '', '', '', '', '', '', '', '', '']);
      }

      // 3. 创建 Univer 实例（简化 UI：隐藏 Ribbon/工具栏，避免 Locale 未初始化问题）
      console.log('[Univer] creating instance...');
      let univerInstance;
      try {
        // 直接使用 Univer 类 + 手动注册插件（不使用 presets）
        const localeData = {
          design: designZhCN.design,
          sheets: sheetsZhCN.sheets,
          ui: uiZhCN.ui,
          'sheets-ui': sheetsUiZhCN['sheets-ui'],
          'sheets-formula': sheetsFormulaZhCN['sheets-formula'],
        };
        univerInstance = new Univer({
          locale: LocaleType.ZH_CN,
          locales: { [LocaleType.ZH_CN]: localeData },
        });
        // 注册插件（按依赖顺序）
        univerInstance.registerPlugin(UniverRenderEnginePlugin);
        univerInstance.registerPlugin(UniverNetworkPlugin);
        univerInstance.registerPlugin(UniverRPCMainThreadPlugin);
        univerInstance.registerPlugin(UniverFormulaEnginePlugin);
        univerInstance.registerPlugin(UniverSheetsPlugin);
        univerInstance.registerPlugin(UniverSheetsFormulaPlugin);
        univerInstance.registerPlugin(UniverUIPlugin, {
          container: containerRef.current,
        });
        univerInstance.registerPlugin(UniverSheetsUIPlugin);
        console.log('[Univer] instance created');
      } catch (e) {
        console.error('[Univer] createUniver failed', e);
        return;
      }

      const targetUnitId = unitId || `budget-${budgetType}`;
      console.log('[Univer] creating unit...');
      try {
        const snapshotData = {
          id: targetUnitId,
          name: budgetType === 'construction' ? '表三甲（建安工程预算）' : '表三丙（仪表使用费）',
          sheetData: {
            name: budgetType === 'construction' ? '表三甲' : '表三丙',
            cellData: aoaToSnapshot(rows),
            rowCount: rows.length,
            columnCount: headers.length,
          },
        };
        // createUnit 在 Univer 实例上（不是 univerAPI）
        const workbook = univerInstance.createUnit(UniverInstanceType.UNIVER_SHEET, snapshotData);
        console.log('[Univer] unit created', workbook ? 'ok' : 'null');

        univerRef.current = { univerInstance, workbook, targetUnitId, headers };
        console.log('[Univer] sheet rendered successfully');
      } catch (e) {
        console.error('[Univer] createUnit failed', e);
        return;
      }
    })();

    // 5. 清理
    return () => {
      cancelled = true;
      if (univerRef.current) {
        try { univerRef.current.univerInstance.dispose(); } catch (_) {}
        univerRef.current = null;
      }
    };
  }, [sessionId, budgetType, unitId]);

  return (
    <div ref={containerRef} style={{ width: '100%', height, border: '1px solid #e8e8e8', background: '#fafafa' }} />
  );
};

// ── AOA → Univer snapshot cellData ──
function aoaToSnapshot(rows) {
  // 行 i, 列 j → cellData[i][j] = { v: value }
  const maxCols = Math.max(...rows.map(r => r.length));
  return rows.map(row => {
    const cellRow = [];
    for (let j = 0; j < maxCols; j++) {
      cellRow.push({ v: row[j] != null ? String(row[j]) : '' });
    }
    return cellRow;
  });
}

export default UniverBudgetSheet;