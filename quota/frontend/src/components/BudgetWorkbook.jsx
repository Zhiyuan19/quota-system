/**
 * 预算表在线预览容器。
 *
 * P0: 只读，snapshot 由 GET /agent/sessions/{id}/preview 提供。
 * P1: 将按 editable 白名单解锁数据区。
 */
import { useEffect, useRef, useState } from 'react';
import { Spin, Alert } from 'antd';
import { createUniverInstance, disposeUniver } from '../lib/univer/setup';
import { getPreview } from '../lib/api/preview';

const BudgetWorkbook = ({ sessionId }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    let cancelled = false;
    // 依赖（sessionId）变更时同步重置加载/错误态，是刻意的重置行为
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    setError('');
    getPreview(sessionId)
      .then((data) => {
        if (cancelled) return;
        setSnapshot(data.snapshot);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e?.response?.data?.detail || e.message || '预览加载失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [sessionId]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !snapshot) return undefined;

    let cancelled = false;
    try {
      const { univer } = createUniverInstance(el, snapshot);
      if (cancelled) {
        disposeUniver(univer);
        return undefined;
      }
      univerRef.current = univer;
    } catch (e) {
      console.error('[BudgetWorkbook] Univer 初始化失败:', e);
      // createUniverInstance 同步抛错，需同步把失败反映到 UI
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setError(`渲染失败: ${e.message}`);
    }

    return () => {
      cancelled = true;
      disposeUniver(univerRef.current);
      univerRef.current = null;
    };
  }, [snapshot]);

  if (error) {
    return <Alert type="error" showIcon message={error} />;
  }

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      {loading && (
        <div style={{
          position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column',
          alignItems: 'center', justifyContent: 'center', zIndex: 10, background: 'rgba(255,255,255,.7)',
        }}>
          <Spin size="large" />
          <div style={{ marginTop: 12, color: '#666' }}>正在生成预算表快照...</div>
        </div>
      )}
      <div
        ref={containerRef}
        style={{ width: '100%', height: '100%', minHeight: 400, background: '#fff' }}
      />
    </div>
  );
};

export default BudgetWorkbook;
