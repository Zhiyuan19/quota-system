import React, { useCallback, useEffect, useRef, useState } from 'react';

const api = async (url, opts = {}) => {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail || JSON.stringify(j); } catch (e) { /* ignore */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

const STATUS_LABEL = { uploaded: '待解析', parsing: '解析中', parsed: '已解析', failed: '解析失败', pending_p3: '待视觉解析', pending_conversion: 'DWG待转DXF', unsupported: '不支持' };
const KIND_LABEL = { spreadsheet: '表格', document: '文档', presentation: '演示', pdf: 'PDF', drawing: '图纸', image: '图片', other: '其他' };

function fmtText(text, files) {
  let h = esc(text || '');
  const names = (files || []).map((f) => f.filename).sort((a, b) => b.length - a.length);
  for (const fn of names) {
    h = h.split(`@${esc(fn)}`).join(`<span class="chat-at">@${esc(fn)}</span>`);
  }
  return h;
}

const SUGS = [
  '这个项目有哪些机房与机柜要求？',
  '4-15机柜还有多少空闲U位？',
  '在4-15机柜再扩容一台分布式存储节点服务器（华为C36E，4U，配置同存量），管理口接入千兆接入层交换机-1（管理），并补充管理网线和设备标签',
];

/**
 * P7 右侧可折叠设计助手对话窗（Univer 编辑器内使用）：
 * - 与主页面共用项目级会话（chat_sessions / chat_messages）
 * - 附件按钮：上传并同步解析，解析结果进入项目事实模型与 @ 候选
 * - 输入 @ 引用已上传文件
 * - 助手建议里的 ops 可点「确认并生成图纸」写回模板并生成新图纸
 */
export default function AgentChatDock({ projectId, open, onToggle, currentCid, refreshKey }) {
  const [messages, setMessages] = useState([]);
  const [files, setFiles] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [mention, setMention] = useState(null); // {start, q}
  const [applyingId, setApplyingId] = useState(null);
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const fileRef = useRef(null);
  const mentionStartRef = useRef(null);

  const load = useCallback(async () => {
    if (!projectId) return;
    try {
      const sid = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : '';
      const d = await api(`/api/projects/${projectId}/chat${sid}`);
      setSessionId(d.session_id);
      setMessages(d.messages || []);
      setFiles(d.files || []);
    } catch (e) { /* 历史加载失败不阻塞对话 */ }
  }, [projectId, sessionId]);

  useEffect(() => {
    if (!projectId) return;
    setSessionId(null); setMessages([]); setFiles([]);
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, refreshKey]);

  useEffect(() => { if (open) load(); /* 展开时刷新，与主页面同步 */ }, [open, load]);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending, open]);

  useEffect(() => {
    const onDocClick = (e) => {
      if (!e.target.closest || !e.target.closest('.chat-compose')) setMention(null);
    };
    document.addEventListener('click', onDocClick);
    return () => document.removeEventListener('click', onDocClick);
  }, []);

  const refsInInput = (text) => (files || []).filter((f) => (text || '').includes(`@${f.filename}`));

  const mentionIds = (text) => {
    const ids = [];
    for (const f of [...(files || [])].sort((a, b) => b.filename.length - a.filename.length)) {
      const stem = f.filename.replace(/\.[a-zA-Z0-9]{2,5}$/, '');
      if ((text || '').includes(`@${f.filename}`) || (stem && (text || '').includes(`@${stem}`))) {
        if (!ids.includes(f.id)) ids.push(f.id);
      }
    }
    return ids;
  };

  const onInputChange = (e) => {
    const val = e.target.value;
    setInput(val);
    const pos = e.target.selectionStart ?? val.length;
    const before = val.slice(0, pos);
    const m = /@([^\s@]*)$/.exec(before);
    if (!m) { setMention(null); mentionStartRef.current = null; return; }
    mentionStartRef.current = pos - m[0].length;
    setMention({ q: m[1].toLowerCase() });
  };

  const pickMention = (fid) => {
    const f = (files || []).find((x) => x.id === fid);
    const el = inputRef.current;
    if (!f || !el) return;
    const v = el.value || '';
    const start = mentionStartRef.current != null ? mentionStartRef.current : v.length;
    const end = el.selectionStart != null && el.selectionStart >= start ? el.selectionStart : v.length;
    const next = v.slice(0, start) + `@${f.filename} ` + v.slice(end);
    setInput(next);
    setMention(null);
    mentionStartRef.current = null;
    setTimeout(() => {
      el.focus();
      try { el.selectionStart = el.selectionEnd = next.length; } catch (e) { /* ignore */ }
    }, 0);
  };

  const removeMention = (fid) => {
    const f = (files || []).find((x) => x.id === fid);
    if (!f) return;
    setInput((v) => (v || '').split(`@${f.filename}`).join('').replace(/ {2,}/g, ' ').trim());
  };

  const onKeyDown = (e) => {
    if (e.key === 'Escape') { setMention(null); return; }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  const send = async () => {
    if (sending || uploading || !projectId) return;
    const text = input.trim();
    if (!text) return;
    const ids = mentionIds(text);
    setInput(''); setMention(null); setSending(true);
    try {
      const d = await api(`/api/projects/${projectId}/chat/messages`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, referenced_file_ids: ids, session_id: sessionId }),
      });
      if (d.session_id) setSessionId(d.session_id);
    } catch (e) { /* 错误消息由刷新后展示/或保留输入 */ }
    setSending(false);
    await load();
  };

  const applyOps = async (mid) => {
    if (applyingId) return;
    setApplyingId(mid);
    try {
      const r = await api(`/api/chat/messages/${mid}/apply`, { method: 'POST' });
      if (r.editor_url && r.changeset?.id && r.changeset.id !== currentCid) {
        setMessages((prev) => prev); // 由 load 刷新
      }
    } catch (e) { /* ignore; load 后仍可重试 */ }
    setApplyingId(null);
    await load();
  };

  const onUpload = async (ev) => {
    const fl = Array.from(ev.target.files || []);
    ev.target.value = '';
    if (!fl.length || !projectId || uploading || sending) return;
    setUploading(true);
    const fd = new FormData();
    for (const f of fl) fd.append('files', f);
    try {
      const d = await api(`/api/projects/${projectId}/chat/upload?session_id=${encodeURIComponent(sessionId || '')}`, { method: 'POST', body: fd });
      if (d.session_id) setSessionId(d.session_id);
    } catch (e) { /* ignore */ }
    setUploading(false);
    await load();
  };

  const refs = refsInInput(input);
  const mentionFiles = mention
    ? (files || []).filter((f) => !mention.q || f.filename.toLowerCase().includes(mention.q)).slice(0, 12)
    : [];

  if (!open) {
    return (
      <div className="chat-dock collapsed">
        <div className="chat-collapsed">
          <button className="btn icon" onClick={onToggle} title="展开设计助手" aria-label="展开设计助手">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8.5 3L4.5 7L8.5 11" stroke="#5A5F6A" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
          <div className="chat-vert">设计助手</div>
        </div>
      </div>
    );
  }

  const renderMessage = (m) => {
    if (m.role === 'user') {
      const refFiles = (m.meta && m.meta.referenced_files) || [];
      return (
        <div className="msg user" key={m.id}>
          <div className="body">
            <span dangerouslySetInnerHTML={{ __html: fmtText(m.content, files) }} />
            {refFiles.length ? <div className="refline">引用 {refFiles.join('、')}</div> : null}
          </div>
        </div>
      );
    }
    const meta = m.meta || {};
    const kind = meta.kind || '';
    if (kind === 'upload') {
      return (
        <div className="msg sys" key={m.id}>
          <div className="t">附件已解析</div>
          <div className="body">{m.content}</div>
        </div>
      );
    }
    if (kind === 'error') {
      return (
        <div className="msg" key={m.id}>
          <div className="who">设计助手</div>
          <div className="body" style={{ color: 'var(--red)' }}>{m.content}</div>
        </div>
      );
    }
    const head = (
      <div className="who">
        设计助手
        {meta.elapsed ? <span className="time">{String(meta.elapsed)} 秒</span> : null}
      </div>
    );
    if (kind === 'applied') {
      return (
        <div className="msg" key={m.id}>
          {head}
          <div className="body">{m.content}</div>
          {meta.changeset_id ? (
            <div className="acts">
              {meta.changeset_id === currentCid ? <span className="applied">当前正在编辑此图纸</span> : (
                <a href={`/editor?cid=${encodeURIComponent(meta.changeset_id)}&project=${encodeURIComponent(projectId || '')}`}><button className="btn primary">打开新图纸</button></a>
              )}
              <a className="btn link" href={`/api/changesets/${meta.changeset_id}/download`} target="_blank" rel="noreferrer">下载 xlsx</a>
            </div>
          ) : null}
        </div>
      );
    }
    const ops = meta.ops || [];
    const t = (meta.diff || {}).totals || {};
    const pv = meta.plan_validation || {};
    return (
      <div className="msg" key={m.id}>
        {head}
        <div className="body"><span dangerouslySetInnerHTML={{ __html: fmtText(m.content, files) }} /></div>
        {(meta.assumptions || []).length ? <div className="note"><b>型号假设</b><ul>{meta.assumptions.map((x, i) => <li key={i}>{x}</li>)}</ul></div> : null}
        {(meta.questions || []).length ? <div className="note warn"><b>需要你确认</b><ul>{meta.questions.map((x, i) => <li key={i}>{x}</li>)}</ul></div> : null}
        {(meta.referenced_files || []).length ? <div className="refline">本轮引用 {meta.referenced_files.join('、')}</div> : null}
        {ops.length ? (
          <>
            <div className="diff-rows">
              <div className="r"><span className="n">+{t.added || 0}</span><span className="l">新增</span><span className="s">ops {ops.length} 项</span></div>
              <div className="r"><span className="n">~{t.changed || 0}</span><span className="l">修改</span><span className="s" /></div>
              <div className="r"><span className={`n ${pv.ok ? 'ok' : ''}`}>{pv.ok ? '通过' : '有错'}</span><span className="l">预演校验</span><span className="s">{pv.ok ? '无越界机位' : ''}</span></div>
            </div>
            {(meta.preflight_issues || []).length ? <div className="issue">{meta.preflight_issues.slice(0, 6).join('\n')}</div> : null}
            <details className="chat-details">
              <summary>查看结构化变更（{ops.length} 项）</summary>
              <pre className="chat-json">{JSON.stringify(ops, null, 2)}</pre>
            </details>
            {meta.applied && meta.applied_changeset_id ? (
              <>
                <div className="applied">已生成图纸 {meta.output_name || ''}</div>
                <div className="acts">
                  {meta.applied_changeset_id === currentCid ? <span className="applied">当前正在编辑此图纸</span> : (
                    <a href={`/editor?cid=${encodeURIComponent(meta.applied_changeset_id)}&project=${encodeURIComponent(projectId || '')}`}><button className="btn primary">打开新图纸</button></a>
                  )}
                  <a className="btn link" href={`/api/changesets/${meta.applied_changeset_id}/download`} target="_blank" rel="noreferrer">下载 xlsx</a>
                </div>
              </>
            ) : (
              <div className="acts">
                <button className="btn accent" disabled={applyingId === m.id} onClick={() => applyOps(m.id)}>
                  {applyingId === m.id ? '生成中…' : '确认并生成图纸'}
                </button>
                <span className="hint">写回模板约 15 秒</span>
              </div>
            )}
          </>
        ) : null}
      </div>
    );
  };

  return (
    <div className="chat-dock">
      <div className="chat-expanded">
        <div className="chat-head">
          <div className="chat-title">设计助手</div>
          <div className="chat-sub">同一会话</div>
          <button className="btn link" onClick={load} title="刷新对话">刷新</button>
          <button className="btn icon" onClick={onToggle} title="收起" aria-label="收起">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M5.5 3L9.5 7L5.5 11" stroke="#5A5F6A" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
        </div>
        <div className="chat-msgs" ref={listRef}>
          {!messages.length && !sending ? (
            <div className="chat-empty">
              <div className="ce-title">设计助手</div>
              <div className="ce-desc">描述设计变更或直接提问；输入 @ 引用输入文件，或点「附件」上传新文件让系统解析。</div>
              <div className="chat-sugs">
                {SUGS.map((s) => (
                  <button key={s} onClick={() => { setInput(s); inputRef.current?.focus(); }}>{s}</button>
                ))}
              </div>
            </div>
          ) : null}
          {messages.map(renderMessage)}
          {sending ? (
            <div className="msg">
              <div className="who">设计助手</div>
              <div className="body"><span className="chat-typing">思考中…（约 10-20 秒）</span></div>
            </div>
          ) : null}
        </div>
        <div className="chat-compose">
          {mention ? (
            <div className="chat-mention" style={{ display: 'block' }}>
              {mentionFiles.length ? mentionFiles.map((f) => (
                <div className="chat-mention-item" key={f.id} onMouseDown={(e) => { e.preventDefault(); pickMention(f.id); }}>
                  <span className="cm-name">@{f.filename}</span>
                  <span className="cm-meta">{KIND_LABEL[f.kind] || f.kind || ''} · {STATUS_LABEL[f.status] || f.status} · {f.fact_count || 0} 条事实</span>
                </div>
              )) : <div className="chat-mention-empty">没有匹配的已上传文件（可点「附件」上传）</div>}
            </div>
          ) : null}
          <div className="chat-box">
            <div className="chat-refs">
              {refs.map((f) => (
                <span className="chat-ref-chip" key={f.id} title={f.filename}>
                  <span>@ {f.filename}</span>
                  <button onClick={() => removeMention(f.id)} title="移除引用">×</button>
                </span>
              ))}
            </div>
            <textarea
              ref={inputRef}
              className="chat-textarea"
              rows={2}
              value={input}
              onChange={onInputChange}
              onKeyDown={onKeyDown}
              placeholder="描述设计变更，或输入 @ 引用文件"
            />
            <div className="chat-actions">
              <label className="chat-upload-btn" title="上传更多输入文件（PDF/Word/PPT/Excel/Visio/DWG），系统自动解析后可用于对话">
                <svg width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M11.5 6.6L6.8 11.3C5.7 12.4 3.9 12.4 2.8 11.3C1.7 10.2 1.7 8.4 2.8 7.3L7.9 2.2C8.6 1.5 9.7 1.5 10.4 2.2C11.1 2.9 11.1 4 10.4 4.7L5.9 9.2C5.5 9.6 4.9 9.6 4.5 9.2C4.1 8.8 4.1 8.2 4.5 7.8L9 3.3" stroke="#5A5F6A" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
                {uploading ? '解析中…' : '附件'}
                <input ref={fileRef} type="file" multiple accept=".xlsx,.xls,.csv,.docx,.pdf,.pptx,.vsd,.vsdx,.vsdm,.dwg,.dxf,.png,.jpg,.jpeg,.txt" onChange={onUpload} />
              </label>
              <span className="chat-hint">{uploading ? '正在上传并解析附件…' : 'Enter 发送 · Shift + Enter 换行'}</span>
              <button className="btn primary" disabled={sending || uploading || !projectId} onClick={send}>{sending ? '思考中…' : '发送'}</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
