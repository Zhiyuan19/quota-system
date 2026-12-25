import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Input, Spin, Tooltip, message } from 'antd';
import {
  SendOutlined, RobotOutlined, UserOutlined, ToolOutlined,
  CheckCircleOutlined, CloseCircleOutlined, MenuFoldOutlined, MenuUnfoldOutlined,
} from '@ant-design/icons';
import api, { streamChat } from '../api';
import { loadSessionMessages } from '../utils/toolEvents';

const PANEL_WIDTH = 400;

/** 小的横向排布容器（避免为一个 gap 引入 antd Space 的额外样式） */
const Space0 = ({ children }) => (
  <div style={{ display: 'flex', alignItems: 'center', gap: 2 }}>{children}</div>
);

/** 工具调用卡片：与预算助手页保持一致的外观 */
const ToolCallCard = ({ ev, result }) => (
  <div style={{
    marginTop: 8, marginBottom: 8,
    padding: '8px 12px', borderRadius: 8,
    background: '#fafafa', border: '1px solid #e8e8e8',
    fontSize: 12, color: '#333',
  }}>
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
      <ToolOutlined style={{ color: '#1677ff' }} />
      <span style={{ fontWeight: 600, fontSize: 12 }}>{ev.name}</span>
      {!result && <Spin size="small" />}
      {result && result.ok && (
        <span style={{ color: '#52c41a', fontSize: 12 }}>
          <CheckCircleOutlined /> 完成
        </span>
      )}
      {result && !result.ok && (
        <span style={{ color: '#ff4d4f', fontSize: 12 }}>
          <CloseCircleOutlined /> 失败
        </span>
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

const MessageBubble = ({ msg }) => {
  const isUser = msg.role === 'user';
  const events = Array.isArray(msg.events) ? msg.events : [];
  const results = {};
  for (const ev of events) {
    if (ev.type === 'tool_result') results[ev.tool_call_id] = ev;
  }
  const toolNodes = events
    .filter((ev) => ev.type === 'tool_call')
    .map((ev) => <ToolCallCard key={ev.id} ev={ev} result={results[ev.id]} />);
  const errEvent = events.find((e) => e.type === 'error');
  // 和预算助手页一致：思考过程不展示；流式时 </think> 还没到也要挡掉
  const text = (msg.content || '').replace(/<think[^>]*>[\s\S]*?(<\/think>|$)/gi, '').trim();

  return (
    <div style={{
      display: 'flex', gap: 8, marginBottom: 14,
      flexDirection: isUser ? 'row-reverse' : 'row',
      alignItems: 'flex-start',
    }}>
      <div style={{
        width: 26, height: 26, borderRadius: '50%', flexShrink: 0,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        background: isUser ? '#e6f4ff' : '#f0f5ff',
        color: isUser ? '#1677ff' : '#2f54eb',
        fontSize: 13,
      }}>
        {isUser ? <UserOutlined /> : <RobotOutlined />}
      </div>
      <div style={{
        maxWidth: 'calc(100% - 46px)',
        minWidth: 0,
        background: isUser ? 'linear-gradient(135deg,#0ea5e9,#3b82f6)' : '#fff',
        color: isUser ? '#fff' : '#1f2937',
        border: isUser ? 'none' : '1px solid #eef0f3',
        borderRadius: isUser ? '12px 12px 4px 12px' : '12px 12px 12px 4px',
        padding: '9px 12px',
        boxShadow: isUser ? '0 2px 8px rgba(14,165,233,0.22)' : '0 1px 3px rgba(15,23,42,0.04)',
        fontSize: 13,
        lineHeight: 1.6,
      }}>
        {toolNodes.length > 0 && <div style={{ marginBottom: 6 }}>{toolNodes}</div>}
        {text && (
          <div style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{text}</div>
        )}
        {errEvent && (
          <div style={{ marginTop: 6, color: '#ff4d4f', fontSize: 12 }}>
            {errEvent.message || '出错了'}
          </div>
        )}
        {!text && toolNodes.length === 0 && !errEvent && (
          <Spin size="small" />
        )}
      </div>
    </div>
  );
};

/**
 * 预算表预览页的右侧对话窗。
 *
 * 和预算助手页是**同一个会话**（读写同一个 sessionId 的消息），
 * 只是嵌在预览页里，改完预算不用退回去看对话。
 */
const AgentChatDock = ({ sessionId, open, onToggle, onTurnDone }) => {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [loading, setLoading] = useState(false);
  const listRef = useRef(null);
  const loadedRef = useRef(false);

  const reload = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      setMessages(await loadSessionMessages(api, sessionId));
    } catch (_) {
      // 历史拉取失败不阻塞对话
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  // 展开时才加载历史；每次重新展开都刷一遍，保证和助手页看到的一致
  useEffect(() => {
    if (!open || !sessionId) return;
    loadedRef.current = true;
    reload();
  }, [open, sessionId, reload]);

  // 新消息滚到底
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, open]);

  const patchLive = (patchFn) => {
    setMessages((prev) => prev.map((m) => (m.id === 'dock-live' ? patchFn(m) : m)));
  };

  const handleSend = async () => {
    const text = input.trim();
    if (!text || sending || !sessionId) return;
    setInput('');
    setSending(true);
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', content: text },
      { id: 'dock-live', role: 'assistant', content: '', events: [] },
    ]);

    let buf = '';
    let touchedBudget = false;   // 本轮是否调用了改预算的工具
    try {
      await streamChat(sessionId, { message: text }, (event, data) => {
        switch (event) {
          case 'assistant_delta':
            buf += data.content || '';
            patchLive((m) => ({ ...m, content: buf }));
            break;
          case 'tool_call':
            // 只有「会改数据」的工具才需要刷新预览：
            // 预算条目增删改 / 生成预算 / 改耗材 / 改设备 / 批量改采购状态。
            // 注意别把 quota_list_budget 这类只读工具算进来，否则白刷一次。
            if (/quota_(add|update|delete)_budget|quota_generate_budget|quota_update_material|quota_update_equipment|quota_set_purchase_status/i
              .test(data.name || '')) {
              touchedBudget = true;
            }
            patchLive((m) => ({ ...m, events: [...(m.events || []), { type: 'tool_call', ...data }] }));
            break;
          case 'tool_result':
            patchLive((m) => ({ ...m, events: [...(m.events || []), { type: 'tool_result', ...data }] }));
            break;
          case 'assistant_reset':
            buf = '';
            patchLive((m) => ({ ...m, content: '' }));
            break;
          case 'error':
            message.error(data.message || '对话出错');
            patchLive((m) => ({ ...m, events: [...(m.events || []), { type: 'error', message: data.message }] }));
            break;
          case 'done':
            // 用 DB 里的真实消息替换掉流式气泡（拿到数字 id 与完整 events）
            setTimeout(() => {
              reload();
              // 没动预算就不打扰；动了则把「改了哪些」告诉外层，由它决定自动刷新还是提示
              if (touchedBudget) onTurnDone?.({ budgetTouched: true });
            }, 200);
            break;
          default:
            break;
        }
      });
    } catch (e) {
      message.error('发送失败：' + (e.message || ''));
      patchLive((m) => ({ ...m, events: [...(m.events || []), { type: 'error', message: e.message }] }));
    } finally {
      setSending(false);
    }
  };

  if (!open) {
    return (
      <div style={{
        width: 44, flexShrink: 0, background: '#fff',
        borderLeft: '1px solid #e8e8e8',
        display: 'flex', flexDirection: 'column', alignItems: 'center',
        paddingTop: 12, gap: 10,
      }}>
        <Tooltip title="展开对话">
          <Button type="text" icon={<MenuUnfoldOutlined />} onClick={onToggle} />
        </Tooltip>
        <div style={{
          writingMode: 'vertical-rl', color: '#8c8c8c', fontSize: 12,
          letterSpacing: 4, marginTop: 4, userSelect: 'none',
        }}>
          预算助手
        </div>
      </div>
    );
  }

  return (
    <div style={{
      width: PANEL_WIDTH, flexShrink: 0, background: '#fff',
      borderLeft: '1px solid #e8e8e8',
      display: 'flex', flexDirection: 'column', minHeight: 0,
    }}>
      {/* 头部 */}
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '10px 12px', borderBottom: '1px solid #f0f0f0',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <RobotOutlined style={{ color: '#1677ff' }} />
          <span style={{ fontWeight: 600, fontSize: 14 }}>预算助手</span>
          <span style={{ fontSize: 12, color: '#bfbfbf' }}>#{sessionId}</span>
        </div>
        <Space0>
          <Tooltip title="刷新对话">
            <Button type="text" size="small" onClick={reload} loading={loading}>刷新</Button>
          </Tooltip>
          <Tooltip title="收起">
            <Button type="text" size="small" icon={<MenuFoldOutlined />} onClick={onToggle} />
          </Tooltip>
        </Space0>
      </div>

      {/* 消息区 */}
      <div
        ref={listRef}
        style={{
          flex: 1, minHeight: 0, overflowY: 'auto',
          padding: '14px 12px', background: '#fafcff',
        }}
      >
        {loading && messages.length === 0 && (
          <div style={{ textAlign: 'center', color: '#94a3b8', paddingTop: 40 }}>
            <Spin /> <span style={{ marginLeft: 8 }}>加载对话…</span>
          </div>
        )}
        {!loading && messages.length === 0 && (
          <div style={{ textAlign: 'center', color: '#94a3b8', fontSize: 13, paddingTop: 40 }}>
            还没有对话，直接问就行
          </div>
        )}
        {messages.map((m) => <MessageBubble key={m.id} msg={m} />)}
      </div>

      {/* 输入区 */}
      <div style={{ padding: 10, borderTop: '1px solid #f0f0f0', background: '#fff' }}>
        <Input.TextArea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="继续对话，或输入「重新生成预算表」"
          autoSize={{ minRows: 2, maxRows: 5 }}
          disabled={sending}
          onPressEnter={(e) => {
            if (!e.shiftKey) { e.preventDefault(); handleSend(); }
          }}
          style={{ fontSize: 13, borderRadius: 8 }}
        />
        <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}>
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={sending}
            onClick={handleSend}
            style={{
              background: 'linear-gradient(135deg,#0ea5e9,#3b82f6)',
              border: 'none', borderRadius: 8,
            }}
          >
            发送
          </Button>
        </div>
      </div>
    </div>
  );
};

export default AgentChatDock;
