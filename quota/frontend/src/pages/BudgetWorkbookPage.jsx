import { useCallback, useRef, useState } from 'react';
import { Button, Space, Tag, Typography } from 'antd';
import { ArrowLeftOutlined, ReloadOutlined, MessageOutlined } from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import BudgetWorkbook from '../components/BudgetWorkbook';
import AgentChatDock from '../components/AgentChatDock';

const { Text } = Typography;
const DOCK_KEY = 'quota_dock_open';

const BudgetWorkbookPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  // 右侧对话窗：默认展开，折叠状态记到 localStorage
  const [dockOpen, setDockOpen] = useState(() => localStorage.getItem(DOCK_KEY) !== '0');
  /**
   * 对话改了预算后怎么刷新：
   *   · 用户没在编辑任何格子 → 自动重新拉快照（原先要手动点「刷新」）；
   *   · 有未保存的编辑 → 只亮「预算有更新」标签，避免把正在填的内容冲掉。
   */
  const [stale, setStale] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const editingRef = useRef(false);

  const handleDirtyChange = useCallback((isDirty) => {
    editingRef.current = isDirty;
    // 编辑态结束时不再有被冲掉的风险，顺手把残留的提示清掉
    if (!isDirty) setStale(false);
  }, []);

  const handleTurnDone = useCallback((info) => {
    if (!info || !info.budgetTouched) return;
    if (editingRef.current) {
      setStale(true);            // 正在编辑：留着提示，让用户决定
      return;
    }
    setStale(false);
    setReloadToken((n) => n + 1); // 自动刷新
  }, []);

  const toggleDock = () => {
    setDockOpen((v) => {
      localStorage.setItem(DOCK_KEY, v ? '0' : '1');
      return !v;
    });
  };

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
          {stale && (
            <Tag
              color="processing"
              style={{ cursor: 'pointer', marginLeft: 8 }}
              onClick={() => { setReloadToken((n) => n + 1); setStale(false); }}
            >
              <ReloadOutlined /> 预算有更新，点击刷新
            </Tag>
          )}
        </Space>
        {!dockOpen && (
          <Button
            icon={<MessageOutlined />}
            onClick={toggleDock}
            style={{ borderRadius: 8 }}
          >
            打开对话
          </Button>
        )}
      </div>
      <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
        <div style={{ flex: 1, minWidth: 0, padding: 16 }}>
          <BudgetWorkbook
            sessionId={Number(sessionId)}
            reloadToken={reloadToken}
            onDirtyChange={handleDirtyChange}
          />
        </div>
        <AgentChatDock
          sessionId={Number(sessionId)}
          open={dockOpen}
          onToggle={toggleDock}
          onTurnDone={handleTurnDone}
        />
      </div>
    </div>
  );
};

export default BudgetWorkbookPage;
