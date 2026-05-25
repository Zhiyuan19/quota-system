import React from 'react';
import { Layout, Menu, Button, Dropdown } from 'antd';
import {
  LinkOutlined, UserOutlined, LogoutOutlined,
  RobotOutlined,
} from '@ant-design/icons';
import { Outlet, useNavigate, useLocation } from 'react-router-dom';

const { Header, Sider, Content } = Layout;

const AppLayout = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const user = JSON.parse(localStorage.getItem('user') || '{}');

  const menuItems = [
    { key: '/agent', icon: <RobotOutlined />, label: 'Agent 预算助手' },
    { key: '/equipment-mappings', icon: <LinkOutlined />, label: '设备映射规则' },
    { key: '/material-mappings', icon: <LinkOutlined />, label: '耗材映射规则' },
  ];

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
      <Sider>
        <div style={{
          height: 64, color: '#fff', display: 'flex', alignItems: 'center',
          justifyContent: 'center', fontSize: 16, fontWeight: 'bold',
          borderBottom: '1px solid #333',
        }}>
          概预算定额系统
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[location.pathname]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
        />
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
};

export default AppLayout;
