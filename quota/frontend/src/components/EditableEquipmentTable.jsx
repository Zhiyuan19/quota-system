import React, { useEffect, useState, useCallback } from 'react';
import { Table, Button, InputNumber, Input, Checkbox, message, Spin, Space, Row, Col, Select } from 'antd';
import { PlusOutlined, SaveOutlined } from '@ant-design/icons';
import {
  getEquipment, saveEquipment,
  getEquipmentBudgetConfig, setEquipmentBudgetConfig,
} from '../lib/api/table4';

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableEquipmentTable = ({ sessionId }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [config, setConfig] = useState({
    logistics_rate: 5.17, warehouse_rate: 3.64, delivery_rate: 2.63,
    e2e_delivery_rate: 1.34, wh2_rate: 3.64, delivery2_rate: 0.46,
  });

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const [rows, cfg] = await Promise.all([getEquipment(sessionId), getEquipmentBudgetConfig(sessionId)]);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
      // 后端存小数，前端显示百分比
      setConfig({
        logistics_rate: round2((cfg.logistics_rate || 0.0517) * 100),
        warehouse_rate: round2((cfg.warehouse_rate || 0.0364) * 100),
        delivery_rate: round2((cfg.delivery_rate || 0.0263) * 100),
        e2e_delivery_rate: round2((cfg.e2e_delivery_rate || 0.0134) * 100),
        wh2_rate: round2((cfg.wh2_rate || 0.0364) * 100),
        delivery2_rate: round2((cfg.delivery2_rate || 0.0046) * 100),
      });
    } catch (e) {
      if (e.response?.status !== 404) console.error('load equipment failed', e);
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${Date.now()}`,
      equipment_name: '', equipment_spec: '', unit: '', quantity: 0, unit_price: 0,
      material_code: '', needs_installation: true, remark: '', sort_order: prev.length,
    }]);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = data.map((r, i) => ({
        equipment_name: r.equipment_name || '',
        equipment_spec: r.equipment_spec || '',
        unit: r.unit || '',
        quantity: r.quantity || 0,
        unit_price: r.unit_price || 0,
        material_code: r.material_code || '',
        needs_installation: !!r.needs_installation,
        category_group: r.category_group || '',
        equipment_category: r.equipment_category || '二',
        remark: r.remark || '',
        sort_order: r.sort_order ?? i,
      }));
      await saveEquipment(sessionId, payload);
      message.success('已保存');
      await load();
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveConfig = async () => {
    try {
      await setEquipmentBudgetConfig(sessionId, {
        logistics_rate: (config.logistics_rate || 0) / 100,
        warehouse_rate: (config.warehouse_rate || 0) / 100,
        delivery_rate: (config.delivery_rate || 0) / 100,
        e2e_delivery_rate: (config.e2e_delivery_rate || 0) / 100,
        wh2_rate: (config.wh2_rate || 0) / 100,
        delivery2_rate: (config.delivery2_rate || 0) / 100,
      });
      message.success('附加费百分比已保存');
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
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
    { title: '器材名称', dataIndex: 'equipment_name', width: '16%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'equipment_name', e.target.value)} /> },
    { title: '规格程式', dataIndex: 'equipment_spec', width: '16%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'equipment_spec', e.target.value)} /> },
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
    { title: '物料代码', dataIndex: 'material_code', className: 'col-code', width: '10%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_code', e.target.value)} /> },
    { title: '需安装', dataIndex: 'needs_installation', width: '6%',
      render: (v, _, i) => <Checkbox checked={!!v} onChange={e => updateField(i, 'needs_installation', e.target.checked)} /> },
    { title: '大类', dataIndex: 'equipment_category', width: '8%',
      render: (v, _, i) => (
        <Select size="small" value={v || '二'}
          style={{ width: '100%' }}
          options={[
            { value: '一', label: '一配套器材' },
            { value: '二', label: '二主合同设备' },
            { value: '三', label: '三利旧/搬迁' },
            { value: '四', label: '四通用软件' },
            { value: '五', label: '五应用软件' },
          ]}
          onChange={val => updateField(i, 'equipment_category', val)} />
      )},
  ];

  // 派生：3 个附加费 + 合计
  const subtotal = data.reduce((s, r) => s + (r.quantity || 0) * (r.unit_price || 0), 0);
  const lr = (config.logistics_rate || 0) / 100;
  const wr = (config.warehouse_rate || 0) / 100;
  const dr = (config.delivery_rate || 0) / 100;
  const logistics = round2(subtotal * lr);
  const warehouse = round2(subtotal * wr);
  const delivery = round2(subtotal * dr);
  const grandTotal = round2(subtotal + logistics + warehouse + delivery);
  const b = { fontWeight: 'bold' };

  return (
    <div className="budget-section" style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>表四设备（国内设备表）</strong>
        <Space>
          <Button size="small" icon={<PlusOutlined />} onClick={handleAdd}>新增行</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>保存修改</Button>
        </Space>
      </div>

      {/* 附加费配置区 */}
      <Row className="budget-config-bar" gutter={16} style={{ marginBottom: 8, padding: '8px 12px', background: '#fafafa', borderRadius: 4 }}>
        <Col>
          <span style={{ marginRight: 8 }}>干线物流费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.logistics_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, logistics_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>省库仓储费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.warehouse_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, warehouse_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>末端配送费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.delivery_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, delivery_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <Button size="small" style={{ marginLeft: 16 }} onClick={handleSaveConfig}>保存附加费</Button>
        </Col>
        <Col>
          <span style={{ marginRight: 8 }}>端到端配送费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.e2e_delivery_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, e2e_delivery_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>省库仓储费(二)：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.wh2_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, wh2_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>末端配送费(二)：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.delivery2_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, delivery2_rate: v || 0 }))}
            style={{ width: 90 }}
          />
        </Col>
      </Row>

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
            return (
              <>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span style={b}>小计1（明细合计）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span style={b}>{subtotal.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span style={b}>{(subtotal * 0.13).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span style={b}>{(subtotal * 1.13).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>干线物流费（小计1×{(lr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{logistics.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(logistics*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(logistics*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>省库仓储费（小计1×{(wr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{warehouse.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(warehouse*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(warehouse*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>末端配送费（小计1×{(dr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{delivery.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(delivery*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(delivery*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span style={{ ...b, color: '#C00000' }}>合计一（配套设备合计）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span style={{ ...b, color: '#C00000' }}>{grandTotal.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span style={{ ...b, color: '#C00000' }}>{((subtotal*0.13) + (logistics+warehouse+delivery)*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span style={{ ...b, color: '#C00000' }}>{(subtotal*1.13 + (logistics+warehouse+delivery)*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
              </>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableEquipmentTable;
