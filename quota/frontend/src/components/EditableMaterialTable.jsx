import React, { useEffect, useState, useCallback } from 'react';
import { Table, Button, InputNumber, Input, Select, message, Spin, Space } from 'antd';
import { PlusOutlined, SaveOutlined } from '@ant-design/icons';
import {
  getMaterials, saveMaterials,
} from '../lib/api/table4';

const SUPPLY_TYPES = ['甲供材料', '乙供材料', '自购'];
const CATEGORIES = ['光缆', '电缆', '塑料', '木材', '水泥', '其他'];

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableMaterialTable = ({ sessionId }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const rows = await getMaterials(sessionId);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
    } catch (e) {
      if (e.response?.status !== 404) console.error('load materials failed', e);
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${Date.now()}`,
      material_name: '', material_spec: '', unit: '', quantity: 0, unit_price: 0,
      supply_type: '甲供材料', material_category: '其他', remark: '', sort_order: prev.length,
    }]);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = data.map((r, i) => ({
        material_name: r.material_name || '',
        material_spec: r.material_spec || '',
        unit: r.unit || '',
        quantity: r.quantity || 0,
        unit_price: r.unit_price || 0,
        supply_type: r.supply_type || '甲供材料',
        material_category: r.material_category || '其他',
        remark: r.remark || '',
        sort_order: r.sort_order ?? i,
      }));
      await saveMaterials(sessionId, payload);
      message.success('已保存');
      await load();
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const updateField = (idx, field, value) => {
    setData(prev => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: value };
      return next;
    });
  };

  const columns = [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '器材名称', dataIndex: 'material_name', width: '14%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_name', e.target.value)} /> },
    { title: '规格程式', dataIndex: 'material_spec', width: '14%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_spec', e.target.value)} /> },
    { title: '单位', dataIndex: 'unit', width: '5%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', align: 'right', width: '7%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={1}
        style={{ width: '100%' }} onChange={val => updateField(i, 'quantity', val || 0)} /> },
    { title: '单价(元)', dataIndex: 'unit_price', align: 'right', width: '8%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={0.01}
        style={{ width: '100%' }} onChange={val => updateField(i, 'unit_price', val || 0)} /> },
    { title: '合计(除税)', key: 'subtotal', align: 'right', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0)).toFixed(2) },
    { title: '增值税(13%)', key: 'vat', align: 'right', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 0.13).toFixed(2) },
    { title: '含税价', key: 'total', align: 'right', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 1.13).toFixed(2) },
    { title: '备注', dataIndex: 'remark', width: '8%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'remark', e.target.value)} /> },
    { title: '供货类型', dataIndex: 'supply_type', width: '8%',
      render: (v, _, i) => <Select size="small" value={v || '甲供材料'}
        style={{ width: '100%' }}
        options={SUPPLY_TYPES.map(s => ({ value: s, label: s }))}
        onChange={val => updateField(i, 'supply_type', val)} /> },
    { title: '主材类型', dataIndex: 'material_category', width: '7%',
      render: (v, _, i) => <Select size="small" value={v || '其他'}
        style={{ width: '100%' }}
        options={CATEGORIES.map(s => ({ value: s, label: s }))}
        onChange={val => updateField(i, 'material_category', val)} /> },
  ];

  return (
    <div className="budget-section" style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>表四主材（国内主材表）</strong>
        <Space>
          <Button size="small" icon={<PlusOutlined />} onClick={handleAdd}>新增行</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>保存修改</Button>
        </Space>
      </div>
      <Spin spinning={loading}>
        <Table
          dataSource={data}
          columns={columns}
          pagination={false}
          size="small"
          bordered
          tableLayout="fixed"
          scroll={{ x: 1200, y: 400 }}
          summary={() => {
            if (!data.length) return null;
            const sumSub = data.reduce((s, r) => s + (r.quantity || 0) * (r.unit_price || 0), 0);
            const sumVat = sumSub * 0.13;
            const sumTotal = sumSub * 1.13;
            const b = { fontWeight: 'bold' };
            return (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0}><span style={b}>合计</span></Table.Summary.Cell>
                <Table.Summary.Cell index={1}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={2}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={3}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={4}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={5}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={6}><span style={b}>{sumSub.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={7}><span style={b}>{sumVat.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={8}><span style={b}>{sumTotal.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={11}><span style={b}>—</span></Table.Summary.Cell>
              </Table.Summary.Row>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableMaterialTable;