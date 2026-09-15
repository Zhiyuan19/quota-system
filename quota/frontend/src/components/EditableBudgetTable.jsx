import React, { useEffect, useState, useCallback, useMemo } from 'react';
import { Table, Button, InputNumber, Input, Select, message, Spin, Space } from 'antd';
import { PlusOutlined, SaveOutlined, DeleteOutlined } from '@ant-design/icons';
import api from '../api';

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableBudgetTable = ({ sessionId, budgetType = 'construction', height }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [quotaOptions, setQuotaOptions] = useState([]);

  const isConstruction = budgetType === 'construction';
  const titleLabel = isConstruction ? '表三甲（建筑安装工程预算）' : '表三丙（仪器仪表使用费预算）';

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
          ...r, key: r.id || `tmp-${i}`,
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

  const searchQuota = useCallback(async (txt) => {
    const q = (txt || '').trim();
    if (!q) { setQuotaOptions([]); return; }
    try {
      const res = await api.get('/agent/budget-entries/quota-search', {
        params: { q, budget_type: budgetType, limit: 30 },
      });
      setQuotaOptions((res.data || []).map((h) => ({
        value: h.quota_name,
        label: h.quota_name,
        quota_no: h.quota_no,
        unit: h.unit || '',
        skilled: h.skilled_days || 0,
        unskilled: h.unskilled_days || 0,
        machines: h.machines || [],
      })));
    } catch (e) {
      console.error('搜索定额失败', e);
    }
  }, [budgetType]);

  // 自动回填 定额编号 / 单位 / 工日 / 台班
  const applyQuota = (key, opt) => {
    if (!opt) return;
    setData(prev => prev.map(r => {
      if (r.key !== key) return r;
      // 台班由「定额编号 + 仪表名称」共同决定：先记录该定额的仪表列表，
      // 仪表名称留空待选择，选中仪表后再匹配台班/单价。
      const machines = (opt.machines || []).filter(m => (m.machine_qty_per_unit || 0) > 0);
      return {
        ...r,
        quota_name: opt.value,
        quota_no: opt.quota_no || r.quota_no,
        unit: opt.unit || r.unit,
        skilled_days: opt.skilled || 0,
        unskilled_days: opt.unskilled || 0,
        _machines: machines,
        machine_name: '',
        machine_qty_per_unit: 0,
        machine_unit_price: 0,
        instrument_cost: 0,
        total_cost: 0,
      };
    }));
  };

  // 选中仪表名称后，从该定额的仪表列表匹配 台班定额/单价，并算 台班合计/合价
  const handleMachineChange = (key, val) => {
    setData(prev => prev.map(r => {
      if (r.key !== key) return r;
      const m = (r._machines || []).find(mm => mm.machine_name === val);
      const qty = r.quantity || 0;
      const mq = m ? m.machine_qty_per_unit || 0 : 0;
      const mp = m ? m.machine_unit_price || 0 : 0;
      const inst = round2(mq * qty);
      return {
        ...r,
        machine_name: val,
        machine_qty_per_unit: mq,
        machine_unit_price: mp,
        instrument_cost: inst,
        total_cost: round2(inst * mp),
      };
    }));
  };

  const updateSearch = (key, txt) => {
    setData(prev => prev.map(x => (x.key === key ? { ...x, _search: txt } : x)));
    searchQuota(txt);
  };

  const updateField = (key, field, value) => {
    setData(prev => prev.map(r => {
      if (r.key !== key) return r;
      const item = { ...r, [field]: value };
      if (field === 'quantity') {
        const oldQty = r._r_quantity || 0;
        const newQty = value || 0;
        // 工日是定额(单位值)，改数量绝不清空工日：合计 = 工日 × 数量
        item.skilled_total = round2((r.skilled_days || 0) * newQty);
        item.unskilled_total = round2((r.unskilled_days || 0) * newQty);
        // 表三丙：台班合计 = 台班定额 × 数量；合价 = 台班合计 × 单价（自动算）
        item.instrument_cost = round2((r.machine_qty_per_unit || 0) * newQty);
        item.total_cost = round2((r.machine_qty_per_unit || 0) * newQty * (r.machine_unit_price || 0));
        item._r_quantity = newQty;
      } else if (field === 'machine_qty_per_unit') {
        // 改台班定额时同步算台班合计与合价
        const inst = round2((value || 0) * (r.quantity || 0));
        item.instrument_cost = inst;
        item.total_cost = round2(inst * (r.machine_unit_price || 0));
      } else if (field === 'machine_unit_price') {
        // 改单价时同步算合价
        item.total_cost = round2((r.machine_qty_per_unit || 0) * (r.quantity || 0) * (value || 0));
      }
      return item;
    }));
  };

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${budgetType}-${Date.now()}-${Math.random()}`,
      quota_no: '', quota_name: '', unit: '', quantity: 0,
      skilled_days: 0, unskilled_days: 0,
      labor_cost: 0, material_cost: 0, machine_cost: 0,
      instrument_cost: 0, total_cost: 0, budget_type: budgetType,
      machine_name: '', machine_qty_per_unit: 0, machine_unit_price: 0,
      _r_quantity: 0, skilled_total: 0, unskilled_total: 0,
    }]);
  };

  const handleDelete = (key) => {
    setData(prev => prev.filter(r => r.key !== key));
  };

  const renderQuotaName = (v, r) => {
    const q = (r._search || '').toLowerCase();
    // 表三丙：只保留至少有一个「台班>0」的仪表的项目（无台班/台班为0的过滤掉）
    const usable = isConstruction
      ? quotaOptions
      : quotaOptions.filter(o => (o.machines || []).some(m => (m.machine_qty_per_unit || 0) > 0));
    const list = usable
      .filter(o => !q || (o.label || '').toLowerCase().includes(q))
      .map(o => ({ value: o.value, label: o.label }));
    return (
      <Select
        size="small" value={v || undefined} style={{ width: '100%' }}
        placeholder="请选择或搜索(如 母线)"
        showSearch searchValue={r._search || ''}
        onSearch={txt => updateSearch(r.key, txt)}
        options={list}
        filterOption={() => true}
        notFoundContent={list.length === 0 ? '请输入关键字搜索' : '无匹配'}
        onChange={val => {
          const opt = quotaOptions.find(o => o.value === val);
          applyQuota(r.key, opt);
          updateSearch(r.key, '');
        }}
        onBlur={() => updateSearch(r.key, '')}
      />
    );
  };

  const opRender = (_, r) => (
    <Button size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(r.key)}>删除</Button>
  );

  const numberInput = (key, field, value, step = 0.01) => (
    <InputNumber size="small" value={value} min={0} step={step} style={{ width: '100%' }}
      onChange={val => updateField(key, field, val || 0)} />
  );

  const columns = isConstruction ? [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '定额编号', dataIndex: 'quota_no', className: 'col-code', width: '12%', render: (v) => v || '' },
    { title: '项目名称', dataIndex: 'quota_name', width: '22%', render: renderQuotaName },
    { title: '单位', dataIndex: 'unit', width: '7%',
      render: (v, r) => <Input size="small" value={v || ''} onChange={e => updateField(r.key, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', align: 'right', width: '9%',
      render: (v, r) => <InputNumber size="small" value={v} min={0} step={0.01} style={{ width: '100%' }} onChange={val => updateField(r.key, 'quantity', val)} /> },
    { title: '技工(工日)', dataIndex: 'skilled_days', align: 'right', width: '10%', render: (v, r) => numberInput(r.key, 'skilled_days', v) },
    { title: '普工(工日)', dataIndex: 'unskilled_days', align: 'right', width: '10%', render: (v, r) => numberInput(r.key, 'unskilled_days', v) },
    { title: '技工合计', dataIndex: 'skilled_total', align: 'right', width: '11%', render: (_, r) => round2((r.quantity || 0) * (r.skilled_days || 0)).toFixed(2) },
    { title: '普工合计', dataIndex: 'unskilled_total', align: 'right', width: '11%', render: (_, r) => round2((r.quantity || 0) * (r.unskilled_days || 0)).toFixed(2) },
    { title: '操作', key: 'op', width: '6%', render: opRender },
  ] : [
    { title: '序号', key: 'seq', width: '4%', render: (_, __, i) => i + 1 },
    { title: '定额编号', dataIndex: 'quota_no', className: 'col-code', width: '10%', render: (v) => v || '' },
    { title: '项目名称', dataIndex: 'quota_name', width: '18%', render: renderQuotaName },
    { title: '单位', dataIndex: 'unit', width: '5%',
      render: (v, r) => <Input size="small" value={v || ''} onChange={e => updateField(r.key, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', align: 'right', width: '7%',
      render: (v, r) => <InputNumber size="small" value={v} min={0} step={0.01} style={{ width: '100%' }} onChange={val => updateField(r.key, 'quantity', val)} /> },
    { title: '仪表名称', dataIndex: 'machine_name', width: '16%', ellipsis: true,
      render: (v, r) => {
        const opts = (r._machines || [])
          .filter(mm => (mm.machine_qty_per_unit || 0) > 0)
          .map(mm => ({ value: mm.machine_name, label: mm.machine_name }));
        if (opts.length === 0) {
          return <Input size="small" value={v || ''} onChange={e => updateField(r.key, 'machine_name', e.target.value)} />;
        }
        return (
          <Select size="small" value={v || undefined} style={{ width: '100%' }}
            placeholder="请选择仪表" options={opts}
            onChange={val => handleMachineChange(r.key, val)} />
        );
      } },
    { title: '台班定额', dataIndex: 'machine_qty_per_unit', align: 'right', width: '9%', render: (v, r) => numberInput(r.key, 'machine_qty_per_unit', v, 0.0001) },
    { title: '单价(元)', dataIndex: 'machine_unit_price', align: 'right', width: '9%', render: (v, r) => numberInput(r.key, 'machine_unit_price', v) },
    { title: '台班合计', dataIndex: 'instrument_cost', align: 'right', width: '8%', render: (v, r) => numberInput(r.key, 'instrument_cost', v) },
    { title: '合价(元)', dataIndex: 'total_cost', align: 'right', width: '8%', render: (v, r) => numberInput(r.key, 'total_cost', v) },
    { title: '操作', key: 'op', width: '6%', render: opRender },
  ];

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.post(`/agent/budget-entries/by-session/${sessionId}/bulk-upsert`, {
        // 空载荷（把本段行全删光再保存）无法从 entries 推断分段 ⇒ 必须显式给，
        // 否则后端会连另一段（表三甲/表三丙共用一张表）一起删光。
        budget_type: budgetType,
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

  const sumSkilledTotal = data.reduce((s, r) => s + (r.skilled_days || 0) * (r.quantity || 0), 0);
  const sumUnskilledTotal = data.reduce((s, r) => s + (r.unskilled_days || 0) * (r.quantity || 0), 0);
  const sumInstr = data.reduce((s, r) => s + (r.instrument_cost || 0), 0);
  const sumTotal = data.reduce((s, r) => s + (r.total_cost || 0), 0);
  const totalCells = isConstruction ? [
    '合计', '—', '—', '—', '—', '—', '—',
    sumSkilledTotal.toFixed(2), sumUnskilledTotal.toFixed(2), '—',
  ] : [
    '合计', '—', '—', '—', '—', '—', '—', '—', '—',
    sumInstr.toFixed(2), sumTotal.toFixed(2), '—',
  ];
  const b = { fontWeight: 'bold' };

  return (
    <div className="budget-section" style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>{titleLabel}</strong>
        <Space>
          <Button size="small" icon={<PlusOutlined />} onClick={handleAdd}>新增行</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>
            保存修改
          </Button>
        </Space>
      </div>
      <Spin spinning={loading}>
        <Table
          dataSource={useMemo(() => data, [data])}
          columns={columns}
          pagination={false}
          size="small"
          bordered
          tableLayout="fixed"
          scroll={{ x: isConstruction ? 1000 : 1110, y: height || 400 }}
          summary={() => {
            if (!data.length) return null;
            return (
              <Table.Summary.Row>
                {totalCells.map((c, i) => (
                  <Table.Summary.Cell key={i} index={i}><span style={b}>{c}</span></Table.Summary.Cell>
                ))}
              </Table.Summary.Row>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableBudgetTable;
