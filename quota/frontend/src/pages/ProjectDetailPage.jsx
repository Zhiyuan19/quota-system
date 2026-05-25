import React, { useState, useEffect } from 'react';
import {
  Card, Table, Button, Upload, Space, Tag, message, Steps, Modal,
  Select, Descriptions, Divider, InputNumber, Tabs, Alert,
} from 'antd';
import {
  UploadOutlined, ThunderboltOutlined, CheckCircleOutlined,
  DownloadOutlined, FileExcelOutlined, ToolOutlined, LinkOutlined,
} from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import api from '../api';

const { Dragger } = Upload;

const ProjectDetailPage = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const [project, setProject] = useState(null);
  const [items, setItems] = useState([]);
  const [matches, setMatches] = useState([]);
  const [budgetInfo, setBudgetInfo] = useState(null);
  const [loading, setLoading] = useState(false);
  const [currentStep, setCurrentStep] = useState(0);
  const [matchModal, setMatchModal] = useState(null); // { item, matches }
  const [budgetResult, setBudgetResult] = useState(null);

  const loadProject = async () => {
    try {
      const res = await api.get(`/projects/${id}`);
      setProject(res.data);
      const statusMap = { draft: 0, matched: 1, budgeted: 2 };
      setCurrentStep(statusMap[res.data.status] || 0);
    } catch {
      message.error('加载项目失败');
      navigate('/projects');
    }
  };

  const loadItems = async () => {
    try {
      const res = await api.get(`/projects/${id}/items`);
      setItems(res.data);
    } catch {
      // ignore
    }
  };

  const loadMatches = async () => {
    try {
      const res = await api.get(`/projects/${id}/matches`);
      setMatches(res.data);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadProject();
    loadItems();
    loadMatches();
  }, [id]);

  // 上传文件
  const handleUpload = async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    setLoading(true);
    try {
      const res = await api.post(`/projects/${id}/upload`, formData);
      message.success(`已解析 ${res.data.length} 条物料`);
      loadItems();
      loadProject();
    } catch (err) {
      message.error(err.response?.data?.detail || '上传失败');
    } finally {
      setLoading(false);
    }
    return false; // 阻止默认上传
  };

  // 执行匹配
  const handleMatch = async () => {
    setLoading(true);
    try {
      const res = await api.post(`/projects/${id}/match`);
      message.success(res.data.message);
      loadMatches();
      loadProject();
    } catch (err) {
      message.error('匹配失败');
    } finally {
      setLoading(false);
    }
  };

  // 确认匹配
  const confirmMatch = async (matchId, status) => {
    try {
      await api.put('/projects/matches/confirm', {
        matches: [{ match_id: matchId, status }],
      });
      message.success('已更新');
      loadMatches();
    } catch {
      message.error('操作失败');
    }
  };

  // 从匹配结果创建映射规则
  const createMappingFromMatch = async (item, match) => {
    try {
      await api.post('/mappings', {
        source_name: item.source_name,
        source_category: item.category || '',
        quota_id: match.quota_id,
        unit_ratio: match.quantity_ratio || 1.0,
        notes: `从项目匹配创建，${match.match_reason}`,
      });
      message.success(`已创建映射规则: ${item.source_name} → ${match.quota_no}`);
      loadMatches();
    } catch (err) {
      message.error(err.response?.data?.detail || '创建映射失败');
    }
  };

  // 生成预算
  const handleBudget = async () => {
    setLoading(true);
    try {
      const res = await api.post(`/projects/${id}/budget`);
      setBudgetResult(res.data);
      message.success(res.data.message);
      loadProject();
    } catch {
      message.error('生成预算失败');
    } finally {
      setLoading(false);
    }
  };

  // 导出
  const handleExport = async () => {
    try {
      const res = await api.get(`/projects/${id}/export`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `预算表_${project?.name}.xlsx`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      message.error('导出失败');
    }
  };

  // ── 物料列表 ──
  const itemColumns = [
    { title: '序号', dataIndex: 'seq', width: 60 },
    { title: '物料名称', dataIndex: 'source_name', width: 250 },
    { title: '规格型号', dataIndex: 'specification', ellipsis: true },
    { title: '单位', dataIndex: 'unit', width: 60 },
    { title: '数量', dataIndex: 'quantity', width: 80 },
    {
      title: '匹配',
      width: 100,
      render: (_, record) => {
        const itemMatches = matches.find(m => m.item.id === record.id);
        const cnt = itemMatches?.matches?.filter(m => m.status === 'confirmed').length || 0;
        const pending = itemMatches?.matches?.filter(m => m.status === 'pending').length || 0;
        return (
          <Space>
            {cnt > 0 && <Tag color="green">{cnt}条已确认</Tag>}
            {pending > 0 && <Tag color="orange">{pending}条待确认</Tag>}
            {cnt === 0 && pending === 0 && <Tag>未匹配</Tag>}
          </Space>
        );
      },
    },
    {
      title: '操作',
      width: 120,
      render: (_, record) => {
        const itemMatches = matches.find(m => m.item.id === record.id);
        return (
          <Button size="small" onClick={() => {
            setMatchModal({ item: record, matches: itemMatches?.matches || [] });
          }}>
            查看匹配
          </Button>
        );
      },
    },
  ];

  // ── 匹配弹窗 ──
  const matchDetail = () => {
    if (!matchModal) return null;
    const { item, matches: itemMatches } = matchModal;

    return (
      <Modal
        title={`匹配结果 - ${item.source_name}`}
        open={!!matchModal}
        onCancel={() => setMatchModal(null)}
        width={700}
        footer={null}
      >
        <Descriptions column={2} size="small">
          <Descriptions.Item label="物料名称">{item.source_name}</Descriptions.Item>
          <Descriptions.Item label="规格">{item.specification}</Descriptions.Item>
          <Descriptions.Item label="数量">{item.quantity}</Descriptions.Item>
          <Descriptions.Item label="单位">{item.unit}</Descriptions.Item>
        </Descriptions>
        <Divider />
        {itemMatches.length === 0 ? (
          <Alert message="暂无匹配结果，请先执行定额匹配" type="info" />
        ) : (
          <Table
            dataSource={itemMatches}
            rowKey="id"
            pagination={false}
            size="small"
            columns={[
              { title: '定额编号', dataIndex: 'quota_no', width: 120 },
              { title: '定额名称', dataIndex: 'quota_name', ellipsis: true },
              {
                title: '置信度', dataIndex: 'confidence', width: 80,
                render: (v) => `${(v * 100).toFixed(0)}%`,
              },
              { title: '匹配理由', dataIndex: 'match_reason', ellipsis: true },
              {
                title: '状态', dataIndex: 'status', width: 100,
                render: (s) => {
                  const map = { pending: <Tag color="orange">待确认</Tag>, confirmed: <Tag color="green">已确认</Tag>, rejected: <Tag color="red">已拒绝</Tag> };
                  return map[s] || s;
                },
              },
              {
                title: '操作', width: 240,
                render: (_, record) => (
                  <Space>
                    {record.status === 'pending' && (
                      <>
                        <Button size="small" type="primary"
                          onClick={() => confirmMatch(record.id, 'confirmed')}>
                          确认
                        </Button>
                        <Button size="small" danger
                          onClick={() => confirmMatch(record.id, 'rejected')}>
                          拒绝
                        </Button>
                      </>
                    )}
                    {record.status !== 'pending' && (
                      <Button size="small"
                        onClick={() => confirmMatch(record.id, 'pending')}>
                        重置
                      </Button>
                    )}
                    <Button size="small" icon={<LinkOutlined />}
                      onClick={() => createMappingFromMatch(item, record)}>
                      创建映射
                    </Button>
                  </Space>
                ),
              },
            ]}
          />
        )}
      </Modal>
    );
  };

  return (
    <div>
      <Card
        title={<Space>
          <Button onClick={() => navigate('/projects')}>← 返回</Button>
          <span>{project?.name}</span>
          <Tag>{project?.status === 'draft' ? '草稿' : project?.status === 'matched' ? '已匹配' : '已预算'}</Tag>
        </Space>}
        extra={
          <Space>
            <Button icon={<DownloadOutlined />} onClick={handleExport}
              disabled={project?.status !== 'budgeted'}>
              导出Excel
            </Button>
          </Space>
        }
      >
        <Steps
          current={currentStep}
          items={[
            { title: '上传物料清单', icon: <UploadOutlined /> },
            { title: '定额匹配审核', icon: <ThunderboltOutlined /> },
            { title: '生成预算表', icon: <FileExcelOutlined /> },
          ]}
          style={{ marginBottom: 24 }}
        />

        {/* 步骤1: 上传 */}
        <Card size="small" title="上传物料清单" style={{ marginBottom: 16 }}>
          <Dragger
            accept=".xlsx,.xls,.csv"
            showUploadList={false}
            beforeUpload={handleUpload}
            disabled={loading}
          >
            <p className="ant-upload-drag-icon"><UploadOutlined /></p>
            <p>点击或拖拽 Excel/CSV 文件到此区域上传</p>
            <p>支持 .xlsx、.xls、.csv 格式，系统自动识别列名</p>
          </Dragger>
          {items.length > 0 && (
            <Alert
              style={{ marginTop: 12 }}
              message={`已解析 ${items.length} 条物料`}
              type="success"
              showIcon
            />
          )}
        </Card>

        {/* 步骤2: 执行匹配 */}
        <Card size="small" title="定额匹配" style={{ marginBottom: 16 }}>
          <Space>
            <Button type="primary" icon={<ThunderboltOutlined />}
              onClick={handleMatch} loading={loading}
              disabled={items.length === 0}>
              执行定额匹配
            </Button>
            <span style={{ color: '#999' }}>
              系统将按"精确匹配 → 关键词匹配 → AI语义匹配"三级策略自动匹配
            </span>
          </Space>
        </Card>

        {/* 物料与匹配结果表格 */}
        <Table
          dataSource={items}
          columns={itemColumns}
          rowKey="id"
          loading={loading}
          pagination={false}
          size="small"
          scroll={{ x: 800 }}
        />

        {/* 步骤3: 生成预算 */}
        <Divider />
        <Space style={{ marginTop: 16 }}>
          <Button type="primary" icon={<CheckCircleOutlined />}
            onClick={handleBudget} loading={loading}
            disabled={currentStep < 1}>
            生成预算表
          </Button>
          {budgetResult && (
            <Alert
              message={`建安预算表: ${budgetResult.construction_count} 条, 仪表费预算表: ${budgetResult.instrument_count} 条`}
              type="success" showIcon
            />
          )}
        </Space>
      </Card>

      {matchDetail()}
    </div>
  );
};

export default ProjectDetailPage;
