import React, { useState, useRef, useEffect, useCallback, Suspense } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Card, Button, Input, InputNumber, Upload, message, Spin, Modal,
  Typography, Space, Alert, Tag, Table, Select, Collapse, Tooltip,
} from 'antd';
import {
  UploadOutlined, SendOutlined, RobotOutlined, UserOutlined,
  FileExcelOutlined, DownloadOutlined, PlusOutlined,
  CloseOutlined, CheckOutlined, EditOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined,
  ToolOutlined, CheckCircleOutlined, CloseCircleOutlined,
} from '@ant-design/icons';
import * as XLSX from 'xlsx';
import api, { streamChat } from '../api';
import { useSession } from '../context/SessionContext';
const BudgetSheet = React.lazy(() => import('../components/UniverBudgetSheet'));

const { Text, Title, Paragraph } = Typography;

const GRADE_OPTIONS = [
  { value: 'high', label: '高端' },
  { value: 'mid', label: '中端' },
  { value: 'low', label: '低端' },
];

const getGradeOptions = (equipmentType) => {
  const base = [...GRADE_OPTIONS];
  if (equipmentType === 'router') {
    base.push({ value: 'low_integrated', label: '低端（整机型）' });
  }
  return base;
};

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

/**
 * 流式消息 hook：把每次 token / 事件先写到 ref，rAF 节流后才 setMessages，
 * 避免每个 token 都触发整列表 re-render。
 *
 * buffer[id] = { content: string, events: [{type, ...}] }
 */
function useStreamingMessage(setMessages) {
  const bufferRef = useRef({});

  const init = (id) => {
    bufferRef.current[id] = { content: '', events: [] };
  };
  // 直接每次 setMessages（不再 rAF 节流，SSE 频率够低不会卡 UI）
  const write = (id) => {
    setMessages(prev => prev.map(m =>
      m.id === id && bufferRef.current[id]
        ? { ...m, ...bufferRef.current[id] }
        : m
    ));
  };
  const appendContent = (id, chunk) => {
    if (!bufferRef.current[id]) init(id);
    bufferRef.current[id].content += chunk;
    console.log('[stream.appendContent]', id, 'len=', bufferRef.current[id].content.length, 'buf exists?', !!bufferRef.current[id]);
    write(id);
  };
  const pushEvent = (id, ev) => {
    if (!bufferRef.current[id]) init(id);
    bufferRef.current[id].events = [...bufferRef.current[id].events, ev];
    write(id);
  };
  const flushNow = (id) => {
    if (bufferRef.current[id]) {
      setMessages(prev => prev.map(m =>
        m.id === id ? { ...m, ...bufferRef.current[id] } : m
      ));
    }
  };
  const cleanup = (id) => {
    delete bufferRef.current[id];
  };
  return { init, appendContent, pushEvent, flushNow, cleanup };
}

const AgentChatPage = () => {
  const navigate = useNavigate();
  const { sessions, activeSession, setActiveSession, loadSessions, setSessions } = useSession();
  const [messages, setMessages] = useState([]);
  const stream = useStreamingMessage(setMessages);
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
  const [rightWidth, setRightWidth] = useState(580);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [rightPanelMode, setRightPanelMode] = useState('tables'); // 'tables' | 'budget'
  // 右侧设备表/耗材表展开控制（分析完成后自动展开）
  const [equipOpen, setEquipOpen] = useState(false);
  const [materialsOpen, setMaterialsOpen] = useState(false);
  const [budgetData, setBudgetData] = useState(null); // parsed xlsx data
  const dragRef = useRef(null);
  // 拖拽调整宽度
  const handleMouseDown = (e) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = rightWidth;
    const onMove = (ev) => {
      const diff = startX - ev.clientX;
      const newW = Math.max(400, Math.min(1200, startW + diff));
      setRightWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  };
  const ANALYSIS_KEYWORDS = ['quota_parse_diagram', 'quota_infer_rooms', 'quota_count_boards'];
  const filterAnalysisMsg = (msg) =>
    !(msg.role === 'user' && ANALYSIS_KEYWORDS.some(kw => msg.content?.includes(kw))) &&
    msg.role !== 'tool';  // 隐藏 tool 角色消息（前后端调用细节已嵌在 assistant 消息的 events 里）
  const [pollingSessionId, setPollingSessionId] = useState(null);
  const pollRef = useRef(null);
  const lastMsgCount = useRef(0);
  const chatEndRef = useRef(null);

  // 轮询消息：后台分析时实时显示 agent 对话，逐条追加（不检测完成，由 POST /chat 返回触发）
  useEffect(() => {
    if (!pollingSessionId) return;
    const sid = pollingSessionId;
    pollRef.current = setInterval(async () => {
      try {
        const msgRes = await api.get(`/agent/sessions/${sid}/messages`);
        const allMsgs = (msgRes.data || []).filter(filterAnalysisMsg);
        console.log('[poll] msgs:', msgRes.data?.length, 'filtered:', allMsgs.length, 'lastCount:', lastMsgCount.current);
        if (allMsgs.length > lastMsgCount.current) {
          setMessages(prev => [...prev, ...allMsgs.slice(lastMsgCount.current)]);
          lastMsgCount.current = allMsgs.length;
          console.log('[poll] appended, now:', lastMsgCount.current);
        }
      } catch (_) {}
    }, 2000);
    return () => { if (pollRef.current) clearInterval(pollRef.current); };
  }, [pollingSessionId]);

  useEffect(() => {
    loadSessions();
    // 自动加载上次分析的会话
    const lastId = localStorage.getItem('quota_last_session');
    if (lastId) {
      localStorage.removeItem('quota_last_session');
      loadSession(Number(lastId));
    }
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // 侧边栏点击历史会话后，同步加载页面状态
  const loadedSessionRef = useRef(null);
  // SSE 流式期间为 true，禁止 useEffect 全量重拉 messages（避免把累积的流式内容擦掉）
  const streamingRef = useRef(false);
  useEffect(() => {
    if (!activeSession || activeSession.id === loadedSessionRef.current) return;
    loadedSessionRef.current = activeSession.id;
    console.log('[effect activeSession] activeSession.id=', activeSession.id, 'streamingRef=', streamingRef.current);
    if (streamingRef.current) return;            // ← SSE 流式期间不重拉
    setLoading(true);
    setBudgetReady(false);
    setSessionStatus(activeSession.status);
    setEquipment(activeSession.equipment_raw || []);
    (async () => {
      try {
        const [sessionRes, msgRes] = await Promise.all([
          api.get(`/agent/sessions/${activeSession.id}`),
          api.get(`/agent/sessions/${activeSession.id}/messages`),
        ]);
        setMessages(msgRes.data.filter(filterAnalysisMsg));
        if (sessionRes.data.status === 'done') {
          setBudgetReady(true);
          setBudgetUrl(`/api/agent/sessions/${activeSession.id}/download`);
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
        setEquipOpen((sessionRes.data.equipment_raw || []).length > 0);
        setMaterialsOpen((sessionRes.data.materials_raw || []).length > 0);
      } catch (e) {
        message.error('加载会话失败');
      } finally {
        setLoading(false);
      }
    })();
  }, [activeSession?.id]);

  // 加载 session 后，如果发现没有分析结果但 session 需要分析（有 raw 无 confirmed），自动轮询等待
  const checkRef = useRef(null);
  useEffect(() => {
    if (!activeSession || sending) return;
    if (streamingRef.current) return;            // ← SSE 流式期间不抢 messages
    const raw = activeSession.equipment_raw || [];
    const confirmed = activeSession.equipment_confirmed || [];
    if (raw.length === 0 || confirmed.length > 0) return;
    if (activeSession.status === 'done') return;

    // 锁住表格，显示正在分析
    setTableEditable(false);
    setAnalyzing(true);
    setMessages(prev => {
      if (prev.find(m => m.id === "loading-analyze")) return prev;
      return [...prev, { id: "loading-analyze", role: "assistant", content: "⏳ 正在分析设备采购状态..." }];
    });

    const sid = activeSession.id;
    checkRef.current = setInterval(async () => {
      try {
        const res = await api.get(`/agent/sessions/${sid}`);
        const c = res.data.equipment_confirmed || [];
        if (streamingRef.current) return;       // ← SSE 期间即使轮询到也跳过
        if (c.length > 0) {
          clearInterval(checkRef.current);
          checkRef.current = null;
          setActiveSession(res.data);
          setSessionStatus(res.data.status);
          setEquipment(res.data.equipment_raw || []);
          setTableEditable(false);
          setAnalyzing(false);
          setEquipOpen(true);
          setMaterialsOpen(true);
          // 去掉 loading 消息，加载真实消息
          const msgRes = await api.get(`/agent/sessions/${sid}/messages`);
          setMessages(msgRes.data.filter(filterAnalysisMsg));
          initEditableData(res.data.equipment_raw || [], c);
          initMaterialsData(res.data.materials_raw || [], res.data.materials_confirmed || {});
          initInstallMethodData(c);
        }
      } catch (_) {}
    }, 2000);
    return () => { if (checkRef.current) clearInterval(checkRef.current); };
  }, [activeSession?.id]);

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

  const loadSession = async (id) => {
    setLoading(true);
    setBudgetReady(false);
    try {
      const [sessionRes, msgRes] = await Promise.all([
        api.get(`/agent/sessions/${id}`),
        api.get(`/agent/sessions/${id}/messages`),
      ]);
      setActiveSession(sessionRes.data);
      setMessages(msgRes.data.filter(filterAnalysisMsg));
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
      setEquipOpen((sessionRes.data.equipment_raw || []).length > 0);
      setMaterialsOpen((sessionRes.data.materials_raw || []).length > 0);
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
      message.success('装架图上传成功！后台正在解析分析...');
      setActiveSession(res.data);
      setSessionStatus(res.data.status);
      // 上传新装架图：清掉旧会话的所有 state（避免与之前假流式残留混在一起）
      setEquipment([]);
      setMessages([]);                              // ← 清空旧消息列表
      lastMsgCount.current = 0;
      loadedSessionRef.current = null;              // ← 清掉 ref 守卫
      setBudgetReady(false);
      setBudgetUrl('');
      setBudgetData(null);
      setTableEditable(false);
      initEditableData([], []);
      initMaterialsData([], []);
      setInstallMethodData({});
      setInstallMethodsSubmitted(false);
      setEquipOpen(false);
      setMaterialsOpen(false);
      // ★ 关键：setActiveSession 之前先把守卫打开，
      // 这样 effect 跑的时候 streamingRef=true，会跳过 setMessages 全量替换
      streamingRef.current = true;
      setActiveSession(res.data);

      // 不在这里拉 /messages（会与 SSE 期间累积的临时气泡冲突）
      await loadSessions();

      // 注意：SSE 流式期间**不启**兑底轮询 — 后端每轮 commit 一次 assistant 整段，
      // 轮询会把 SSE 流式累积的同一条消息覆盖成 DB 里的整段版本，造成"假流式"。
      // SSE done 后再启兑底轮询（供后续对话兑底）。
      setAnalyzing(true);
      lastMsgCount.current = 0;

      // 启动分析并等待完成（走 SSE 流式）
      const analysisPrompt = "严格按照步骤执行：\n1. 调用 quota_parse_diagram 解析装架图\n2. 分析采购状态：查看设备 raw_spec 中的采购标识。**重要：如果 relocation_devices 中包含某设备名称（表示该设备是搬迁设备），则其 purchase_status 必须设为 relocation，不得设为 existing（利旧）。其他设备按 raw_spec 中的标识设为 new/existing。**\n3. 调用 quota_infer_rooms 推断机房\n4. 调用 quota_count_boards 统计接口板\n5. 调用 quota_check_odf 识别接 ODF 的光纤\n6. 调用 quota_get_session_state 确认\n不要问用户是否同意，直接执行。每一步用一句话说明进展。";

      // 真流式 assistant 气泡（streamingRef 已在 setActiveSession 前打开）
      const assistantId = 'a-auto-' + Date.now();
      stream.init(assistantId);
      setMessages(prev => [...prev, { id: assistantId, role: 'assistant', content: '', events: [] }]);
      console.log('[handleUpload] pushed assistant bubble', assistantId);

      let sseSuccess = false;
      try {
        console.log('[handleUpload] streamChat for', res.data.id);
        await streamChat(res.data.id, { message: analysisPrompt }, (event, data) => {
          if (event === 'assistant_delta' || event === 'tool_call') {
            console.log('[SSE]', event, data);
          }
          switch (event) {
            case 'assistant_delta':
              stream.appendContent(assistantId, data.content);
              break;
            case 'tool_call':
              stream.pushEvent(assistantId, { type: 'tool_call', ...data });
              break;
            case 'tool_result':
              stream.pushEvent(assistantId, { type: 'tool_result', ...data });
              break;
            case 'final':
              // 完整快照（与 assistant_delta 累计结果一致）
              break;
            case 'meta':
              if (Array.isArray(data.equipment_list) && data.equipment_list.length > 0) {
                setEquipment(data.equipment_list);
              }
              break;
            case 'error':
              message.error(data.message || '自动分析流式错误');
              stream.pushEvent(assistantId, { type: 'error', message: data.message });
              break;
            case 'done':
              stream.flushNow(assistantId);
              stream.cleanup(assistantId);
              sseSuccess = true;
              // SSE 结束：进入表格确认状态（不再 reload）
              setAnalyzing(false);
              setTableEditable(true);
              setEquipOpen(true);
              setMaterialsOpen(true);
              localStorage.setItem('quota_last_session', String(res.data.id));
              // 只把临时 assistantId 替换成 DB 数字 id（保留 content/events），
              // 不全量 setMessages，避免与 activeSession effect 竞争
              (async () => {
                try {
                  const finalRes = await api.get(`/agent/sessions/${res.data.id}/messages`);
                  const dbAssistant = (finalRes.data || []).find(m => m.role === 'assistant');
                  const dbMsgsCount = (finalRes.data || []).filter(filterAnalysisMsg).length;
                  if (dbAssistant) {
                    const dbId = dbAssistant.id;
                    setMessages(prev => prev.map(m =>
                      m.id === assistantId ? { ...m, id: dbId } : m
                    ));
                  }
                  lastMsgCount.current = dbMsgsCount;
                } catch (_) {}

                // SSE done 时主动拉一次 session 快照，把后端工具累计写入的
                // equipment_confirmed / materials_confirmed 回填到右侧栏表格
                // （meta.equipment_list 只够 setEquipment，不够 initEditableData/Materials/InstallMethod）
                try {
                  const sessionRes = await api.get(`/agent/sessions/${res.data.id}`);
                  setActiveSession(sessionRes.data);
                  const raw = sessionRes.data.equipment_raw || [];
                  const confirmed = sessionRes.data.equipment_confirmed || [];
                  setEquipment(raw);
                  initEditableData(raw, confirmed);
                  initMaterialsData(
                    sessionRes.data.materials_raw || [],
                    sessionRes.data.materials_confirmed || {},
                  );
                  initInstallMethodData(confirmed);
                  // 同步更新左侧栏会话列表的 total_items / status（避免重新进入才看到）
                  setSessions(prev => prev.map(s =>
                    s.id === sessionRes.data.id
                      ? { ...s, total_items: sessionRes.data.total_items, status: sessionRes.data.status }
                      : s
                  ));
                } catch (_) {}

                streamingRef.current = false;       // ← 守卫关闭，effect 可继续拉取后续状态
              })();
              break;
            default:
              break;
          }
        });
      } catch (e) {
        // SSE 异常（网络断开 / server 崩），兑底轮询兜底
        stream.pushEvent(assistantId, { type: 'error', message: e.message });
        stream.flushNow(assistantId);
        // 启动兑底轮询，继续从 DB 拉取后续 commit 的消息
        setPollingSessionId(res.data.id);
        setAnalyzing(false);
        streamingRef.current = false;         // ← SSE 异常也要释放守卫
      }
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

  const syncEditableToBackend = async () => {
    const items = Object.entries(editableData).map(([idx, d]) => ({ index: parseInt(idx), ...d }));
    if (items.length === 0) return;
    try { await api.post(`/agent/sessions/${activeSession.id}/sync-editable`, { items }); } catch (_) {}
  };

  const handleSend = async () => {
    if (!input.trim() || !activeSession || sending) return;

    const userMsg = { id: 'u-' + Date.now(), role: 'user', content: input };
    setMessages(prev => [...prev, userMsg]);
    setInput('');
    setSending(true);

    // 聊天前同步前端编辑和安装/调测方式到后端
    await syncEditableToBackend();
    await syncInstallMethodsToBackend();

    const assistantId = 'a-' + Date.now();
    stream.init(assistantId);
    setMessages(prev => [...prev, { id: assistantId, role: 'assistant', content: '', events: [] }]);

    let budgetFetched = false;
    try {
      await streamChat(activeSession.id, {
        message: userMsg.content,
        install_methods: Object.entries(installMethodData).map(([idx, d]) => ({
          index: parseInt(idx),
          install_method: d.install_method,
          commissioning_method: d.commissioning_method,
        })),
      }, (event, data) => {
        switch (event) {
          case 'assistant_delta':
            stream.appendContent(assistantId, data.content);
            break;
          case 'tool_call':
            stream.pushEvent(assistantId, { type: 'tool_call', ...data });
            break;
          case 'tool_result':
            stream.pushEvent(assistantId, { type: 'tool_result', ...data });
            break;
          case 'final':
            // 最终内容快照（与 assistant_delta 累计结果一致，无需额外处理）
            break;
          case 'meta': {
            if (data.budget_ready && !budgetFetched) {
              budgetFetched = true;
              setBudgetReady(true);
              setBudgetUrl(data.budget_url);
              setSessionStatus('done');
              fetchAndParseBudget(activeSession.id);
            }
            if (Array.isArray(data.equipment_list) && data.equipment_list.length > 0) {
              setEquipment(data.equipment_list);
            }
            break;
          }
          case 'error':
            message.error(data.message || '流式错误');
            stream.pushEvent(assistantId, { type: 'error', message: data.message });
            break;
          case 'done':
            stream.flushNow(assistantId);
            stream.cleanup(assistantId);
            // SSE done 后主动拉一次 session 快照，把后端工具累计写入的
            // equipment_confirmed / materials_confirmed / install_method 回填到右侧栏
            (async () => {
              try {
                const sessionRes = await api.get(`/agent/sessions/${activeSession.id}`);
                setActiveSession(sessionRes.data);
                const raw = sessionRes.data.equipment_raw || [];
                const confirmed = sessionRes.data.equipment_confirmed || [];
                setEquipment(raw);
                initEditableData(raw, confirmed);
                initMaterialsData(
                  sessionRes.data.materials_raw || [],
                  sessionRes.data.materials_confirmed || {},
                );
                initInstallMethodData(confirmed);
                setSessions(prev => prev.map(s =>
                  s.id === sessionRes.data.id
                    ? { ...s, total_items: sessionRes.data.total_items, status: sessionRes.data.status }
                    : s
                ));
              } catch (_) {}
            })();
            break;
          default:
            break;
        }
      });
    } catch (e) {
      message.error('发送失败：' + (e.message || ''));
      stream.pushEvent(assistantId, { type: 'error', message: e.message });
      stream.flushNow(assistantId);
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
      data[idx] = {
        install_method: item.install_method || '工程队安装',
        commissioning_method: item.commissioning_method || '工程队调测',
      };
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

  // 下载并解析预算表 xlsx → setBudgetData。供 handleGenerate / handleChat 共用。
  const fetchAndParseBudget = async (sessionId) => {
    try {
      const dl = await api.get(`/agent/sessions/${sessionId}/download`, { responseType: 'arraybuffer' });
      const wb = XLSX.read(new Uint8Array(dl.data), { type: 'array' });
      const sheets = {};
      wb.SheetNames.forEach(name => {
        sheets[name] = XLSX.utils.sheet_to_json(wb.Sheets[name], { header: 1, raw: false });
      });
      setBudgetData(sheets);
      return true;
    } catch (e) {
      console.warn('Budget preview parse failed:', e);
      return false;
    }
  };

  const handleGenerate = async () => {
    await syncInstallMethodsToBackend();
    setLoading(true);
    try {
      const res = await api.post(`/agent/sessions/${activeSession.id}/generate`, {
          install_methods: Object.entries(installMethodData).map(([idx, d]) => ({ index: parseInt(idx), install_method: d.install_method, commissioning_method: d.commissioning_method }))
        });
      setBudgetReady(true);
      setSessionStatus('done');
      setRightPanelMode('budget');
      setRightCollapsed(false);
      // 下载并解析预算表（共用 helper）
      await fetchAndParseBudget(activeSession.id);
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
    setEquipOpen(false);
    setMaterialsOpen(false);
    // 清掉 ref 守卫，否则下次再点同一个历史会话时，
    // 顶部 useEffect 会被 `id === loadedSessionRef.current` 拦截，不会重新拉数据
    loadedSessionRef.current = null;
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
    // 配对 tool_call ↔ tool_result（按 id / tool_call_id）
    const toolNodes = [];
    const pendingResults = {};   // tool_call_id -> tool_result
    if (Array.isArray(msg.events)) {
      for (const ev of msg.events) {
        if (ev.type === 'tool_result') pendingResults[ev.tool_call_id] = ev;
      }
      for (const ev of msg.events) {
        if (ev.type === 'tool_call') {
          const result = pendingResults[ev.id];
          toolNodes.push(
            <div key={ev.id} style={{
              marginTop: 8, marginBottom: 8,
              padding: '8px 12px', borderRadius: 8,
              background: '#fafafa', border: '1px solid #e8e8e8',
              fontSize: 12, color: '#333',
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                <ToolOutlined style={{ color: '#1677ff' }} />
                <Text strong style={{ fontSize: 12 }}>{ev.name}</Text>
                {!result && <Spin size="small" />}
                {result && result.ok && (
                  <Text type="success" style={{ fontSize: 12 }}>
                    <CheckCircleOutlined /> 完成
                  </Text>
                )}
                {result && !result.ok && (
                  <Text type="danger" style={{ fontSize: 12 }}>
                    <CloseCircleOutlined /> 失败
                  </Text>
                )}
              </div>
              <pre style={{
                margin: 0, padding: 6,
                background: '#f5f5f5', borderRadius: 4,
                fontSize: 11, maxHeight: 80, overflow: 'auto',
                whiteSpace: 'pre-wrap', wordBreak: 'break-all',
              }}>
                {(() => {
                  try { return JSON.stringify(JSON.parse(ev.arguments), null, 2); }
                  catch { return ev.arguments; }
                })()}
              </pre>
              {result && (
                <div style={{ marginTop: 6, fontSize: 11, color: '#666' }}>
                  <span style={{ color: '#999' }}>返回 ({result.length} chars)：</span>
                  <pre style={{
                    margin: '4px 0 0', padding: 6,
                    background: '#fff', border: '1px solid #eee', borderRadius: 4,
                    fontSize: 11, maxHeight: 100, overflow: 'auto',
                    whiteSpace: 'pre-wrap', wordBreak: 'break-all',
                  }}>{result.preview}</pre>
                </div>
              )}
            </div>
          );
        }
      }
    }
    // 流式错误事件
    const errorEvent = Array.isArray(msg.events) && msg.events.find(e => e.type === 'error');

    return (
      <div key={msg.id} style={{
        display: 'flex',
        justifyContent: isUser ? 'flex-end' : 'flex-start',
        marginBottom: 16,
      }}>
        <div style={{
          maxWidth: '85%',
          padding: '10px 14px',
          borderRadius: 12,
          background: isUser ? '#1677ff' : '#f0f0f0',
          color: isUser ? '#fff' : '#000',
        }}>
          <div style={{ marginBottom: 4, fontSize: 12, opacity: 0.7 }}>
            {isUser ? <UserOutlined /> : <RobotOutlined />}
            {' '}{isUser ? '你' : '预算助手'}
          </div>
          {toolNodes}
          {errorEvent && (
            <Alert
              type="error"
              showIcon
              message={errorEvent.message || '流式错误'}
              style={{ marginTop: 8 }}
            />
          )}
          <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.6 }}>
            {(msg.content || '').replace(/<think>[\s\S]*?<\/think>/g, '').trim()}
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
            { value: 'server_card', label: '服务器板卡' },
            { value: 'switch', label: '交换机' },
            { value: 'switch_card', label: '交换机板卡' },
            { value: 'optical_module', label: '光模块' },
            { value: 'router_card', label: '路由器板卡' },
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
          options={getGradeOptions(editableData[idx]?.equipment_type)}
          disabled={!tableEditable}
          style={{ width: 100 }}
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
          disabled={materialsConfirmed || analyzing}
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
          disabled={materialsConfirmed || analyzing}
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
          disabled={materialsConfirmed || analyzing}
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
          disabled={materialsConfirmed || analyzing}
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
          disabled={materialsConfirmed || analyzing}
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
      {/* Session list now in AppLayout sidebar */}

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
                  <Button
                    size="small"
                    icon={<PlusOutlined />}
                    style={{
                      background: 'linear-gradient(135deg, #8aa9d6 0%, #6cbac9 100%)',
                      border: 'none',
                      color: '#fff',
                      boxShadow: '0 2px 6px rgba(138,169,214,0.35)',
                    }}
                  >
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
              style={{
                height: 50,
                background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
                border: 'none',
                boxShadow: '0 4px 12px rgba(102,126,234,0.4)',
              }}
            >
              发送
            </Button>
          </div>
        )}

      </div>

      {/* 拖拽分隔条 */}
      {activeSession && (
        <div
          onMouseDown={handleMouseDown}
          style={{ width: 5, cursor: 'col-resize', background: 'transparent', flexShrink: 0 }}
        />
      )}

      {/* 折叠状态：只显示展开按钮 */}
      {activeSession && rightCollapsed && (
        <div
          onClick={() => setRightCollapsed(false)}
          style={{
            width: 28, cursor: 'pointer', background: '#f5f5f5',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            borderLeft: '1px solid #e8e8e8', color: '#999',
            userSelect: 'none', flexShrink: 0,
          }}
        >
          <Tooltip title="展开右侧面板"><MenuUnfoldOutlined style={{ fontSize: 14 }} /></Tooltip>
        </div>
      )}

      {/* Right sidebar: Tables / Budget Preview */}
      {activeSession && !rightCollapsed && (
        <Card
          title={
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
              <span>设备与耗材</span>
              <Space>
                {budgetReady && (
                  <Button size="small" type="primary"
                    onClick={() => navigate(`/agent/${activeSession?.id}/budget`)}
                  >
                    预览预算
                  </Button>
                )}
                <Tooltip title="折叠右侧面板">
                <Button size="small" type="text" icon={<MenuFoldOutlined />} onClick={() => setRightCollapsed(true)} style={{ color: '#999' }} />
              </Tooltip>
              </Space>
            </div>
          }
          style={{ width: rightWidth, display: 'flex', flexDirection: 'column', minHeight: 0, flexShrink: 0 }}
          styles={{ body: { flex: 1, overflow: 'auto', padding: 12 } }}
        >
            <>
              <Collapse
                activeKey={equipOpen ? ['equipment'] : []}
                onChange={(keys) => setEquipOpen(keys.includes('equipment'))}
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
              {materialsData.length > 0 && (
                <Collapse
                  style={{ marginTop: 8 }}
                  activeKey={materialsOpen ? ['materials'] : []}
                  onChange={(keys) => setMaterialsOpen(keys.includes('materials'))}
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
                          <div style={{ marginTop: 8, textAlign: 'right', flexShrink: 0 }}>
                            {materialsConfirmed ? (
                              <Button icon={<EditOutlined />} onClick={handleMaterialsReEdit}>重新编辑</Button>
                            ) : (
                              <Button type="primary" onClick={handleConfirmMaterials} loading={submitting}>
                                确认耗材信息
                              </Button>
                            )}
                          </div>
                        </div>
                      ),
                    },
                  ]}
                />
              )}
            </>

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
            width={780}
            destroyOnHidden
            getContainer={() => document.body}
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
                { title: '机房', key: 'room', width: 140, ellipsis: true, render: (_, record) => editableData[record.key]?.room || record.room || '—' },
                {
                  title: '安装方式', key: 'install', width: 110,
                  render: (_, record) => (
                    <Select
                      size="small"
                      value={installMethodData[record.key]?.install_method || '工程队安装'}
                      onChange={v => setInstallMethodData(prev => ({ ...prev, [record.key]: { ...prev[record.key], install_method: v } }))}
                      options={INSTALL_METHOD_OPTIONS}
                      style={{ width: 100 }}
                      getPopupContainer={() => document.body}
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
                        getPopupContainer={() => document.body}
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
