/**
 * 聊天消息与「工具调用卡片」的公共处理。
 *
 * 预算助手页（AgentChatPage）和预览页的侧边对话（AgentChatDock）共用同一套逻辑，
 * 保证两边看到的对话完全一致。
 */

export const ANALYSIS_KEYWORDS = ['quota_parse_diagram', 'quota_infer_rooms', 'quota_count_boards'];

/**
 * 工具卡片（tool_call / tool_result）在流式时只存在于内存的 events 里，
 * 退出会话再进来就没了。这里把 DB 里的 assistant.tool_calls + 紧随的 role=tool 消息
 * 重新拼成一样的 events，保证「刷新后卡片还在」。
 */
export const attachToolEvents = (list) => {
  const results = {};
  for (const m of list) {
    if (m.role === 'tool' && m.tool_call_id) results[m.tool_call_id] = m;
  }
  return list.map((m) => {
    if (m.role !== 'assistant' || !Array.isArray(m.tool_calls) || m.tool_calls.length === 0) {
      return m;
    }
    const events = [];
    for (const tc of m.tool_calls) {
      const fn = tc.function || {};
      events.push({
        type: 'tool_call',
        id: tc.id,
        name: fn.name || '',
        // DB 里存的是字符串；万一哪天改成对象，这里兜一下，否则渲染 JSON.parse 会炸
        arguments: typeof fn.arguments === 'string'
          ? fn.arguments
          : JSON.stringify(fn.arguments || {}),
        iteration: 0,
      });
      const r = results[tc.id];
      if (!r) continue;
      const content = r.content || '';
      let ok = true;
      try {
        const parsed = JSON.parse(content);
        ok = !(parsed && parsed.error);
      } catch (_) { /* 非 JSON 结果按成功处理 */ }
      events.push({
        type: 'tool_result',
        tool_call_id: tc.id,
        name: fn.name || '',
        ok,
        length: content.length,
        preview: content.length <= 500 ? content : `${content.slice(0, 500)}... (${content.length} chars)`,
      });
    }
    return { ...m, events };
  });
};

/** 隐藏 tool 角色消息与「自动分析」用的内部 prompt 气泡 */
export const filterAnalysisMsg = (msg) =>
  !(msg.role === 'user' && ANALYSIS_KEYWORDS.some((kw) => msg.content?.includes(kw))) &&
  msg.role !== 'tool';

/** 拉取并整理某个会话的历史消息（已挂好 events） */
export const loadSessionMessages = async (api, sessionId) => {
  const res = await api.get(`/agent/sessions/${sessionId}/messages`);
  return attachToolEvents(res.data || []).filter(filterAnalysisMsg);
};
