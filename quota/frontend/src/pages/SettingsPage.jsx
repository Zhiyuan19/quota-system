import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AutoComplete, Button, Col, Form, Input, Row, Select, Skeleton, Spin, Tooltip, message,
} from 'antd';
import {
  ApiOutlined, CheckCircleOutlined, CloseCircleOutlined,
  InfoCircleOutlined, LoadingOutlined,
} from '@ant-design/icons';
import api from '../api';
import { parseProvider } from '../lib/providerMeta';
import '../settingsPage.css';

const NOTES = [
  'API Key 会被加密存储在本地，不会上传到任何第三方服务',
  '未配置时，系统会回退到环境变量中的默认模型',
  '配置仅对当前登录账号生效，不影响其他用户',
];

const SettingsPage = () => {
  const [providers, setProviders] = useState([]);
  const [activeConfig, setActiveConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [form] = Form.useForm();
  const [modelOptions, setModelOptions] = useState([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  // 已拉取过的 provider（成功才保留，失败要允许重试）
  const fetchedProvidersRef = useRef(new Set());

  // 表单里正在编辑的 provider —— 驱动右栏高亮
  const selectedProviderId = Form.useWatch('provider', form);
  // 已保存生效的 provider —— 驱动「当前」chip 与「当前激活」卡片
  const activeProviderId = activeConfig?.provider || '';
  const activeProvider = providers.find((p) => p.id === activeProviderId);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      // 刻意不在这里 setLoading(true)：loading 初值已经是 true，
      // 而在 effect 体内同步 setState 会触发 eslint 的 react-hooks/set-state-in-effect。
      try {
        const [provRes, cfgRes] = await Promise.all([
          api.get('/settings/llm/providers'),
          api.get('/settings/llm/active'),
        ]);
        if (cancelled) return;
        const list = Array.isArray(provRes.data) ? provRes.data : [];
        const cfg = cfgRes.data || null;
        setProviders(list);
        setActiveConfig(cfg);
        if (cfg && cfg.provider) {
          form.setFieldsValue({
            provider: cfg.provider,
            base_url: cfg.base_url,
            model: cfg.model,
            api_key: cfg.api_key_masked || '',
          });
        }
      } catch (e) {
        if (!cancelled) message.error('加载配置失败：' + (e.message || ''));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [form]);

  /**
   * 懒加载某 provider 的候选模型。同一 provider 只拉一次（失败可重试）。
   *
   * 拉不到就退化成空候选 —— 用户仍可手输模型名（设计 D8/G4）。
   */
  const loadModelOptions = useCallback(async (providerId) => {
    if (!providerId || fetchedProvidersRef.current.has(providerId)) return;
    fetchedProvidersRef.current.add(providerId);
    setModelsLoading(true);
    try {
      const res = await api.get(`/settings/llm/providers/${providerId}/models`);
      // 竞态守卫：用户可能在响应回来前已切到别的 provider（首次拉取约 2s，足够发生）。
      // 那批候选与当前 provider 不匹配，必须丢弃 —— 否则用户会看到别家的模型名并误选。
      if (form.getFieldValue('provider') !== providerId) return;
      const list = Array.isArray(res.data?.models) ? res.data.models : [];
      setModelOptions(list.map((m) => ({ value: m, label: m })));
    } catch {
      // 失败：清空候选并允许重试，绝不弹错（G4）
      fetchedProvidersRef.current.delete(providerId);
      if (form.getFieldValue('provider') === providerId) setModelOptions([]);
    } finally {
      setModelsLoading(false);
    }
  }, [form]);

  /**
   * 选定提供商：左栏下拉与右栏列表共用同一条路径。
   *
   * 必须显式清 testResult：`form.setFieldsValue`（source: 'external'）**不会**触发
   * Form 的 onValuesChange —— 只有用户直接操作控件才会。少了这行，"从右栏点另一个
   * provider"这条路径上的测试结果会原样残留（而左栏下拉路径会被 onValuesChange 清掉）。
   */
  const selectProvider = useCallback((providerId) => {
    const prov = providers.find((p) => p.id === providerId);
    if (!prov) return;
    setTestResult(null);
    setModelOptions([]);
    loadModelOptions(providerId);
    form.setFieldsValue({
      provider: providerId,
      base_url: prov.default_base_url || '',
      model: prov.default_model || '',
    });
  }, [providers, form, loadModelOptions]);

  /**
   * key 未改动：字段值就是后端回给我们的掩码，且确实存过 key。
   * 此时保存/测试都传空串，由后端保留旧值。
   */
  const isKeyUnchanged = useCallback((value) => (
    Boolean(activeConfig?.api_key_set)
    && Boolean(value)
    && value === activeConfig.api_key_masked
  ), [activeConfig]);

  const buildPayload = (values) => ({
    provider: values.provider,
    base_url: values.base_url || '',
    model: values.model || '',
    api_key: isKeyUnchanged(values.api_key) ? '' : (values.api_key || ''),
  });

  const handleTest = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      message.warning('请先填写完整表单');
      return;
    }
    setTesting(true);
    setTestResult(null);
    try {
      const res = await api.post('/settings/llm/test', buildPayload(values));
      setTestResult(res.data || null);
    } catch (e) {
      message.error('测试失败：' + (e.message || ''));
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      message.warning('请先填写完整表单');
      return;
    }
    setSaving(true);
    let saved = false;
    try {
      const res = await api.put('/settings/llm/active', buildPayload(values));
      setActiveConfig(res.data || null);
      saved = true;
      message.success('已保存配置，下次请求生效');
    } catch (e) {
      const detail = e.response?.data?.detail || e.message;
      message.error('保存失败：' + detail);
    }
    // 保存成功后再刷新掩码。这一步失败**不能**被报成"保存失败"（保存其实已经生效了），
    // 所以必须出上面的 try —— 否则用户会以为没保存、重复操作。
    if (saved) {
      try {
        const cfgRes = await api.get('/settings/llm/active');
        setActiveConfig(cfgRes.data || null);
        form.setFieldsValue({ api_key: cfgRes.data?.api_key_masked || '' });
        setTestResult(null);
      } catch {
        // 掩码没刷新不影响保存结果，保持现状即可
      }
    }
    setSaving(false);
  };

  const handleProviderKeyDown = (event, providerId) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      selectProvider(providerId);
    }
  };

  const providerOptions = providers.map((p) => {
    const meta = parseProvider(p);
    return { value: p.id, label: p.name, summary: meta.summary, tags: meta.tags };
  });

  return (
    <div className="settings-page">
      <header className="settings-page__header">
        <h1 className="settings-page__title">模型提供商配置</h1>
        <p className="settings-page__subtitle">
          为 Agent 选择推理服务商，并配置访问凭据与默认模型。
        </p>
      </header>

      <div className="settings-page__notice">
        <InfoCircleOutlined />
        <span>切换模型提供商后，下次 Agent 请求立即生效，无需重启服务。</span>
      </div>

      <div className="settings-page__grid">
        <section className="settings-page__card">
          {loading ? (
            <Skeleton active paragraph={{ rows: 6 }} />
          ) : (
            <Form
              form={form}
              layout="vertical"
              requiredMark="optional"
              onValuesChange={() => setTestResult(null)}
            >
              <Form.Item
                name="provider"
                label="提供商"
                rules={[{ required: true, message: '请选择提供商' }]}
              >
                <Select
                  placeholder="选择模型提供商"
                  style={{ width: '100%' }}
                  onChange={selectProvider}
                  options={providerOptions}
                  optionRender={(option) => (
                    <div className="settings-page__option">
                      <span className="settings-page__option-name">{option.data.label}</span>
                      {option.data.summary ? (
                        <span className="settings-page__option-summary">{option.data.summary}</span>
                      ) : null}
                      {option.data.tags.map((tag) => (
                        <span key={tag} className="settings-page__chip settings-page__chip--tag">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                />
              </Form.Item>

              <Form.Item
                name="api_key"
                label="API Key"
                tooltip="已配置过的 Key 会以掩码显示，不修改请直接保存"
              >
                <Input.Password placeholder="sk-..." autoComplete="off" />
              </Form.Item>

              <Row gutter={16}>
                <Col xs={24} md={14}>
                  <Form.Item
                    name="base_url"
                    label="Base URL"
                    rules={[{ required: true, message: '请填写 Base URL' }]}
                  >
                    <Input placeholder="https://api.example.com/v1" />
                  </Form.Item>
                </Col>
                <Col xs={24} md={10}>
                  <Form.Item
                    name="model"
                    label="模型"
                    rules={[{ required: true, message: '请填写模型名称' }]}
                  >
                    <AutoComplete
                      options={modelOptions}
                      onFocus={() => loadModelOptions(form.getFieldValue('provider'))}
                      filterOption={(input, option) => (
                        String(option?.value || '')
                          .toLowerCase()
                          .includes(String(input).toLowerCase())
                      )}
                      notFoundContent={
                        modelsLoading ? <Spin size="small" /> : '未获取到候选，可直接输入模型名'
                      }
                    >
                      <Input placeholder="gpt-4o-mini" />
                    </AutoComplete>
                  </Form.Item>
                </Col>
              </Row>

              <div className="settings-page__actions">
                <div className="settings-page__actions-main">
                  <Button
                    icon={testing ? <LoadingOutlined /> : <ApiOutlined />}
                    onClick={handleTest}
                    loading={testing}
                  >
                    测试连接
                  </Button>
                  <Button type="primary" onClick={handleSave} loading={saving}>
                    保存配置
                  </Button>
                  {testResult ? (
                    testResult.ok ? (
                      <span className="settings-page__chip settings-page__chip--ok">
                        <CheckCircleOutlined />
                        {testResult.message}
                      </span>
                    ) : (
                      <Tooltip title={testResult.message}>
                        <span className="settings-page__chip settings-page__chip--fail">
                          <CloseCircleOutlined />
                          <span className="settings-page__chip-text">{testResult.message}</span>
                        </span>
                      </Tooltip>
                    )
                  ) : null}
                </div>
                <div className="settings-page__actions-right">
                  <span className="settings-page__chip settings-page__chip--current">
                    {activeProviderId
                      ? `当前激活 · ${activeProviderId} / ${activeConfig?.model || '—'}`
                      : '当前未配置'}
                  </span>
                </div>
              </div>
            </Form>
          )}
        </section>

        <aside className="settings-page__side">
          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>当前激活</h2>
              {activeProviderId ? (
                <span className="settings-page__chip settings-page__chip--live">已生效</span>
              ) : null}
            </div>
            {activeProviderId ? (
              <div className="settings-page__kv">
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">提供商</span>
                  <span className="settings-page__kv-value" data-testid="active-provider">
                    {activeProvider?.name || activeProviderId}
                  </span>
                </div>
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">模型</span>
                  <span className="settings-page__kv-value" data-testid="active-model">
                    {activeConfig?.model || '—'}
                  </span>
                </div>
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">Base URL</span>
                  <span
                    className="settings-page__kv-value settings-page__kv-value--mono"
                    data-testid="active-base-url"
                  >
                    {activeConfig?.base_url || '—'}
                  </span>
                </div>
              </div>
            ) : (
              <div className="settings-page__empty">尚未配置，保存一次配置后在此显示。</div>
            )}
          </div>

          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>可用提供商</h2>
            </div>
            {providers.length === 0 ? (
              <div className="settings-page__empty">暂无可用的提供商信息。</div>
            ) : (
              <div className="settings-page__provider-list" data-testid="provider-list">
                {providers.map((p) => {
                  const meta = parseProvider(p);
                  const isSaved = p.id === activeProviderId;
                  const isSelected = p.id === selectedProviderId;
                  const className = [
                    'settings-page__provider-item',
                    isSelected ? 'settings-page__provider-item--selected' : '',
                    isSaved ? 'settings-page__provider-item--saved' : '',
                  ].filter(Boolean).join(' ');
                  return (
                    <div
                      key={p.id}
                      role="button"
                      tabIndex={0}
                      data-provider-id={p.id}
                      className={className}
                      onClick={() => selectProvider(p.id)}
                      onKeyDown={(event) => handleProviderKeyDown(event, p.id)}
                    >
                      <div className="settings-page__provider-head">
                        <span className="settings-page__provider-name">{p.name}</span>
                        {isSaved ? (
                          <span className="settings-page__chip settings-page__chip--current">当前</span>
                        ) : null}
                      </div>
                      {meta.summary ? (
                        <div className="settings-page__provider-summary">{meta.summary}</div>
                      ) : null}
                      {meta.tags.length > 0 ? (
                        <div className="settings-page__provider-tags">
                          {meta.tags.map((tag) => (
                            <span key={tag} className="settings-page__chip settings-page__chip--tag">
                              {tag}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>配置说明</h2>
            </div>
            <ol className="settings-page__notes">
              {NOTES.map((text, index) => (
                <li key={text}>
                  <span className="settings-page__note-index">{index + 1}</span>
                  <span>{text}</span>
                </li>
              ))}
            </ol>
          </div>
        </aside>
      </div>
    </div>
  );
};

export default SettingsPage;
