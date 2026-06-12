import React, { useState, useEffect } from 'react';
import {
  Card, Table, Button, Modal, Form, Input, Select, Space, message,
  Tag, Popconfirm, Tooltip, InputNumber, Switch, Row, Col, Collapse,
} from 'antd';
import {
  PlusOutlined, DeleteOutlined, EditOutlined,
} from '@ant-design/icons';
import api from '../api';

const EQUIPMENT_TYPES = [
  { label: '服务器', value: 'server' },
  { label: '服务器板卡', value: 'server_card' },
  { label: '交换机', value: 'switch' },
  { label: '交换机板卡', value: 'switch_card' },
  { label: '路由器', value: 'router' },
  { label: '路由器板卡', value: 'router_card' },
  { label: '安全设备', value: 'security' },
  { label: '光模块', value: 'optical_module' },
  { label: '光保护器', value: 'optical_protector' },
  { label: '存储', value: 'storage' },
  { label: '机柜', value: 'cabinet' },
  { label: '电源分配', value: 'pdu' },
  { label: '理线器/集线器', value: 'cable_mgmt' },
];

const EquipmentMappingsPage = () => {
  const [mappings, setMappings] = useState([]);
  const [loading, setLoading] = useState(false);
  const [filterType, setFilterType] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editRecord, setEditRecord] = useState(null);
  const [form] = Form.useForm();

  const loadMappings = async () => {
    setLoading(true);
    try {
      const params = { include_quota: true };
      if (filterType) params.equipment_type = filterType;
      const res = await api.get('/equipment-mappings', { params });
      setMappings(res.data);
    } catch { message.error('加载设备映射规则失败'); }
    finally { setLoading(false); }
  };

  useEffect(() => { loadMappings(); }, [filterType]);

  const openCreate = () => {
    setEditRecord(null);
    form.resetFields();
    form.setFieldsValue({
      per_device: 1.0,
      factor: 1.0,
      sort_order: 0,
      is_demolition: false,
      conditions: '{}',
    });
    setModalOpen(true);
  };

  const openEdit = (record) => {
    setEditRecord(record);
    form.setFieldsValue(record);
    setModalOpen(true);
  };

  const handleSubmit = async (values) => {
    try {
      if (editRecord) {
        await api.put(`/equipment-mappings/${editRecord.id}`, values);
        message.success('更新成功');
      } else {
        await api.post('/equipment-mappings', values);
        message.success('创建成功');
      }
      setModalOpen(false);
      form.resetFields();
      loadMappings();
    } catch (err) {
      message.error(err.response?.data?.detail || '操作失败');
    }
  };

  const deleteMapping = async (id) => {
    try {
      await api.delete(`/equipment-mappings/${id}`);
      message.success('已删除');
      loadMappings();
    } catch { message.error('删除失败'); }
  };

  // 按 (equipment_type + conditions + is_demolition) 分组
  const groupMappings = () => {
    const groups = {};
    mappings.forEach(m => {
      const key = `${m.equipment_type}|${m.conditions || '{}'}|${m.is_demolition}`;
      if (!groups[key]) {
        groups[key] = {
          equipment_type: m.equipment_type,
          conditions: m.conditions || '{}',
          is_demolition: m.is_demolition,
          steps: [],
        };
      }
      groups[key].steps.push(m);
    });
    return Object.values(groups);
  };

  const renderConditions = (condStr) => {
    try {
      const cond = JSON.parse(condStr || '{}');
      const entries = Object.entries(cond);
      if (entries.length === 0) return <Tag>通用</Tag>;
      return entries.map(([k, v]) => (
        <Tag key={k} color="blue" style={{ marginBottom: 2 }}>{k}={v}</Tag>
      ));
    } catch {
      return <Tag color="red">无效</Tag>;
    }
  };

  const stepColumns = [
    { title: '定额编号', dataIndex: 'quota_no', width: 110 },
    { title: '工序名称', dataIndex: 'process_name', width: 200, ellipsis: true },
    { title: '定额名称', dataIndex: 'matched_quota_name', width: 280, ellipsis: true,
      render: (v) => v ? <Tooltip title={v}>{v}</Tooltip> : <span style={{ color: '#999' }}>未匹配</span>,
    },
    { title: '单位', dataIndex: 'unit', width: 50 },
    { title: '每台数量', dataIndex: 'per_device', width: 70,
      render: (v) => v !== 1.0 ? `×${v}` : '-',
    },
    { title: '系数', dataIndex: 'factor', width: 60,
      render: (v) => v !== 1.0 ? v : '-',
    },
    {
      title: '步骤类型', dataIndex: 'step_type', width: 100,
      render: (v) => {
        if (!v) return '—';
        const colorMap = { install: 'blue', commission: 'orange' };
        const labelMap = { install: '安装', commission: '调测' };
        return <Tag color={colorMap[v]}>{labelMap[v] || v}</Tag>;
      },
    },
    {
      title: '操作', width: 80,
      render: (_, record) => (
        <Space>
          <Tooltip title="编辑"><Button size="small" icon={<EditOutlined />} onClick={() => openEdit(record)} /></Tooltip>
          <Popconfirm title="确认删除？" onConfirm={() => deleteMapping(record.id)}>
            <Tooltip title="删除"><Button size="small" danger icon={<DeleteOutlined />} /></Tooltip>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="设备映射规则管理"
      extra={
        <Space wrap>
          <Select
            allowClear
            placeholder="按设备类型筛选"
            style={{ width: 160 }}
            value={filterType || undefined}
            onChange={(v) => setFilterType(v || '')}
            options={EQUIPMENT_TYPES}
          />
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新建规则
          </Button>
        </Space>
      }
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>加载中...</div>
      ) : (
        <Collapse
          defaultActiveKey={groupMappings().map((_, i) => String(i))}
          items={groupMappings().map((group, gi) => {
            const typeLabel = EQUIPMENT_TYPES.find(t => t.value === group.equipment_type)?.label || group.equipment_type;
            return {
              key: String(gi),
              label: (
                <Space>
                  <strong>{typeLabel}</strong>
                  {renderConditions(group.conditions)}
                  {group.is_demolition ? <Tag color="red">拆除</Tag> : <Tag color="green">安装</Tag>}
                  <Tag>{group.steps.length} 步</Tag>
                </Space>
              ),
              children: (
                <Table
                  dataSource={group.steps}
                  columns={stepColumns}
                  rowKey="id"
                  pagination={false}
                  size="small"
                  bordered
                />
              ),
            };
          })}
        />
      )}

      <Modal
        title={editRecord ? '编辑设备映射规则' : '新建设备映射规则'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        width={700}
      >
        <Form form={form} layout="vertical" onFinish={handleSubmit}>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="equipment_type" label="设备类型" rules={[{ required: true }]}>
                <Select options={EQUIPMENT_TYPES} placeholder="选择设备类型" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="conditions" label="匹配条件 (JSON)" initialValue="{}">
                <Input.TextArea rows={2} placeholder='{"grade": "high", "commissioning_method": "厂家调测"}' />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="is_demolition" label="类型" valuePropName="checked">
                <Switch checkedChildren="拆除" unCheckedChildren="安装" />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="step_type" label="步骤类型">
                <Select allowClear placeholder="自动判断" options={[
                  { value: 'install', label: '安装' },
                  { value: 'commission', label: '调测' },
                ]} />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="process_name" label="工序名称" rules={[{ required: true }]}>
            <Input placeholder="如：高端交换机机箱安装" />
          </Form.Item>
          <Form.Item name="quota_no" label="定额编号" rules={[{ required: true }]}>
            <Input placeholder="如：TSY3-032" />
          </Form.Item>
          <Row gutter={16}>
            <Col span={6}>
              <Form.Item name="unit" label="单位" rules={[{ required: true }]}>
                <Input placeholder="台/块/个" />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="per_device" label="每台设备数量">
                <InputNumber min={0.01} step={0.1} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="factor" label="系数">
                <InputNumber min={0.01} step={0.1} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="sort_order" label="排序">
                <InputNumber min={0} step={1} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>
    </Card>
  );
};

export default EquipmentMappingsPage;
