import React, { useState, useRef, useEffect } from 'react';
import {
  Card, Button, Input, InputNumber, Upload, message, Spin, Modal,
  Typography, Space, Alert, Tag, Table, Select, Dropdown, Collapse,
} from 'antd';
import {
  UploadOutlined, SendOutlined, RobotOutlined, UserOutlined,
  FileExcelOutlined, DownloadOutlined, PlusOutlined, CloseOutlined,
  CheckOutlined, EditOutlined, HistoryOutlined,
} from '@ant-design/icons';
import api from '../api';

const { Text, Title, Paragraph } = Typography;

const GRADE_OPTIONS = [
  { value: 'high', label: '高端' },
  { value: 'mid', label: '中端' },
  { value: 'low', label: '低端' },
];

const PURCHASE_OPTIONS = [
  { value: 'new', label: '新购' },
  { value: 'existing', label: '利旧' },
  { value: 'relocation', label: '搬迁' },
];

const INSTALL_METHOD_OPTIONS = [
  { value: '工程队安装', label: '工程队安装' },
  { value: '厂家直装', label: '厂家直装' },
];

const COMMISSIONING_METHOD_OPTIONS = [
  { value: '工程队调测', label: '工程队调测' },
  { value: '厂家调测', label: '厂家调测' },
];

const AgentChatPage = () => {
  const [sessions, setSessions] = useState([]);
  const [activeSession, setActiveSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [equipment, setEquipment] = useState([]);
  const [sessionStatus, setSessionStatus] = useState('');
  const [budgetReady, setBudgetReady] = useState(false);
  const [editableData, setEditableData] = useState({});
  const [tableEditable, setTableEditable] = useState(true);
  const [materialsData, setMaterialsData] = useState([]);
  const [materialsOdf, setMaterialsOdf] = useState({});
  const [materialsConfirmed, setMaterialsConfirmed] = useState(false);
  const [budgetUrl, setBudgetUrl] = useState('');
  const [installMethodsVisible, setInstallMethodsVisible] = useState(false);
  const [installMethodData, setInstallMethodData] = useState({});
  const [installMethodsSubmitted, setInstallMethodsSubmitted] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const chatEndRef = useRef(null);

  useEffect(() => {
    loadSessions();
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const initEditableData = (raw, confirmed) => {
    const data = {};
    raw.forEach((item, idx) => {
      const c = (confirmed && confirmed[idx]) || {};
      data[idx] = {
        room: c.room || item.room || '',
        equipment_type: c.equipment_type || item.equipment_type || '',
        grade: c.grade || item.grade || 'mid',
        purchase_status: c.purchase_status || 'new',
        include_in_budget: c.include_in_budget !== undefined ? c.include_in_budget : true,
        board_total: c.board_total !== undefined ? c.board_total : undefined,
      };
    });
    setEditableData(data);
  };

  const initMaterialsData = (raw, confirmed) => {
    setMaterialsData(raw || []);
    const odf = {};
    (raw || []).forEach((item, idx) => {
      const c = (confirmed && confirmed[idx]) || {};
      odf[idx] = c.odf !== undefined ? c.odf : false;
    });
    setMaterialsOdf(odf);
    const hasConfirmed = confirmed && typeof confirmed === 'object' && Object.keys(confirmed).length > 0;
    setMaterialsConfirmed(hasConfirmed);
  };

  const loadSessions = async () => {
    try {
      const res = await api.get('/agent/sessions');
      setSessions(res.data);
    } catch (e) {
      // not logged in or no sessions
    }
  };

  const loadSession = async (id) => {
    setLoading(true);
    setBudgetReady(false);
    try {
      const [sessionRes, msgRes] = await Promise.all([
        api.get(`/agent/sessions/${id}`),
        api.get(`/agent/sessions/${id}/messages`),
      ]);
      setActiveSession(sessionRes.data);
      setMessages(msgRes.data);
      setEquipment(sessionRes.data.equipment_raw || []);
      setSessionStatus(sessionRes.data.status);
      if (sessionRes.data.status === 'done') {
        setBudgetReady(true);
        setBudgetUrl(`/api/agent/sessions/${id}/download`);
      }
      const alreadyConfirmed = sessionRes.data.equipment_confirmed?.length > 0;
      setTableEditable(!alreadyConfirmed);
      initEditableData(
        sessionRes.data.equipment_raw || [],
        sessionRes.data.equipment_confirmed || [],
      );
      initMaterialsData(
        sessionRes.data.materials_raw || [],
        sessionRes.data.materials_confirmed || {},
      );
      initInstallMethodData(sessionRes.data.equipment_confirmed || []);
    } catch (e) {
      message.error('加载会话失败');
    } finally {
      setLoading(false);
    }
  };

  const handleUpload = async (file) => {
    const formData = new FormData();
    formData.append('file', file);

    setLoading(true);
    try {
      const res = await api.post('/agent/sessions', formData);
      message.success('装架图解析完成！');
      setActiveSession(res.data);
      setSessionStatus(res.data.status);
      setEquipment(res.data.equipment_raw || []);
      setTableEditable(true);
      initEditableData(res.data.equipment_raw || [], []);
      initMaterialsData(res.data.materials_raw || [], []);

      const msgRes = await api.get(`/agent/sessions/${res.data.id}/messages`);
      setMessages(msgRes.data);
      await loadSessions();

      setAnalyzing(true);
      setTableEditable(false);
      setMessages(function(prev){return prev.concat([{ id: "loading-analyze", role: "assistant", content: "⏳ 正在分析设备采购状态..." }])});
      try {
        const analysisRes = await api.post(`/agent/sessions/${res.data.id}/chat`, { message: "请分析设备采购状态，并在回复中说清楚解析出的设备数量和耗材数量" });
        if (analysisRes.data) {
          const sessionRes = await api.get(`/agent/sessions/${res.data.id}`);
          setActiveSession(sessionRes.data);
          setEquipment(sessionRes.data.equipment_raw || []);
          const confirmed = sessionRes.data.equipment_confirmed || [];
          if (confirmed.length > 0) {
            const newData = {};
            confirmed.forEach((item, idx) => {
              if (item._confirmed) {
                newData[idx] = { room: item.room || "", equipment_type: item.equipment_type || "", grade: item.grade || "mid", purchase_status: item.purchase_status || "new", include_in_budget: item.include_in_budget !== undefined ? item.include_in_budget : true, board_total: item.board_total !== undefined ? item.board_total : undefined };
              }
            });
            setEditableData(function(p){return Object.assign({}, p, newData)});
          }
          setMessages(function(prev){return prev.filter(function(m){return m.id !== "loading-analyze"}).concat([{ id: Date.now(), role: "assistant", content: analysisRes.data.content || "采购状态分析完成！" }])});
        }
      } catch (_) { setTableEditable(true); setMessages(function(prev){return prev.filter(function(m){return m.id !== "loading-analyze"}).concat([{ id: Date.now(), role: "assistant", content: "装架图解析完成，请查看右侧表格并确认设备信息。" }])}); }
      finally { setTableEditable(true); setAnalyzing(false); }
    } catch (e) {
      message.error(e.response?.data?.detail || '上传失败');
    } finally {
      setLoading(false);
    }
    return false;
  };

  const syncInstallMethodsToBackend = async () => {
    const items = Object.entries(installMethodData)
      .filter(([_, d]) => d.install_method)
      .map(([idx, d]) => ({ index: parseInt(idx), install_method: d.install_method, commissioning_method: d.commissioning_method }));
    if (items.length === 0) return;
    try { await api.post(`/agent/sessions/${activeSession.id}/install-methods`, { items }); } catch (_) {}
  };

  const handleSend = async () => {
    if (!input.trim() || !activeSession || sending) return;

    const userMsg = { id: Date.now(), role: 'user', content: input };
    setMessages(prev => [...prev, userMsg]);
    setInput('');
    setSending(true);

    // 聊天前同步当前安装/调测方式到后端，确保 LLM 读到最新数据
    await syncInstallMethodsToBackend();

    try {
      const res = await api.post(`/agent/sessions/${activeSession.id}/chat`, {
        message: userMsg.content,
        install_methods: Object.entries(installMethodData).map(([idx, d]) => ({ index: parseInt(idx), install_method: d.install_method, commissioning_method: d.commissioning_method })),
      });
      setMessages(prev => [...prev, {
        id: Date.now() + 1,
        role: 'assistant',
        content: res.data.content,
        budget_url: res.data.budget_ready ? res.data.budget_url : null,
      }]);
      if (res.data.budget_ready) {
        setBudgetReady(true);
        setBudgetUrl(res.data.budget_url);
        setSessionStatus('done');
      }
      // Refresh equipment + materials data (LLM might have modified via tool calls)
      const sessionRes = await api.get(`/agent/sessions/${activeSession.id}`);
      setActiveSession(sessionRes.data);
      setEquipment(sessionRes.data.equipment_raw || []);
      const confirmed = sessionRes.data.equipment_confirmed || [];
      if (confirmed.length > 0) {
        const newData = {};
        confirmed.forEach((item, idx) => {
          if (item._confirmed) {
            newData[idx] = {
              room: item.room || '',
              equipment_type: item.equipment_type || '',
              grade: item.grade || 'mid',
              purchase_status: item.purchase_status || 'new',
              include_in_budget: item.include_in_budget !== undefined ? item.include_in_budget : true,
              board_total: item.board_total !== undefined ? item.board_total : undefined,
            };
          }
        });
        setEditableData(prev => ({ ...prev, ...newData }));
        initInstallMethodData(confirmed);
      }
      // Refresh materials (agent might have modified via update_material_info)
      initMaterialsData(
        sessionRes.data.materials_raw || [],
        sessionRes.data.materials_confirmed || {},
      );
    } catch (e) {
      message.error('发送失败');
    } finally {
      setSending(false);
    }
  };

  const handleFieldChange = (idx, field, value) => {
    setEditableData(prev => ({
      ...prev,
      [idx]: { ...(prev[idx] || {}), [field]: value },
    }));
  };

  const handleMaterialsOdfChange = (idx, value) => {
    setMaterialsOdf(prev => ({ ...prev, [idx]: value }));
  };

  const handleMaterialsFieldChange = (idx, field, value) => {
    setMaterialsData(prev => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: value };
      return next;
    });
  };

  const handleConfirmMaterials = async () => {
    setSubmitting(true);
    try {
      const payload = {
        materials: materialsData.map((item, idx) => ({
          index: idx,
          type: item.type || '',
          spec: item.spec || '',
          quantity: item.quantity || 1,
          unit: item.unit || '',
          odf: materialsOdf[idx] !== undefined ? materialsOdf[idx] : false,
        })),
      };
      await api.post(`/agent/sessions/${activeSession.id}/confirm-materials`, payload);
      message.success('耗材信息已确认！');
      setMaterialsConfirmed(true);
      setMessages(prev => [...prev, {
        id: Date.now(),
        role: 'assistant',
        content: `✅ 已收到你通过表格提交的全部 **${materialsData.length} 项耗材** 信息确认。\n\n如果设备信息也已确认且安装/调测方式已设置，告诉我「生成预算表」即可。`,
      }]);
    } catch (e) {
      message.error(e.response?.data?.detail || '确认失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmEquipment = async () => {
    const missing = equipment.some((_, idx) => !editableData[idx]?.room?.trim());
    if (missing) {
      message.warning('请填写所有设备的安装机房');
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        equipment: equipment.map((item, idx) => ({
          name: item.name,
          equipment_type: editableData[idx]?.equipment_type || '',
          room: (editableData[idx]?.room || '').trim(),
          grade: editableData[idx]?.grade || 'mid',
          purchase_status: editableData[idx]?.purchase_status || 'new',
          include_in_budget: editableData[idx]?.include_in_budget !== undefined ? editableData[idx].include_in_budget : true,
          board_total: editableData[idx]?.board_total || undefined,
        })),
      };
      await api.post(`/agent/sessions/${activeSession.id}/confirm-equipment`, payload);
      message.success('所有设备信息已确认！');

      setMessages(prev => [...prev, {
        id: Date.now(),
        role: 'assistant',
        content: `✅ 已收到你通过表格提交的全部 **${equipment.length} 项设备** 信息确认。\n\n请继续确认其他表格信息（如耗材表），另外还需在弹窗中设置每台设备的安装方式和调测方式。所有信息确认无误后，告诉我「生成预算表」即可。`,
      }]);
      setTableEditable(false);
      setSessionStatus('generating');

      const sessionRes = await api.get(`/agent/sessions/${activeSession.id}`);
      setActiveSession(sessionRes.data);
      if (!installMethodsSubmitted) {
        initInstallMethodData(sessionRes.data.equipment_confirmed);
      }
      setInstallMethodsVisible(true);
    } catch (e) {
      message.error(e.response?.data?.detail || '确认失败');
    } finally {
      setSubmitting(false);
    }
  };

  const initInstallMethodData = (confirmed) => {
    const data = {};
    (confirmed || []).forEach((item, idx) => {
      if (item._confirmed) {
        data[idx] = {
          install_method: item.install_method || '工程队安装',
          commissioning_method: item.commissioning_method || '工程队调测',
        };
      }
    });
    setInstallMethodData(data);
    const hasAny = Object.values(data).some(v => v.install_method);
    setInstallMethodsSubmitted(hasAny);
  };

  const handleConfirmInstallMethods = async () => {
    const items = Object.entries(installMethodData).map(([idx, data]) => ({
      index: parseInt(idx),
      install_method: data.install_method,
      commissioning_method: data.commissioning_method,
    }));
    if (items.length === 0) return;
    setSubmitting(true);
    try {
      await api.post(`/agent/sessions/${activeSession.id}/install-methods`, { items });
      message.success('安装方式和调测方式已确认！');
      setInstallMethodsSubmitted(true);
      setInstallMethodsVisible(false);
      // 通知 LLM 用户修改了安装/调测方式
      const changedItems = items.filter(it => it.install_method || it.commissioning_method);
      setMessages(prev => [...prev, {
        id: Date.now(),
        role: 'assistant',
        content: `✅ 已确认 **${changedItems.length} 项设备** 的安装方式和调测方式。你可以继续调整，所有信息确认无误后告诉我「生成预算表」。`,
      }]);
    } catch (e) {
      message.error(e.response?.data?.detail || '确认失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleReEdit = () => {
    setTableEditable(true);
    setSessionStatus('questioning');
    setBudgetReady(false);
    setBudgetUrl('');
  };

  const handleMaterialsReEdit = () => {
    setMaterialsConfirmed(false);
  };

  const handleGenerate = async () => {
    await syncInstallMethodsToBackend();
    setLoading(true);
    try {
      const res = await api.post(`/agent/sessions/${activeSession.id}/generate`, {
          install_methods: Object.entries(installMethodData).map(([idx, d]) => ({ index: parseInt(idx), install_method: d.install_method, commissioning_method: d.commissioning_method }))
        });
      message.success(res.data.message);
      setBudgetReady(true);
      setSessionStatus('done');
    } catch (e) {
      message.error(e.response?.data?.detail || '预算生成失败');
    } finally {
      setLoading(false);
    }
  };

  const handleDownload = async () => {
    try {
      const res = await api.get(`/agent/sessions/${activeSession.id}/download`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = '预算表.xlsx';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch (e) {
      message.error('下载失败');
    }
  };

  const handleNewSession = () => {
    setActiveSession(null);
    setMessages([]);
    setEquipment([]);
    setEditableData({});
    setSessionStatus('');
    setBudgetReady(false);
    setBudgetUrl('');
    setTableEditable(true);
    setInput('');
    setInstallMethodsVisible(false);
    setInstallMethodData({});
    setInstallMethodsSubmitted(false);
    loadSessions();
  };

  const handleDeleteSession = async (sid) => {
    try {
      await api.delete(`/agent/sessions/${sid}`);
      if (activeSession?.id === sid) handleNewSession();
      else loadSessions();
      message.success('会话已删除');
    } catch (e) {
      message.error('删除失败');
    }
  };

  const renderMessage = (msg) => {
    const isUser = msg.role === 'user';
    return (
      <div key={msg.id} style={{
        display: 'flex',
        justifyContent: isUser ? 'flex-end' : 'flex-start',
        marginBottom: 16,
      }}>
        <div style={{
          maxWidth: '75%',
          padding: '10px 14px',
          borderRadius: 12,
          background: isUser ? '#1677ff' : '#f0f0f0',
          color: isUser ? '#fff' : '#000',
        }}>
          <div style={{ marginBottom: 4, fontSize: 12, opacity: 0.7 }}>
            {isUser ? <UserOutlined /> : <RobotOutlined />}
            {' '}{isUser ? '你' : '预算助手'}
          </div>
          <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.6 }}>
            {msg.content}
          </div>
          {msg.budget_url && (
            <div style={{ marginTop: 10, textAlign: 'right' }}>
              <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownload} size="small">
                下载预算表
              </Button>
            </div>
          )}
        </div>
      </div>
    );
  };

  // 判断该行设备是否需要接口板/接口母板数（低端交换机无接口板）
  const _hasBoardNeed = (idx) => {
    const type = editableData[idx]?.equipment_type ?? equipment[idx]?.equipment_type;
    const grade = editableData[idx]?.grade ?? equipment[idx]?.grade;
    return (type === 'switch' && grade !== 'low') || type === 'router';
  };

  const equipmentColumns = [
    { title: '#', key: 'index', width: 40, render: (_, __, idx) => idx + 1 },
    { title: '设备名称', dataIndex: 'name', width: 150, ellipsis: true },
    {
      title: '设备类型', key: 'equipment_type', width: 100,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={editableData[idx]?.equipment_type ?? ''}
          onChange={v => handleFieldChange(idx, 'equipment_type', v)}
          options={[
            { value: 'server', label: '服务器' },
            { value: 'switch', label: '交换机' },
            { value: 'switch_card', label: '交换机板卡' },
            { value: 'optical_module', label: '光模块' },
            { value: 'router', label: '路由器' },
            { value: 'security', label: '安全设备' },
            { value: 'optical_protector', label: '光保护器' },
            { value: 'storage', label: '存储' },
            { value: 'cabinet', label: '机柜' },
            { value: 'pdu', label: '电源分配' },
            { value: 'cable_mgmt', label: '理线器/集线器' },
          ]}
          disabled={!tableEditable}
          style={{ width: 95 }}
        />
      ),
    },
    {
      title: '规格', dataIndex: 'spec', width: 150, ellipsis: true,
      render: (v) => v?.length > 30 ? v.slice(0, 30) + '...' : v || '—',
    },
    { title: '数量', dataIndex: 'quantity', width: 55 },
    { title: '单位', dataIndex: 'unit', width: 50 },
    // 接口板/接口母板数列 — 仅当有需要这类计算的设备时显示
    ...(equipment.some((_, idx) => _hasBoardNeed(idx)) ? [{
      title: '接口板/接口母板数', key: 'board_total', width: 120,
      render: (_, record, idx) => {
        if (!_hasBoardNeed(idx)) return <Text type="secondary">—</Text>;
        return (
          <InputNumber size="small" min={0} style={{ width: 80 }}
            value={editableData[idx]?.board_total}
            onChange={v => handleFieldChange(idx, 'board_total', v)}
            disabled={!tableEditable}
          />
        );
      },
    }] : []),
    {
      title: '安装机房', key: 'room', width: 180,
      render: (_, record, idx) => (
        <Input
          size="small"
          value={editableData[idx]?.room ?? ''}
          onChange={e => handleFieldChange(idx, 'room', e.target.value)}
          placeholder="请输入机房"
          disabled={!tableEditable}
          status={tableEditable && !editableData[idx]?.room?.trim() ? 'error' : undefined}
        />
      ),
    },
    {
      title: '设备等级', key: 'grade', width: 90,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={editableData[idx]?.grade ?? 'mid'}
          onChange={v => handleFieldChange(idx, 'grade', v)}
          options={GRADE_OPTIONS}
          disabled={!tableEditable}
          style={{ width: 80 }}
        />
      ),
    },
    {
      title: '采购状态', key: 'purchase_status', width: 90,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={editableData[idx]?.purchase_status ?? 'new'}
          onChange={v => handleFieldChange(idx, 'purchase_status', v)}
          options={PURCHASE_OPTIONS}
          disabled={!tableEditable}
          style={{ width: 80 }}
        />
      ),
    },
    {
      title: '算工程量', key: 'include_in_budget', width: 80,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={editableData[idx]?.include_in_budget ?? true}
          onChange={v => handleFieldChange(idx, 'include_in_budget', v)}
          options={[{ value: true, label: '是' }, { value: false, label: '否' }]}
          disabled={!tableEditable}
          style={{ width: 65 }}
        />
      ),
    },
  ];

  const materialsColumns = [
    { title: '#', key: 'index', width: 40, render: (_, __, idx) => idx + 1 },
    {
      title: '耗材类型', key: 'type', width: 140,
      render: (_, record, idx) => (
        <Input
          size="small"
          value={materialsData[idx]?.type || ''}
          onChange={e => handleMaterialsFieldChange(idx, 'type', e.target.value)}
          disabled={materialsConfirmed}
        />
      ),
    },
    {
      title: '规格', key: 'spec', width: 220,
      render: (_, record, idx) => (
        <Input
          size="small"
          value={materialsData[idx]?.spec || ''}
          onChange={e => handleMaterialsFieldChange(idx, 'spec', e.target.value)}
          disabled={materialsConfirmed}
        />
      ),
    },
    {
      title: '数量', key: 'quantity', width: 65,
      render: (_, record, idx) => (
        <Input
          size="small"
          type="number"
          value={materialsData[idx]?.quantity ?? 1}
          onChange={e => handleMaterialsFieldChange(idx, 'quantity', parseFloat(e.target.value) || 0)}
          disabled={materialsConfirmed}
          style={{ width: 60 }}
        />
      ),
    },
    {
      title: '单位', key: 'unit', width: 70,
      render: (_, record, idx) => (
        <Input
          size="small"
          value={materialsData[idx]?.unit || ''}
          onChange={e => handleMaterialsFieldChange(idx, 'unit', e.target.value)}
          disabled={materialsConfirmed}
          style={{ width: 60 }}
        />
      ),
    },
    {
      title: '接ODF', key: 'odf', width: 80,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={materialsOdf[idx] !== undefined ? materialsOdf[idx] : false}
          onChange={v => handleMaterialsOdfChange(idx, v)}
          options={[
            { value: true, label: '是' },
            { value: false, label: '否' },
          ]}
          disabled={materialsConfirmed}
          style={{ width: 65 }}
        />
      ),
    },
  ];

  if (loading && !activeSession) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', padding: 100 }}>
        <Spin size="large" tip="加载中..." />
      </div>
    );
  }

  const statusLabel = {
    done: <Tag color="green" style={{ margin: 0 }}>完成</Tag>,
    generating: <Tag color="processing" style={{ margin: 0 }}>待生成</Tag>,
    questioning: <Tag color="orange" style={{ margin: 0 }}>编辑中</Tag>,
    parsing: <Tag color="default" style={{ margin: 0 }}>解析中</Tag>,
  };

  return (
    <div style={{ display: 'flex', height: 'calc(100vh - 120px)', gap: 16 }}>
      {/* Session history sidebar */}
      <Card
        title={<><HistoryOutlined /> 历史会话</>}
        style={{ width: 220, display: 'flex', flexDirection: 'column', minHeight: 0 }}
        styles={{ body: { flex: 1, overflow: 'auto', padding: 8 } }}
      >
        {sessions.length === 0 && (
          <Text type="secondary" style={{ display: 'block', textAlign: 'center', padding: 20 }}>
            暂无记录
          </Text>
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
                padding: '8px 10px',
                borderRadius: 6,
                cursor: 'pointer',
                marginBottom: 4,
                background: activeSession?.id === s.id ? '#e6f4ff' : 'transparent',
                border: activeSession?.id === s.id ? '1px solid #91caff' : '1px solid transparent',
              }}
            >
            <div title={s.project_name || '未命名项目'} style={{ fontSize: 13, fontWeight: 500, marginBottom: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {s.project_name || '未命名项目'}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              {statusLabel[s.status] || <Tag style={{ margin: 0 }}>—</Tag>}
              <Text type="secondary" style={{ fontSize: 11 }}>{s.total_items || '?'}项</Text>
              <Text type="secondary" style={{ fontSize: 10, marginLeft: 'auto' }}>
                {s.created_at ? new Date(s.created_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : ''}
              </Text>
            </div>
          </div>
          </Dropdown>
        ))}
      </Card>

      {/* Chat area */}
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
        {!activeSession && (
          <Card style={{ marginBottom: 16, textAlign: 'center' }}>
            <Title level={4}>预算生成助手</Title>
            <Paragraph type="secondary">
              上传装架图 Excel 文件，在聊天中填写设备信息，自动生成预算表。
            </Paragraph>
            <Upload
              accept=".xlsx,.xls"
              showUploadList={false}
              beforeUpload={handleUpload}
            >
              <Button type="primary" icon={<UploadOutlined />} size="large">
                上传装架图
              </Button>
            </Upload>
          </Card>
        )}

        {activeSession && (
          <Card
            title={
              <Space>
                <RobotOutlined />
                <span>预算助手</span>
                {sessionStatus === 'done' && <Tag color="green">已完成</Tag>}
                {sessionStatus === 'generating' && !tableEditable && <Tag color="processing">待生成</Tag>}
                {tableEditable && <Tag color="orange">编辑中</Tag>}
              </Space>
            }
            extra={
              <Space>
                <Upload
                  accept=".xlsx,.xls"
                  showUploadList={false}
                  beforeUpload={handleUpload}
                >
                  <Button type="primary" size="small" icon={<PlusOutlined />}>
                    新建会话
                  </Button>
                </Upload>
                <Button size="small" icon={<CloseOutlined />} onClick={handleNewSession}>
                  退出
                </Button>
              </Space>
            }
            style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}
            styles={{ body: { flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', padding: 16 } }}
          >
            {/* Messages */}
            <div style={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
              {messages.map(renderMessage)}
              <div ref={chatEndRef} />
            </div>

          </Card>
        )}

        {/* Chat input — always available */}
        {activeSession && (
          <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
            <Input.TextArea
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder={
                tableEditable
                  ? '对设备有疑问可以在这里问...'
                  : '可以继续对话或输入「生成预算表」...'
              }
              rows={2}
              onPressEnter={(e) => {
                if (!e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              disabled={sending || analyzing}
            />
            <Button
              type="primary"
              icon={<SendOutlined />}
              onClick={handleSend}
              loading={sending}
              style={{ height: 50 }}
            >
              发送
            </Button>
          </div>
        )}

      </div>

      {/* Right sidebar: Tables */}
      {activeSession && (
        <Card
          title="设备与耗材"
          style={{ width: 840, display: 'flex', flexDirection: 'column', minHeight: 0 }}
          styles={{ body: { flex: 1, overflow: 'auto', padding: 12 } }}
        >
          {/* Equipment table — collapsible */}
          <Collapse
            defaultActiveKey={tableEditable ? ['equipment'] : []}
            items={[
              {
                key: 'equipment',
                label: (
                  <Text strong>
                    设备信息表
                    {!tableEditable && <Text type="secondary" style={{ fontWeight: 'normal', marginLeft: 8 }}>（只读）</Text>}
                  </Text>
                ),
                children: (
                  <div style={{ display: 'flex', flexDirection: 'column' }}>
                    <div style={{ overflow: 'auto', minHeight: 0, maxHeight: 300 }}>
                      <Table
                        dataSource={equipment.map((item, idx) => ({ ...item, key: idx }))}
                        columns={equipmentColumns}
                        pagination={false}
                        size="small"
                        bordered
                      />
                    </div>
                    <div style={{ marginTop: 12, textAlign: 'right', flexShrink: 0 }}>
                      {tableEditable ? (
                        <>
                          <Button
                            type="primary"
                            icon={<CheckOutlined />}
                            onClick={handleConfirmEquipment}
                            loading={submitting}
                          >
                            确认全部设备信息
                          </Button>
                        </>
                      ) : !analyzing ? (
                        <Space>
                          <Button icon={<EditOutlined />} onClick={handleReEdit}>
                            重新编辑
                          </Button>
                          <Button onClick={() => setInstallMethodsVisible(true)}>
                            设置安装/调测方式
                          </Button>
                        </Space>
                      ) : null}
                    </div>
                  </div>
                ),
              },
            ]}
          />
          {/* Materials table — collapsible */}
          {materialsData.length > 0 && (
            <Collapse
              style={{ marginTop: 8 }}
              defaultActiveKey={!materialsConfirmed ? ['materials'] : []}
              items={[
                {
                  key: 'materials',
                  label: (
                    <Text strong>
                      耗材信息表
                      {materialsConfirmed && <Text type="secondary" style={{ fontWeight: 'normal', marginLeft: 8 }}>（已确认）</Text>}
                    </Text>
                  ),
                  children: (
                    <div style={{ display: 'flex', flexDirection: 'column' }}>
                      <div style={{ overflow: 'auto', minHeight: 0, maxHeight: 200 }}>
                        <Table
                          dataSource={materialsData.map((item, idx) => ({ ...item, key: idx }))}
                          columns={materialsColumns}
                          pagination={false}
                          size="small"
                          bordered
                        />
                      </div>
                      {!materialsConfirmed && (
                        <div style={{ marginTop: 12, textAlign: 'right', flexShrink: 0 }}>
                          <Button
                            type="primary"
                            icon={<CheckOutlined />}
                            onClick={handleConfirmMaterials}
                            loading={submitting}
                          >
                            确认耗材信息
                          </Button>
                        </div>
                      )}
                      {materialsConfirmed && (
                        <div style={{ marginTop: 12, textAlign: 'right', flexShrink: 0 }}>
                          <Button icon={<EditOutlined />} onClick={handleMaterialsReEdit}>
                            重新编辑
                          </Button>
                        </div>
                      )}
                    </div>
                  ),
                },
              ]}
            />
          )}

          {/* 安装/调测方式确认弹窗 */}
          <Modal
            title="设置安装方式与调测方式"
            open={installMethodsVisible}
            onCancel={() => setInstallMethodsVisible(false)}
            footer={[
              <Button key="cancel" onClick={() => setInstallMethodsVisible(false)}>取消</Button>,
              <Button key="submit" type="primary" loading={submitting} onClick={handleConfirmInstallMethods}>
                确认安装/调测方式
              </Button>,
            ]}
            width={700}
            destroyOnClose
          >
            <Table
              dataSource={Object.keys(installMethodData).map(idx => {
                const item = equipment[parseInt(idx)] || {};
                return { ...item, _origIdx: parseInt(idx), key: parseInt(idx) };
              })}
              columns={[
                { title: '#', key: 'idx', width: 40, render: (_, __, idx) => idx + 1 },
                { title: '设备名称', dataIndex: 'name', width: 160, ellipsis: true },
                { title: '规格', dataIndex: 'spec', width: 120, ellipsis: true, render: v => v?.length > 25 ? v.slice(0, 25) + '...' : v || '—' },
                { title: '机房', dataIndex: 'room', width: 140, ellipsis: true },
                {
                  title: '安装方式', key: 'install', width: 110,
                  render: (_, record) => (
                    <Select
                      size="small"
                      value={installMethodData[record.key]?.install_method || '工程队安装'}
                      onChange={v => setInstallMethodData(prev => ({ ...prev, [record.key]: { ...prev[record.key], install_method: v } }))}
                      options={INSTALL_METHOD_OPTIONS}
                      style={{ width: 100 }}
                    />
                  ),
                },
                {
                  title: '调测方式', key: 'commission', width: 130,
                  render: (_, record) => {
                    const isServer = record.equipment_type === 'server';
                    return (
                      <Select
                        size="small"
                        value={isServer ? '厂家调测' : (installMethodData[record.key]?.commissioning_method || '工程队调测')}
                        onChange={v => setInstallMethodData(prev => ({ ...prev, [record.key]: { ...prev[record.key], commissioning_method: v } }))}
                        options={COMMISSIONING_METHOD_OPTIONS}
                        disabled={isServer}
                        style={{ width: 115 }}
                      />
                    );
                  },
                },
              ]}
              pagination={false}
              size="small"
              bordered
            />
          </Modal>
        </Card>
      )}
    </div>
  );
};

export default AgentChatPage;
