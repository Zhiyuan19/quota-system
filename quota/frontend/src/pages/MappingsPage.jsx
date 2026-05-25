import React, { useState, useEffect } from 'react';
import {
  Card, Table, Button, Modal, Form, Input, Select, Space, message,
  Tag, Popconfirm, Upload, Tooltip, InputNumber, Row, Col, Alert,
} from 'antd';
import {
  PlusOutlined, SearchOutlined, DeleteOutlined, EditOutlined,
  DownloadOutlined, UploadOutlined, FileAddOutlined,
} from '@ant-design/icons';
import api from '../api';

const MappingsPage = () => {
  const [mappings, setMappings] = useState([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editRecord, setEditRecord] = useState(null);
  const [quotas, setQuotas] = useState([]);
  const [form] = Form.useForm();

  const loadMappings = async () => {
    setLoading(true);
    try {
      const params = { page: 1, page_size: 200 };
      if (search) params.q = search;
      if (category) params.category = category;
      const res = await api.get('/mappings', { params });
      setMappings(res.data);
    } catch { message.error('加载映射规则失败'); }
    finally { setLoading(false); }
  };

  useEffect(() => { loadMappings(); }, [search, category]);

  const searchQuotas = async (q) => {
    try {
      const params = q ? { q, limit: 500 } : { limit: 200 };
      const res = await api.get('/quotas/search', { params });
      setQuotas(res.data);
    } catch { /* ignore */ }
  };

  // 新建
  const openCreate = () => {
    setEditRecord(null);
    form.resetFields();
    searchQuotas('');  // 加载前100条定额作为候选
    setModalOpen(true);
  };

  // 编辑
  const openEdit = (record) => {
    setEditRecord(record);
    form.setFieldsValue({
      source_name: record.source_name,
      source_category: record.source_category,
      quota_id: record.quota_id,
      unit_ratio: record.unit_ratio,
      notes: record.notes,
    });
    searchQuotas('');  // 加载前100条定额作为候选
    setModalOpen(true);
  };

  const handleSubmit = async (values) => {
    try {
      if (editRecord) {
        await api.put(`/mappings/${editRecord.id}`, values);
        message.success('更新成功');
      } else {
        await api.post('/mappings', values);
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
      await api.delete(`/mappings/${id}`);
      message.success('已删除');
      loadMappings();
    } catch { message.error('删除失败'); }
  };

  // 导出 CSV
  const handleExport = async () => {
    try {
      const params = {};
      if (search) params.q = search;
      if (category) params.category = category;
      const res = await api.get('/mappings/export/csv', {
        params,
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', 'mapping_rules.csv');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      message.success('导出成功');
    } catch { message.error('导出失败'); }
  };

  // 导入 CSV
  const handleImport = async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await api.post('/mappings/import-csv', formData);
      message.success(res.data.message);
      loadMappings();
    } catch (err) {
      message.error(err.response?.data?.detail || '导入失败');
    }
    return false;
  };

  // 从项目自动生成
  const [autoModalOpen, setAutoModalOpen] = useState(false);
  const [projects, setProjects] = useState([]);
  const [selectedProject, setSelectedProject] = useState(null);
  const [minConfidence, setMinConfidence] = useState(0.8);
  const [generating, setGenerating] = useState(false);
  const [genResult, setGenResult] = useState(null);

  const openAutoGenerate = async () => {
    setGenResult(null);
    setSelectedProject(null);
    try {
      const res = await api.get('/projects');
      setProjects(res.data);
      setAutoModalOpen(true);
    } catch { message.error('加载项目列表失败'); }
  };

  const handleAutoGenerate = async () => {
    if (!selectedProject) {
      message.warning('请选择项目');
      return;
    }
    setGenerating(true);
    try {
      const res = await api.post(`/mappings/auto-generate/${selectedProject}`, null, {
        params: { min_confidence: minConfidence },
      });
      setGenResult(res.data);
      message.success(`已生成 ${res.data.length} 条映射规则`);
      loadMappings();
    } catch (err) {
      message.error(err.response?.data?.detail || '自动生成失败');
    } finally {
      setGenerating(false);
    }
  };

  const columns = [
    { title: '源物料名称', dataIndex: 'source_name', width: 250, ellipsis: true },
    {
      title: '类别', dataIndex: 'source_category', width: 100,
      render: (v) => v ? <Tag>{v}</Tag> : '-',
    },
    { title: '匹配定额编号', dataIndex: 'quota_no', width: 120 },
    { title: '定额名称', dataIndex: 'quota_name', ellipsis: true },
    {
      title: '转换系数', dataIndex: 'unit_ratio', width: 100,
      render: (v) => `×${v}`,
    },
    {
      title: '来源', dataIndex: 'is_auto', width: 80,
      render: (v) => v ? <Tag color="blue">自动</Tag> : <Tag color="green">人工</Tag>,
    },
    {
      title: '操作', width: 140, fixed: 'right',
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

  // 提取所有可用类别
  const categories = [...new Set(mappings.map(m => m.source_category).filter(Boolean))];

  return (
    <Card
      title="映射规则管理"
      extra={
        <Space wrap>
          <Select
            allowClear
            placeholder="按类别筛选"
            style={{ width: 120 }}
            value={category || undefined}
            onChange={(v) => setCategory(v || '')}
            options={categories.map(c => ({ label: c, value: c }))}
          />
          <Input.Search
            placeholder="搜索物料名称"
            onSearch={(v) => setSearch(v)}
            allowClear
            style={{ width: 220 }}
          />
          <Button icon={<DownloadOutlined />} onClick={handleExport}>
            导出CSV
          </Button>
          <Upload accept=".csv" showUploadList={false} beforeUpload={handleImport}>
            <Button icon={<UploadOutlined />}>导入CSV</Button>
          </Upload>
          <Button icon={<FileAddOutlined />} onClick={openAutoGenerate}>
            从项目生成
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新建映射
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
        scroll={{ x: 900 }}
      />

      {/* 新建/编辑弹窗 */}
      <Modal
        title={editRecord ? '编辑映射规则' : '新建映射规则'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        width={640}
      >
        <Form form={form} layout="vertical" onFinish={handleSubmit}>
          <Form.Item name="source_name" label="源物料名称" rules={[{ required: true }]}>
            <Input placeholder="输入完整的物料名称用于精确匹配" />
          </Form.Item>
          <Form.Item name="source_category" label="物料类别">
            <Input placeholder="如：电缆、设备、管材等" />
          </Form.Item>
          <Form.Item name="quota_id" label="匹配定额" rules={[{ required: true }]}>
            <Select
              showSearch
              placeholder="搜索并选择定额"
              filterOption={false}
              onSearch={searchQuotas}
              labelInValue={false}
              options={quotas.map(q => ({
                label: `${q.quota_no} - ${q.name}`,
                value: q.id,
              }))}
            />
          </Form.Item>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="unit_ratio" label="数量转换系数" initialValue={1}>
                <InputNumber min={0.01} step={0.1} style={{ width: '100%' }}
                  placeholder="1.0 表示一一对应" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="notes" label="备注">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      {/* 从项目自动生成弹窗 */}
      <Modal
        title="从项目已确认匹配生成映射规则"
        open={autoModalOpen}
        onCancel={() => setAutoModalOpen(false)}
        onOk={handleAutoGenerate}
        confirmLoading={generating}
        width={500}
      >
        <Form layout="vertical">
          <Form.Item label="选择项目" required>
            <Select
              placeholder="选择项目"
              style={{ width: '100%' }}
              value={selectedProject}
              onChange={setSelectedProject}
              options={projects.map(p => ({
                label: `${p.name} (${p.status})`,
                value: p.id,
              }))}
            />
          </Form.Item>
          <Form.Item label="最低置信度">
            <InputNumber
              min={0.1} max={1} step={0.1}
              value={minConfidence}
              onChange={setMinConfidence}
              style={{ width: 120 }}
            />
            <span style={{ marginLeft: 8, color: '#999' }}>
              仅对置信度 &ge; {minConfidence} 的匹配生成规则
            </span>
          </Form.Item>
        </Form>
        {genResult && (
          <Alert
            type="success"
            showIcon
            message={`已生成 ${genResult.length} 条映射规则`}
          />
        )}
      </Modal>
    </Card>
  );
};

export default MappingsPage;
