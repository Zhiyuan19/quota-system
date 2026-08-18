import React, { useEffect, useState, useCallback, useMemo } from 'react';
import { Table, Button, InputNumber, message, Spin } from 'antd';
import { SaveOutlined } from '@ant-design/icons';
import api from '../api';

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableBudgetTable = ({ sessionId, budgetType = 'construction', height }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const res = await api.get(`/agent/budget-entries/by-session/${sessionId}`, {
        params: { budget_type: budgetType },
      });
      setData((res.data || []).map((r, i) => {
        const q = r.quantity || 1;
        return {
          ...r, key: r.id || i,
          // DB 里的 skilled_days / unskilled_days 是工日定额
          // 合计列 = 定额 × 数量
          skilled_total: round2((r.skilled_days || 0) * q),
          unskilled_total: round2((r.unskilled_days || 0) * q),
          _r_quantity: q,
        };
      }));
    } catch (e) {
      if (e.response?.status !== 404) {
        console.error('加载预算条目失败', e);
      }
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId, budgetType]);

  useEffect(() => { load(); }, [load]);

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.post(`/agent/budget-entries/by-session/${sessionId}/bulk-upsert`, {
        entries: data.map(r => ({
          quota_no: r.quota_no,
          quota_name: r.quota_name,
          unit: r.unit || '',
          quantity: r.quantity || 0,
          skilled_days: r.skilled_days || 0,
          unskilled_days: r.unskilled_days || 0,
          labor_cost: r.labor_cost || 0,
          material_cost: r.material_cost || 0,
          machine_cost: r.machine_cost || 0,
          instrument_cost: r.instrument_cost || 0,
          total_cost: r.total_cost || 0,
          budget_type: budgetType,
          machine_name: r.machine_name || '',
          machine_qty_per_unit: r.machine_qty_per_unit || 0,
          machine_unit_price: r.machine_unit_price || 0,
        })),
      });
      message.success('已保存');
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const updateField = (idx, field, value) => {
    setData(prev => {
      const next = [...prev];
      const item = { ...next[idx], [field]: value };
      if (field === 'quantity') {
        const oldQty = item._r_quantity || 0;
        const newQty = value || 0;
        if (oldQty > 0 && newQty > 0) {
          // 用 "skilled_total / quantity = 工日定额" 反推，再 × 新数量得新合计
          // 但 item.skilled_days 实际存的是工日合计，所以先反推工日定额
          const skilledRate = (item.skilled_total || 0) / oldQty;
          item.skilled_days = round2(skilledRate);
          item.skilled_total = round2(skilledRate * newQty);
          const unskilledRate = (item.unskilled_total || 0) / oldQty;
          item.unskilled_days = round2(unskilledRate);
          item.unskilled_total = round2(unskilledRate * newQty);
          // 费用类按 factor 缩放（合价、台班合计）
          const factor = newQty / oldQty;
          item.instrument_cost = round2((item.instrument_cost || 0) * factor);
          item.total_cost = round2((item.total_cost || 0) * factor);
        }
        item._r_quantity = newQty;
      }
      next[idx] = item;
      return next;
    });
  };

  const isConstruction = budgetType === 'construction';

  const columns = isConstruction ? [
    { title: '序号', key: 'seq', width: '6%', render: (_, __, i) => i + 1 },
    { title: '定额编号', dataIndex: 'quota_no', width: '12%' },
    { title: '项目名称', dataIndex: 'quota_name', width: '20%' },
    { title: '单位', dataIndex: 'unit', width: '6%' },
    { title: '数量', dataIndex: 'quantity', width: '10%',
      render: (v, _, idx) => (
        <InputNumber size="small" value={v} onChange={val => updateField(idx, 'quantity', val)}
          style={{ width: '100%' }} min={0} step={0.01} />
      )},
    { title: '技工(工日)', dataIndex: 'skilled_days', width: '10%', render: (v) => (v ?? 0).toFixed(2) },
    { title: '普工(工日)', dataIndex: 'unskilled_days', width: '10%', render: (v) => (v ?? 0).toFixed(2) },
    { title: '技工合计', dataIndex: 'skilled_total', width: '13%' },
    { title: '普工合计', dataIndex: 'unskilled_total', width: '13%' },
  ] : [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '定额编号', dataIndex: 'quota_no', width: '10%' },
    { title: '项目名称', dataIndex: 'quota_name', width: '18%' },
    { title: '单位', dataIndex: 'unit', width: '6%' },
    { title: '数量', dataIndex: 'quantity', width: '8%',
      render: (v, _, idx) => (
        <InputNumber size="small" value={v} onChange={val => updateField(idx, 'quantity', val)}
          style={{ width: '100%' }} min={0} step={0.01} />
      )},
    { title: '仪表名称', dataIndex: 'machine_name', width: '15%', ellipsis: true,
      render: (v) => v || '' },
    { title: '台班定额', dataIndex: 'machine_qty_per_unit', width: '10%', render: (v) => (v ?? 0).toFixed(4) },
    { title: '单价(元)', dataIndex: 'machine_unit_price', width: '10%', render: (v) => (v ?? 0).toFixed(2) },
    { title: '台班合计', dataIndex: 'instrument_cost', width: '9%',
      render: (v, _, idx) => (
        <InputNumber size="small" value={v} onChange={val => updateField(idx, 'instrument_cost', val)}
          style={{ width: '100%' }} min={0} step={0.01} />
      )},
    { title: '合价(元)', dataIndex: 'total_cost', width: '9%', render: (v) => (v ?? 0).toFixed(2) },
  ];

  const titleLabel = isConstruction ? '表三甲（建筑安装工程预算）' : '表三丙（仪器仪表使用费预算）';

  return (
    <div style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>{titleLabel}</strong>
        <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>
          保存修改
        </Button>
      </div>
      <Spin spinning={loading}>
        <Table
          dataSource={useMemo(() => data, [data])}
          columns={columns}
          pagination={false}
          size="small"
          bordered
          tableLayout="fixed"
          scroll={{ x: isConstruction ? 940 : 1110, y: height || 400 }}
          summary={() => {
            if (!data.length) return null;
            // 表三甲："技工(工日)"列存的是"工日合计(=工日定额×数量)"，求和即总合计
            // "技工合计"列存的是"工日合计×工日单价"或类似，求和即总合计
            const sumSkilled = data.reduce((s, r) => s + (r.skilled_days || 0), 0);
            const sumUnskilled = data.reduce((s, r) => s + (r.unskilled_days || 0), 0);
            const sumSkilledTotal = data.reduce((s, r) => s + (r.skilled_total || 0), 0);
            const sumUnskilledTotal = data.reduce((s, r) => s + (r.unskilled_total || 0), 0);
            const sumInstr = data.reduce((s, r) => s + (r.instrument_cost || 0), 0);
            const sumTotal = data.reduce((s, r) => s + (r.total_cost || 0), 0);
            const b = { fontWeight: 'bold' };
            if (isConstruction) {
              return (
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0}><span style={b}>合计</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={1}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={2}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={3}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={4}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={5}><span style={b}>{sumSkilled.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span style={b}>{sumUnskilled.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span style={b}>{sumSkilledTotal.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span style={b}>{sumUnskilledTotal.toFixed(2)}</span></Table.Summary.Cell>
                </Table.Summary.Row>
              );
            }
            // 10 列表三丙：序号 | 定额编号 | 项目名称 | 单位 | 数量 | 仪表名称 | 台班定额 | 单价 | 台班合计 | 合价
            return (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0}><span style={b}>合计</span></Table.Summary.Cell>
                <Table.Summary.Cell index={1}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={2}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={3}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={4}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={5}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={6}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={7}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={8}><span style={b}>{sumInstr.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={9}><span style={b}>{sumTotal.toFixed(2)}</span></Table.Summary.Cell>
              </Table.Summary.Row>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableBudgetTable;