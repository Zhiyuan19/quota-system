import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import LoginPage from './pages/LoginPage';
import AppLayout from './pages/AppLayout';
import EquipmentMappingsPage from './pages/EquipmentMappingsPage';
import AgentChatPage from './pages/AgentChatPage';
import MaterialMappingsPage from './pages/MaterialMappingsPage';
import SettingsPage from './pages/SettingsPage';
import BudgetEditorPage from './pages/BudgetEditorPage';
import { Spin } from 'antd';

// Univer 体积较大且只在预览页使用 → 动态导入，隔离成独立 chunk，不进首屏
const BudgetWorkbookPage = lazy(() => import('./pages/BudgetWorkbookPage'));

const PrivateRoute = ({ children }) => {
  const token = localStorage.getItem('token');
  const isInIframe = window.self !== window.top;
  if (!token) {
    if (isInIframe) {
      return <div style={{ padding: 40, textAlign: 'center', color: '#999' }}>登录已过期，请刷新页面</div>;
    }
    return <Navigate to="/login" replace />;
  }
  return children;
};

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={
          <PrivateRoute><AppLayout /></PrivateRoute>
        }>
          <Route index element={<Navigate to="/agent" replace />} />
          <Route path="agent" element={<AgentChatPage />} />
          <Route path="equipment-mappings" element={<EquipmentMappingsPage />} />
          <Route path="material-mappings" element={<MaterialMappingsPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route path="/agent/:sessionId/budget" element={
          <PrivateRoute><BudgetEditorPage /></PrivateRoute>
        } />
        <Route path="/agent/:sessionId/workbook" element={
          <PrivateRoute>
            <Suspense fallback={
              <div style={{ padding: 60, textAlign: 'center' }}>
                <Spin size="large" tip="加载在线预览..." />
              </div>
            }>
              <BudgetWorkbookPage />
            </Suspense>
          </PrivateRoute>
        } />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
