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
            onClick={() => {
              // 回预算助手聊天页并**恢复当前会话**：聊天页只在挂载时读一次
              // quota_last_session（读完即删），离开前重写这个键即可带上 sessionId。
              // 原先这里回 /budget 编辑器；该编辑器已废弃（入口改指本预览页），暂保留页面不删。
              localStorage.setItem('quota_last_session', String(sessionId));
              navigate('/agent');
            }}
          >
            返回预算助手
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
