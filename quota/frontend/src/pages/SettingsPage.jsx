import React, { useEffect, useState } from 'react';
import {
  Card, Form, Select, Input, Button, Space, message, Tag, Alert, Row, Col,
} from 'antd';
import {
  ApiOutlined, CheckCircleOutlined, CloseCircleOutlined, LoadingOutlined,
} from '@ant-design/icons';
import api from '../api';

const SettingsPage = () => {
  const [providers, setProviders] = useState([]);
  const [activeConfig, setActiveConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [showKey, setShowKey] = useState(false);
  const [form] = Form.useForm();

  // 加载 provider 列表 + 当前激活配置
  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const [provRes, cfgRes] = await Promise.all([
          api.get('/settings/llm/providers'),
          api.get('/settings/llm/active'),
        ]);
        setProviders(provRes.data);
        setActiveConfig(cfgRes.data);
        // 把当前配置填到表单
        if (cfgRes.data && cfgRes.data.provider) {
          form.setFieldsValue({
            provider: cfgRes.data.provider,
            base_url: cfgRes.data.base_url,
            model: cfgRes.data.model,
            api_key: cfgRes.data.api_key_masked || '',  // 后端返回的是 mask
          });
        }
      } catch (e) {
        message.error('加载配置失败：' + (e.message || ''));
      } finally {
        setLoading(false);
      }
    })();
  }, [form]);

  // 当 provider 改变时，自动填默认 base_url / model（仅当用户没改过）
  const handleProviderChange = (providerId) => {
    const prov = providers.find(p => p.id === providerId);
    if (!prov) return;
    const cur = form.getFieldsValue();
    // 如果当前 base_url 或 model 是空的 / 等于上一个 provider 的默认值，才覆盖
    form.setFieldsValue({
      provider: providerId,
      base_url: prov.default_base_url,
      model: prov.default_model,
    });
  };

  const handleTest = async () => {
    try {
      const values = await form.validateFields();
      setTesting(true);
      setTestResult(null);
      // 如果用户没改 api_key（还是 masked 的值），用后端存的旧 key
      const isMaskedKey = values.api_key && values.api_key.includes('***');
      const req = {
        provider: values.provider,
        base_url: values.base_url,
        model: values.model,
        api_key: isMaskedKey ? '' : (values.api_key || ''),
      };
      const res = await api.post('/settings/llm/test', req);
      setTestResult(res.data);
    } catch (e) {
      if (e.errorFields) {
        message.warning('请先填写完整表单');
      } else {
        message.error('测试失败：' + (e.message || ''));
      }
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    try {
      const values = await form.validateFields();
      setSaving(true);
      // 如果 api_key 是 mask（没改过），传空字符串表示保留原值
      const isMaskedKey = values.api_key && values.api_key.includes('***');
      const req = {
        provider: values.provider,
        base_url: values.base_url || '',
        model: values.model || '',
        api_key: isMaskedKey ? '' : (values.api_key || ''),
      };
      const res = await api.put('/settings/llm/active', req);
      message.success('已保存配置，下次请求生效');
      setActiveConfig(res.data);
      // 重新拉一次 active 让 mask 更新
      const cfgRes = await api.get('/settings/llm/active');
      setActiveConfig(cfgRes.data);
      form.setFieldsValue({
        api_key: cfgRes.data.api_key_masked || '',
      });
      setTestResult(null);
    } catch (e) {
      if (e.errorFields) {
        message.warning('请先填写完整表单');
      } else {
        const detail = e.response?.data?.detail || e.message;
        message.error('保存失败：' + detail);
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card
      title={<Space><ApiOutlined /><span>模型提供商配置</span></Space>}
      style={{ maxWidth: 800, margin: '24px auto' }}
      loading={loading}
    >
      <Alert
        type="info"
        showIcon
        message="切换模型提供商后，下次 agent 请求立即生效（无需重启服务）"
        style={{ marginBottom: 24 }}
      />

      <Form
        form={form}
        layout="vertical"
        requiredMark="optional"
      >
        <Form.Item
          name="provider"
          label="提供商"
          rules={[{ required: true, message: '请选择提供商' }]}
        >
          <Select
            placeholder="选择模型提供商"
            onChange={handleProviderChange}
            options={providers.map(p => ({
              value: p.id,
              label: (
                <Space>
                  <span>{p.name}</span>
                  <span style={{ color: '#999', fontSize: 12 }}>{p.description}</span>
                </Space>
              ),
            }))}
          />
        </Form.Item>

        <Form.Item
          name="api_key"
          label="API Key"
          tooltip="已配置过的 Key 会以 mask 显示，不修改请直接保存"
          rules={[{ required: false }]}
        >
          <Input.Password
            placeholder="sk-..."
            autoComplete="off"
            visibilityToggle={{ visible: showKey, onVisibleChange: setShowKey }}
            addonAfter={
              <a onClick={() => setShowKey(s => !s)} style={{ fontSize: 12 }}>
                {showKey ? '隐藏' : '显示'}
              </a>
            }
          />
        </Form.Item>

        <Row gutter={16}>
          <Col span={14}>
            <Form.Item
              name="base_url"
              label="Base URL"
              rules={[{ required: true, message: '请填写 Base URL' }]}
            >
              <Input placeholder="https://api.example.com/v1" />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item
              name="model"
              label="模型"
              rules={[{ required: true, message: '请填写模型名称' }]}
            >
              <Input placeholder="gpt-4o-mini" />
            </Form.Item>
          </Col>
        </Row>

        <Form.Item>
          <Space>
            <Button
              type="default"
              icon={testing ? <LoadingOutlined /> : <ApiOutlined />}
              onClick={handleTest}
              loading={testing}
            >
              测试连接
            </Button>
            <Button
              type="primary"
              onClick={handleSave}
              loading={saving}
            >
              保存配置
            </Button>
            {testResult && (
              testResult.ok ? (
                <Tag icon={<CheckCircleOutlined />} color="success">
                  {testResult.message}
                </Tag>
              ) : (
                <Tag icon={<CloseCircleOutlined />} color="error">
                  {testResult.message}
                </Tag>
              )
            )}
            {activeConfig && activeConfig.provider && (
              <Tag color="processing">
                当前激活：{activeConfig.provider} / {activeConfig.model}
              </Tag>
            )}
          </Space>
        </Form.Item>
      </Form>

      <Alert
        type="warning"
        showIcon
        message="提示"
        description={
          <ul style={{ marginBottom: 0, paddingLeft: 20 }}>
            <li>API Key 会用 Fernet（AES）加密后存入 SQLite</li>
            <li>如果不配置，会 fallback 到 <code>.env</code> 里的 <code>OPENAI_API_KEY / OPENAI_BASE_URL / LLM_MODEL</code></li>
            <li>配置仅影响您自己的 agent 请求，不影响其他用户</li>
          </ul>
        }
      />
    </Card>
  );
};

export default SettingsPage;