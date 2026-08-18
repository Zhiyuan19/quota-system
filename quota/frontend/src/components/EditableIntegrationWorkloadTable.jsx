import React, { useEffect, useState, useCallback } from 'react';
import { Table, Button, InputNumber, Input, Select, message, Spin, Space } from 'antd';
import { PlusOutlined, SaveOutlined, DeleteOutlined } from '@ant-design/icons';
import {
  getWorkload, saveWorkload, getWorkloadOptions, resolveWorkloadDays,
} from '../lib/api/integrationWorkload';

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableIntegrationWorkloadTable = ({ sessionId }) => {
  const [data, setData] = useState([]);
  const [options, setOptions] = useState({ categories: [], attrs: [] });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  // 集成内容 Select 搜索文本(组件顶层 state, 不在 render 内)
  const [searchWorkItem, setSearchWorkItem] = useState('');

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const rows = await getWorkload(sessionId);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
    } catch (e) {
      if (e.response?.status !== 404) console.error('load workload failed', e);
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  const loadOptions = useCallback(async () => {
    try {
      const opts = await getWorkloadOptions();
      setOptions({ categories: opts.categories || [], attrs: opts.attrs || [] });
    } catch (e) {
      console.error('load workload options failed', e);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadOptions(); }, [loadOptions]);

  const updateField = (key, field, value) => {
    setData(prev => prev.map(r => (r.key === key ? { ...r, [field]: value } : r)));
  };

  // 联动：集成内容 + 属性都选了，则解析单位定额值
  const handleResolve = async (key, workItem, attr) => {
    if (!workItem || !attr) return;
    try {
      const res = await resolveWorkloadDays(workItem, attr);
      if (res && res.ok) {
        // stale 校验在 setData updater 里做（那里有最新 prev），避免闭包旧 data 误拦
        setData(prev => prev.map(r => {
          if (r.key !== key) return r;
          if (r.work_item !== workItem || r.attr !== attr) return r; // 已改选，丢弃旧响应
          return { ...r, unit_days: res.unit_days != null ? res.unit_days : 0 };
        }));
      } else {
        if (res && res.message && res.message.includes('多个匹配')) {
          message.warning('该集成内容有多个匹配，请手动填写单位定额值');
        } else if (res && res.message) {
          message.warning(res.message);
        } else {
          message.warning('该集成内容无此属性定额');
        }
        setData(prev => prev.map(r => {
          if (r.key !== key) return r;
          if (r.work_item !== workItem || r.attr !== attr) return r;
          return { ...r, unit_days: 0 };
        }));
      }
    } catch (e) {
      message.error('定额解析失败：' + (e.message || ''));
    }
  };

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${Date.now()}`,
      device_name: '', work_item: '', attr: '', unit: '', quantity: 0, unit_days: 0,
      sort_order: prev.length,
    }]);
  };

  const handleDelete = (key) => {
    setData(prev => prev.filter(r => r.key !== key));
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = data.map((r, i) => ({
        sort_order: r.sort_order ?? i,
        device_name: r.device_name || '',
        work_item: r.work_item || '',
        attr: r.attr || '',
        unit: r.unit || '',
        quantity: r.quantity || 0,
        unit_days: r.unit_days || 0,
        total_days: round2((r.quantity || 0) * (r.unit_days || 0)),
      }));
      await saveWorkload(sessionId, payload);
      message.success('已保存');
      await load();
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const workItemOptions = (options.categories || []).map(c => ({
    label: c.category,
    options: (c.work_items || []).map(w => ({ value: w, label: w })),
  }));

  const attrOptions = (options.attrs || []).map(a => ({ value: a, label: a }));

  const columns = [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '设备型号', dataIndex: 'device_name', width: '14%',
      render: (v, r) => <Input size="small" value={v || ''} onChange={e => updateField(r.key, 'device_name', e.target.value)} /> },
    { title: '集成内容', dataIndex: 'work_item', width: '16%',
      render: (v, r) => {
        // 按 searchWorkItem 预过滤:仅显示含匹配项的 OptGroup + 叶子项;避免 AntD 默认保留整个 OptGroup 的行为
        const q = (searchWorkItem || '').toLowerCase();
        const listSource = q ? workItemOptions.map(c => ({
          ...c, options: (c.options || []).filter(o => (o.label || '').toLowerCase().includes(q))
        })).filter(c => c.options && c.options.length > 0) : workItemOptions;
        return (
          <Select
            size="small" value={v || undefined} style={{ width: '100%' }}
            placeholder="请选择或搜索(如 交换机)"
            showSearch searchValue={searchWorkItem} onSearch={setSearchWorkItem}
            options={listSource}
            filterOption={() => true}
            notFoundContent={listSource.length === 0 ? '无匹配' : '暂无数据'}
            onChange={val => { updateField(r.key, 'work_item', val); handleResolve(r.key, val, r.attr); setSearchWorkItem(''); }}
            onBlur={() => setSearchWorkItem('')}
          />
        );
      } },
    { title: '属性', dataIndex: 'attr', width: '11%',
      render: (v, r) => <Select size="small" value={v || undefined} style={{ width: '100%' }}
        showSearch placeholder="请选择"
        optionFilterProp="label"
        options={attrOptions}
        onChange={val => { updateField(r.key, 'attr', val); handleResolve(r.key, r.work_item, val); }} /> },
    { title: '单位', dataIndex: 'unit', width: '8%',
      render: (v, r) => <Input size="small" value={v || ''} onChange={e => updateField(r.key, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', width: '8%',
      render: (v, r) => <InputNumber size="small" value={v} min={0} step={1} style={{ width: '100%' }} onChange={val => updateField(r.key, 'quantity', val || 0)} /> },
    { title: '单位定额值(工日)', dataIndex: 'unit_days', width: '10%',
      render: (v, r) => <InputNumber size="small" value={v || 0} min={0} step={0.01} style={{ width: '100%' }}
        onChange={val => updateField(r.key, 'unit_days', val || 0)} /> },
    { title: '合计定额值(工日)', key: 'total_days', width: '11%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_days || 0)).toFixed(2) },
    { title: '操作', key: 'op', width: '6%',
      render: (_, r) => <Button size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(r.key)}>删除</Button> },
  ];

  const totalDays = data.reduce((s, r) => s + (r.quantity || 0) * (r.unit_days || 0), 0);

  return (
    <div style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>集成工作量细表（施工阶段）</strong>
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
            const b = { fontWeight: 'bold' };
            return (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0}><span style={b}>合计</span></Table.Summary.Cell>
                <Table.Summary.Cell index={1}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={2}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={3}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={4}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={5}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={6}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={7}><span style={b}>{totalDays.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={8}><span style={b}>—</span></Table.Summary.Cell>
              </Table.Summary.Row>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableIntegrationWorkloadTable;
