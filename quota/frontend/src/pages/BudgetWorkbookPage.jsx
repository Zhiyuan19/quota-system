import { Button, Space, Typography } from 'antd';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import BudgetWorkbook from '../components/BudgetWorkbook';

const { Text } = Typography;

const BudgetWorkbookPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', background: '#f3f5f8' }}>
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        padding: '12px 24px', borderBottom: '1px solid #e8e8e8', background: '#fff',
      }}>
        <Space>
          <Button
            type="text"
            icon={<ArrowLeftOutlined />}
            size="large"
            onClick={() => navigate(`/agent/${sessionId}/budget`)}
          >
            返回预算表编辑器
          </Button>
          <Text strong style={{ fontSize: 16 }}>预算表在线预览</Text>
          <Text type="secondary">数据区可编辑 · 灰底只读</Text>
        </Space>
      </div>
      <div style={{ flex: 1, minHeight: 0, padding: 16 }}>
        <BudgetWorkbook sessionId={Number(sessionId)} />
      </div>
    </div>
  );
};

export default BudgetWorkbookPage;
