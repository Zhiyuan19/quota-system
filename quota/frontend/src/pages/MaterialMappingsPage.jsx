import React, { useState, useEffect } from 'react';
import {
  Card, Table, Button, Modal, Form, Input, Select, Space, message,
  Popconfirm, Tooltip, InputNumber, Row, Col, Tag,
} from 'antd';
import {
  PlusOutlined, DeleteOutlined, EditOutlined,
} from '@ant-design/icons';
import api from '../api';

const MaterialMappingsPage = () => {
  const [mappings, setMappings] = useState([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editRecord, setEditRecord] = useState(null);
  const [filterType, setFilterType] = useState('');
  const [form] = Form.useForm();

  const loadMappings = async () => {
    setLoading(true);
    try {
      const params = { include_quota: true };
      if (filterType) params.material_type = filterType;
      const res = await api.get('/material-mappings', { params });
      setMappings(res.data);
    } catch { message.error('加载耗材映射规则失败'); }
    finally { setLoading(false); }
  };

  useEffect(() => { loadMappings(); }, [filterType]);

  const materialTypes = [...new Set(mappings.map(m => m.material_type))];

  const openCreate = () => {
    setEditRecord(null);
    form.resetFields();
    form.setFieldsValue({ sort_order: 0, odf: 'no' });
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
        await api.put(`/material-mappings/${editRecord.id}`, values);
        message.success('更新成功');
      } else {
        await api.post('/material-mappings', values);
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
      await api.delete(`/material-mappings/${id}`);
      message.success('已删除');
      loadMappings();
    } catch { message.error('删除失败'); }
  };

  const columns = [
    { title: '耗材类型', dataIndex: 'material_type', width: 110 },
    {
      title: '规格型号', dataIndex: 'spec_condition', width: 120,
      render: (v) => v || <span style={{ color: '#999' }}>通用</span>,
    },
    {
      title: '长度/截面', dataIndex: 'length_condition', width: 100,
      render: (v) => v || <span style={{ color: '#999' }}>不限</span>,
    },
    { title: '工序名称', dataIndex: 'process_name', width: 140, ellipsis: true },
    { title: '定额编号', dataIndex: 'quota_no', width: 100 },
    {
      title: '定额名称', dataIndex: 'matched_quota_name', width: 350, ellipsis: true,
      render: (v) => v || <span style={{ color: '#999' }}>—</span>,
    },
    { title: '单位', dataIndex: 'unit', width: 70 },
    {
      title: '接ODF', dataIndex: 'odf', width: 90,
      render: (v) =>
        v === 'yes' ? <Tag color="blue">是</Tag>
        : v === 'any' ? <Tag color="orange">不限</Tag>
        : <Tag>否</Tag>,
    },
    { title: '排序', dataIndex: 'sort_order', width: 60 },
    {
      title: '操作', width: 100, fixed: 'right',
      render: (_, record) => (
        <Space>
          <Tooltip title="编辑">
            <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(record)} />
          </Tooltip>
          <Popconfirm title="确认删除此映射规则？" onConfirm={() => deleteMapping(record.id)}>
            <Tooltip title="删除">
              <Button size="small" danger icon={<DeleteOutlined />} />
            </Tooltip>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="耗材映射规则管理"
      extra={
        <Space wrap>
          <Select
            allowClear
            placeholder="按耗材类型筛选"
            style={{ width: 160 }}
            value={filterType || undefined}
            onChange={(v) => setFilterType(v || '')}
            options={materialTypes.map(t => ({ label: t, value: t }))}
          />
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新建规则
          </Button>
        </Space>
      }
    >
      <Table
        dataSource={mappings}
        columns={columns}
        rowKey="id"
        loading={loading}
        pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
        size="small"
        scroll={{ x: 1200 }}
      />

      <Modal
        title={editRecord ? '编辑耗材映射规则' : '新建耗材映射规则'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        width={700}
      >
        <Form form={form} layout="vertical" onFinish={handleSubmit}>
          <Row gutter={16}>
            <Col span={8}>
              <Form.Item name="material_type" label="耗材类型" rules={[{ required: true }]}>
                <Input placeholder="如: 多模光纤" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="spec_condition" label="规格型号">
                <Input placeholder="如: LC-LC（空=通用）" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="length_condition" label="长度/截面">
                <Input placeholder="如: 15m以下（空=不限）" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="process_name" label="工序名称" rules={[{ required: true }]}>
            <Input placeholder="如: 放绑软光纤" />
          </Form.Item>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="quota_no" label="定额编号" rules={[{ required: true }]}>
                <Input placeholder="如: TSY1-079" />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="unit" label="单位" rules={[{ required: true }]}>
                <Input placeholder="条/百米条/台" />
              </Form.Item>
            </Col>
            <Col span={4}>
              <Form.Item name="sort_order" label="排序">
                <InputNumber min={0} step={1} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item name="odf" label="接ODF" rules={[{ required: true }]}>
                <Select>
                  <Select.Option value="no">否</Select.Option>
                  <Select.Option value="yes">是</Select.Option>
                  <Select.Option value="any">不限</Select.Option>
                </Select>
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>
    </Card>
  );
};

export default MaterialMappingsPage;
