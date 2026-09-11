/**
 * 预算表在线预览容器。
 *
 * Task 2（本次）: snapshot 为硬编码 spike 数据，用于验证 Univer 在本技术栈可渲染。
 * Task 4 起: snapshot 改由 GET /preview 提供。
 */
import React, { useEffect, useRef } from 'react';
import { createUniverInstance, disposeUniver } from '../lib/univer/setup';

/** spike 用最小 snapshot：2 个 sheet、中文、合并单元格、列宽 */
const SPIKE_SNAPSHOT = {
  id: 'spike-budget',
  name: 'spike.xlsx',
  sheetOrder: ['s1', 's2'],
  sheets: {
    s1: {
      id: 's1',
      name: '表三甲',
      rowCount: 30,
      columnCount: 10,
      defaultColumnWidth: 88,
      defaultRowHeight: 24,
      cellData: {
        0: {
          0: { v: '序号' },
          1: { v: '定额编号' },
          2: { v: '项目名称' },
          3: { v: '单位' },
          4: { v: '数量' },
        },
        1: {
          0: { v: 1 },
          1: { v: 'TSY3-031' },
          2: { v: '安装低端局域网交换机 (厂家直装30%)' },
          3: { v: '台' },
          4: { v: 11 },
        },
        2: {
          0: { v: 2 },
          1: { v: 'TSY3-036' },
          2: { v: '理线器安装调测' },
          3: { v: '台' },
          4: { v: 4 },
        },
      },
      mergeData: [{ startRow: 0, startColumn: 0, endRow: 0, endColumn: 1 }],
      columnData: { 2: { w: 240 } },
      rowData: {},
    },
    s2: {
      id: 's2',
      name: '表三丙',
      rowCount: 20,
      columnCount: 8,
      defaultColumnWidth: 88,
      defaultRowHeight: 24,
      cellData: {
        0: { 0: { v: '序号' }, 1: { v: '定额编号' }, 2: { v: '仪表名称' } },
        1: { 0: { v: 1 }, 1: { v: 'TSY3-035' }, 2: { v: '数字传输分析仪' } },
      },
      mergeData: [],
      columnData: {},
      rowData: {},
    },
  },
  styles: {},
};

const BudgetWorkbook = ({ snapshot = SPIKE_SNAPSHOT }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;

    let cancelled = false;
    try {
      const { univer } = createUniverInstance(el, snapshot);
      if (cancelled) {
        disposeUniver(univer);
        return undefined;
      }
      univerRef.current = univer;
    } catch (e) {
      console.error('[BudgetWorkbook] Univer 初始化失败:', e);
    }

    return () => {
      cancelled = true;
      disposeUniver(univerRef.current);
      univerRef.current = null;
    };
  }, [snapshot]);

  return (
    <div
      ref={containerRef}
      style={{ width: '100%', height: '100%', minHeight: 400, background: '#fff' }}
    />
  );
};

export default BudgetWorkbook;
export { SPIKE_SNAPSHOT };
