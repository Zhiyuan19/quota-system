import React from 'react';
import { Button, Space, message, Typography } from 'antd';
import { ArrowLeftOutlined, DownloadOutlined, FileExcelOutlined } from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import EditableBudgetTable from '../components/EditableBudgetTable';
import EditableMaterialTable from '../components/EditableMaterialTable';
import EditableEquipmentTable from '../components/EditableEquipmentTable';
import EditableIntegrationWorkloadTable from '../components/EditableIntegrationWorkloadTable';
import api from '../api';
import '../budgetEditor.css';

const { Text } = Typography;

const BudgetEditorPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  const handleDownload = async () => {
    try {
      const res = await api.get(`/agent/sessions/${sessionId}/download`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', '预算表.xlsx');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      message.error('下载失败');
    }
  };

  return (
    <div className="budget-editor" style={{ display: 'flex', flexDirection: 'column', height: '100vh', background: '#f3f5f8' }}>
      {/* 顶部栏 */}
      <div className="budget-header" style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        padding: '12px 24px', borderBottom: '1px solid #e8e8e8',
      }}>
        <Space>
          <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => navigate('/agent')} size="large">
            返回预算助手
          </Button>
          <Text strong style={{ fontSize: 16 }}>预算表编辑器</Text>
        </Space>
        <Space>
          <Button
            icon={<FileExcelOutlined />}
            size="large"
            onClick={() => navigate(`/agent/${sessionId}/workbook`)}
          >
            在线预览
          </Button>
          <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownload} size="large">
            下载预算表
          </Button>
        </Space>
      </div>

      {/* 4 段可编辑预算表 */}
      <div className="budget-scroll" style={{ flex: 1, overflow: 'auto', padding: 16 }}>
        <EditableBudgetTable sessionId={Number(sessionId)} budgetType="construction" />
        <div style={{ marginTop: 16 }}>
          <EditableBudgetTable sessionId={Number(sessionId)} budgetType="instrument" />
        </div>
        <div style={{ marginTop: 16 }}>
          <EditableMaterialTable sessionId={Number(sessionId)} />
        </div>
        <div style={{ marginTop: 16 }}>
          <EditableEquipmentTable sessionId={Number(sessionId)} />
        </div>
        <div style={{ marginTop: 16 }}>
          <EditableIntegrationWorkloadTable sessionId={Number(sessionId)} />
        </div>
      </div>
    </div>
  );
};

export default BudgetEditorPage;