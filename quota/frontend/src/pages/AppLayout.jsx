import React from 'react';
import { Layout, Menu, Button, Dropdown, Tooltip } from 'antd';
import {
  LinkOutlined, UserOutlined, LogoutOutlined,
  RobotOutlined, DeleteOutlined, SettingOutlined,
} from '@ant-design/icons';
import { Outlet, useNavigate, useLocation } from 'react-router-dom';
import { SessionProvider, useSession } from '../context/SessionContext';

const { Header, Sider, Content } = Layout;

function SidebarContent() {
  const navigate = useNavigate();
  const location = useLocation();
  const { sessions, activeSession, loadSession, loadSessions, setActiveSession, handleDeleteSession } = useSession();

  const menuItems = [
    { key: '/agent', icon: <RobotOutlined />, label: 'Agent 预算助手' },
    { key: '/equipment-mappings', icon: <LinkOutlined />, label: '设备映射规则' },
    { key: '/material-mappings', icon: <LinkOutlined />, label: '耗材映射规则' },
  ];

  return (
    <>
      <div style={{
        height: 64, display: 'flex', alignItems: 'center',
        justifyContent: 'center', fontSize: 16, fontWeight: 'bold',
        borderBottom: '1px solid #e8e8e8',
      }}>
        概预算定额系统
      </div>
      <Menu
        mode="inline"
        selectedKeys={[location.pathname]}
        items={menuItems}
        onClick={({ key }) => {
          if (key === '/agent') {
            // 「Agent 预算助手」入口每次都落到「新建会话」空态：
            // 清掉内存里的 activeSession，不自动恢复上一个打开过的项目。
            // 历史会话仍在左侧列表里，点一下就能接着看/接着做。
            setActiveSession(null);
            loadSessions();
          }
          navigate(key);
        }}
        style={{ borderRight: 0 }}
      />
      {location.pathname === '/agent' && (
        <div style={{ borderTop: '1px solid #e8e8e8', padding: 8, overflow: 'auto', flex: 1 }}>
          <div style={{ fontSize: 12, color: '#999', padding: '4px 8px', fontWeight: 500 }}>
            历史会话
          </div>
          {sessions.length === 0 && (
            <div style={{ fontSize: 12, color: '#ccc', padding: '8px', textAlign: 'center' }}>
              暂无记录
            </div>
          )}
          {sessions.map(s => (
            <Dropdown
              key={s.id}
              trigger={['contextMenu']}
              menu={{
                items: [{
                  key: 'delete',
                  danger: true,
                  label: '删除会话',
                  onClick: () => handleDeleteSession(s.id),
                }],
              }}
            >
              <div
                onClick={() => loadSession(s.id)}
                style={{
                  padding: '6px 8px', borderRadius: 6, cursor: 'pointer', marginBottom: 2,
                  background: activeSession?.id === s.id ? '#e6f4ff' : 'transparent',
                  fontSize: 13, position: 'relative',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Tooltip title={s.project_name || '未命名项目'}>
                    <div style={{ fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                      {s.project_name || '未命名项目'}
                    </div>
                  </Tooltip>
                  <Button
                    type="text" size="small"
                    icon={<DeleteOutlined style={{ fontSize: 11 }} />}
                    onClick={(e) => { e.stopPropagation(); handleDeleteSession(s.id); }}
                    style={{ color: '#999', padding: 0, minWidth: 20, height: 20, opacity: 0.6 }}
                  />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4, marginTop: 2 }}>
                  <span style={{ fontSize: 11, color: '#999' }}>
                    {s.total_items || '?'}项
                  </span>
                  <span style={{ fontSize: 10, color: '#ccc', marginLeft: 'auto' }}>
                    {s.created_at ? new Date(s.created_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Shanghai' }) : ''}
                  </span>
                </div>
              </div>
            </Dropdown>
          ))}
        </div>
      )}
    </>
  );
}

function AppLayoutInner() {
  const navigate = useNavigate();
  const user = JSON.parse(localStorage.getItem('user') || '{}');

  const handleLogout = () => {
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    const isInIframe = window.self !== window.top;
    if (isInIframe) {
      window.parent.postMessage({ type: "QUOTA_LOGOUT" }, "*");
      return;
    }
    navigate('/login');
  };

  return (
    <Layout style={{ minHeight: '100vh', width: '100%' }}>
      <Sider width={220} theme="light" style={{ background: 'linear-gradient(180deg, rgba(230,244,255,0.6) 0%, rgba(255,255,255,0.95) 40%, rgba(255,255,255,0.98) 100%)', backdropFilter: 'blur(8px)', borderRight: '1px solid rgba(0,0,0,0.06)', display: 'flex', flexDirection: 'column' }}>
        <SidebarContent />
      </Sider>
      <Layout>
        <Header style={{
          background: '#fff', padding: '0 24px', display: 'flex',
          justifyContent: 'flex-end', alignItems: 'center',
          borderBottom: '1px solid #e8e8e8',
        }}>
          <Dropdown menu={{
            items: [
              { key: 'user', label: `${user.display_name || user.username}`, disabled: true },
              { type: 'divider' },
              { key: 'settings', icon: <SettingOutlined />, label: '设置', onClick: () => navigate('/settings') },
              { key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: handleLogout },
            ],
          }}>
            <Button type="text" icon={<UserOutlined />}>
              {user.display_name || user.username}
            </Button>
          </Dropdown>
        </Header>
        <Content style={{ margin: 24, padding: 0 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}

export default function AppLayout() {
  return (
    <SessionProvider>
      <AppLayoutInner />
    </SessionProvider>
  );
}
