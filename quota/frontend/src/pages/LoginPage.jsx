import React, { useState, useEffect } from 'react';
import { Form, Input, Button, Tabs, message, Alert, Space } from 'antd';
import { UserOutlined, LockOutlined, MailOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import api from '../api';

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

const LoginPage = () => {
  const [loading, setLoading] = useState(false);
  const [activeTab, setActiveTab] = useState('login');
  const [loginError, setLoginError] = useState('');
  const [registerError, setRegisterError] = useState('');
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [sending, setSending] = useState(false);
  const loginFormRef = React.useRef(null);
  const registerFormRef = React.useRef(null);
  const navigate = useNavigate();

  // If embedded in telechat iframe, redirect parent to login
  useEffect(() => {
    if (window.self !== window.top) {
      window.parent.postMessage({ type: "QUOTA_LOGOUT" }, "*");
    }
  }, []);

  // 邮箱验证功能开关探测(未启用则注册 Tab 隐藏邮箱/验证码控件)
  useEffect(() => {
    api.get('/auth/email-verify-enabled')
      .then(r => setEmailEnabled(!!r.data?.enabled))
      .catch(() => setEmailEnabled(false));
  }, []);

  // 发送验证码 60s 倒计时
  useEffect(() => {
    if (countdown <= 0) return undefined;
    const t = setTimeout(() => setCountdown(c => c - 1), 1000);
    return () => clearTimeout(t);
  }, [countdown]);

  const onLogin = async (values) => {
    setLoading(true);
    setLoginError('');
    try {
      const res = await api.post('/auth/login', values);
      localStorage.setItem('token', res.data.access_token);
      localStorage.setItem('user', JSON.stringify(res.data.user));
      message.success('登录成功');
      navigate('/agent');
    } catch (err) {
      let msg = '登录失败，请检查账号密码';
      if (!err.response) {
        msg = '无法连接服务器，请检查网络或稍后重试';
      } else {
        const detail = err.response.data?.detail;
        if (typeof detail === 'string' && detail.trim()) {
          msg = detail;
        } else if (Array.isArray(detail) && detail[0]?.msg) {
          msg = detail[0].msg;
        }
      }
      setLoginError(msg);
      message.error(msg);
      // 密码错误：保留用户名、清空密码并聚焦，方便直接重输
      loginFormRef.current?.setFieldsValue({ password: '' });
      setTimeout(() => {
        try {
          loginFormRef.current?.getFieldInstance?.('password')?.focus?.();
        } catch (e) { /* 聚焦失败不影响提示 */ }
      }, 50);
    } finally {
      setLoading(false);
    }
  };

  const onRegister = async (values) => {
    setLoading(true);
    setRegisterError('');
    try {
      const payload = { ...values };
      if (emailEnabled) {
        payload.email = (values.email || '').trim().toLowerCase();
        payload.code = (values.code || '').trim();
      }
      await api.post('/auth/register', payload);
      message.success('注册成功，请登录');
      // 注册成功后：清空注册表单、切回登录框、把新账号预填进登录表单
      registerFormRef.current?.resetFields();
      loginFormRef.current?.setFieldsValue({ username: values.username, password: '' });
      setActiveTab('login');
    } catch (err) {
      const detail = err.response?.data?.detail || '注册失败';
      setRegisterError(typeof detail === 'string' ? detail : '注册失败');
    } finally {
      setLoading(false);
    }
  };

  const onSendCode = async () => {
    const email = (registerFormRef.current?.getFieldValue('email') || '').trim().toLowerCase();
    if (!EMAIL_RE.test(email)) {
      setRegisterError('请先填写正确的公司邮箱');
      return;
    }
    setSending(true);
    setRegisterError('');
    try {
      await api.post('/auth/send-code', { email });
      message.success('验证码已发送，请查收邮箱（注意垃圾邮件）');
      setCountdown(60);
    } catch (err) {
      const detail = err.response?.data?.detail || '发送失败，请稍后重试';
      setRegisterError(typeof detail === 'string' ? detail : '发送失败，请稍后重试');
    } finally {
      setSending(false);
    }
  };

  return (
    <div style={{
      display: 'flex',
      minHeight: '100vh',
      width: '100%',
      background: '#f0f2f5',
    }}>
      {/* 左侧背景动效：网格平移、拓扑线数据流、雷达环呼吸、光晕漂移 */}
      <style>{`
        @keyframes quotaGridMove {
          from { transform: translate3d(0, 0, 0); }
          to   { transform: translate3d(-160px, -150px, 0); }
        }
        @keyframes quotaDash {
          from { stroke-dashoffset: 0; }
          to   { stroke-dashoffset: -260; }
        }
        @keyframes quotaRingPulse {
          0%, 100% { opacity: .35; transform: scale(1); }
          50%      { opacity: .8;  transform: scale(1.06); }
        }
        @keyframes quotaGlowFloat {
          0%, 100% { transform: translate(0, 0) scale(1); }
          50%      { transform: translate(28px, -22px) scale(1.08); }
        }
        @keyframes quotaWave {
          0%, 100% { transform: translateY(0); opacity: .5; }
          50%      { transform: translateY(-4px); opacity: .9; }
        }
        .quota-grid { animation: quotaGridMove 26s linear infinite; }
        .quota-dash {
          stroke-dasharray: 46 220;
          animation: quotaDash 7s linear infinite;
        }
        .quota-ring {
          transform-box: fill-box;
          transform-origin: center;
          animation: quotaRingPulse 5s ease-in-out infinite;
        }
        .quota-glow { animation: quotaGlowFloat 18s ease-in-out infinite; }
        .quota-wave { animation: quotaWave 6s ease-in-out infinite; }
        @media (prefers-reduced-motion: reduce) {
          .quota-grid, .quota-dash, .quota-ring, .quota-glow, .quota-wave { animation: none; }
        }
      `}</style>
      {/* 左侧品牌展示区 */}
      <div style={{
        flex: 1,
        background: 'linear-gradient(135deg, #0f172a 0%, #1e3a5f 50%, #0ea5e9 100%)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        position: 'relative',
        overflow: 'hidden',
        padding: 40,
      }}>
        {/* 背景 SVG */}
        <div style={{
          position: 'absolute',
          inset: 0,
          opacity: 0.6,
        }}>
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 900" width="100%" height="100%"
            preserveAspectRatio="xMidYMid slice" style={{ display: 'block' }}>
            <defs>
              <linearGradient id="bg-grad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#0f172a"/>
                <stop offset="50%" stop-color="#1e3a5f"/>
                <stop offset="100%" stop-color="#0ea5e9"/>
              </linearGradient>
              <radialGradient id="glow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.2"/>
                <stop offset="100%" stop-color="#38bdf8" stop-opacity="0"/>
              </radialGradient>
            </defs>
            <rect width="800" height="900" fill="url(#bg-grad)"/>
            <g className="quota-glow">
              <circle cx="250" cy="300" r="350" fill="url(#glow)"/>
              <circle cx="550" cy="600" r="300" fill="url(#glow)"/>
            </g>

            {/* 网格：画得比视口大一圈，平移时不会露边 */}
            <g className="quota-grid" stroke="#38bdf8" strokeOpacity="0.06" strokeWidth="1">
              {[-1,0,1,2,3,4,5,6].map(i => <line key={`h${i}`} x1="-200" y1={i*150} x2="1000" y2={i*150}/>)}
              {[-1,0,1,2,3,4,5,6].map(i => <line key={`v${i}`} x1={i*160} y1="-150" x2={i*160} y2="1050"/>)}
            </g>

            {/* 雷达波浪 */}
            <g transform="translate(400,380)" opacity="0.5">
              {[120,90,60,30].map((r,i) => (
                <circle key={r} className="quota-ring" cx="0" cy="0" r={r} fill="none" stroke="#38bdf8"
                  strokeOpacity={0.08+i*0.04} strokeWidth={i===3?1.5:1}
                  style={{ animationDelay: `${i * 0.6}s` }}/>
              ))}
              <g className="quota-wave" stroke="#38bdf8" strokeOpacity="0.25" strokeWidth="2" fill="none">
                <path d="M-70,-70 Q-35,-105 0,-70 Q35,-35 70,-70"/>
                <path d="M-50,-50 Q-25,-75 0,-50 Q25,-25 50,-50"/>
                <path d="M-30,-30 Q-15,-45 0,-30 Q15,-15 30,-30"/>
              </g>
              <circle cx="0" cy="0" r="3" fill="#38bdf8" opacity="0.7"/>
            </g>

            {/* 拓扑连线：底色淡线 + 上面一条流动的光 */}
            {[
              { d: 'M120,180 Q220,130 320,200', dur: 6 },
              { d: 'M320,200 Q420,160 520,230', dur: 7.5 },
              { d: 'M520,230 Q620,180 720,260', dur: 6.8 },
              { d: 'M200,450 Q350,400 500,470', dur: 8.2 },
              { d: 'M350,550 Q450,500 550,570', dur: 7.1 },
            ].map((ln, i) => (
              <g key={`ln${i}`}>
                <path d={ln.d} stroke="#38bdf8" strokeOpacity="0.1" strokeWidth="1.5" fill="none"/>
                <path className="quota-dash" d={ln.d} stroke="#7dd3fc" strokeOpacity="0.55"
                  strokeWidth="1.6" fill="none"
                  style={{ animationDuration: `${ln.dur}s`, animationDelay: `${i * 0.8}s` }}/>
                <circle r="2.6" fill="#bae6fd" opacity="0.85">
                  <animateMotion dur={`${ln.dur}s`} repeatCount="indefinite"
                    begin={`${i * 0.8}s`} path={ln.d}/>
                </circle>
              </g>
            ))}
            <g fill="#38bdf8" opacity="0.12">
              {[[120,180],[320,200],[520,230],[720,260],[200,450],[500,470],[350,550],[550,570]]
                .map(([x,y],i) => <circle key={i} cx={x} cy={y} r="3"/>)}
            </g>
          </svg>
        </div>

        {/* 左侧内容 */}
        <div style={{ position: 'relative', zIndex: 1, textAlign: 'center' }}>
          <div style={{
            width: 72, height: 72, borderRadius: 16,
            background: 'rgba(56,189,248,0.15)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            margin: '0 auto 14px',
            border: '1px solid rgba(56,189,248,0.2)',
          }}>
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="1.5">
              <path d="M9 3v2m6-2v2M5 5h14a2 2 0 012 2v3H3V7a2 2 0 012-2z"/>
              <path d="M3 12v5a2 2 0 002 2h14a2 2 0 002-2v-5"/>
              <path d="M12 12v4"/>
              <path d="M8 16h8"/>
            </svg>
          </div>
          <div style={{
            fontSize: 30,
            fontWeight: 800,
            letterSpacing: 5,
            paddingLeft: 5,           // 抵消字距在右侧留下的空位，保持视觉居中
            marginBottom: 8,
            lineHeight: 1.15,
            fontFamily: 'Inter, "Segoe UI", "Microsoft YaHei", system-ui, sans-serif',
            // 上亮下蓝的渐变，避免纯色大字显得扁
            background: 'linear-gradient(180deg, #f0f9ff 0%, #bae6fd 45%, #38bdf8 100%)',
            WebkitBackgroundClip: 'text',
            backgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
            color: 'transparent',
            filter: 'drop-shadow(0 2px 12px rgba(56,189,248,0.45))',
          }}>Quota</div>
          <h1 style={{
            color: '#fff', fontSize: 36, fontWeight: 700,
            margin: '0 0 8px', letterSpacing: 2,
          }}>通信工程概预算</h1>
          <p style={{
            color: '#94a3b8', fontSize: 18, margin: '0 0 4px',
            letterSpacing: 6,
          }}>定额匹配系统</p>
          <p style={{ color: '#38bdf8', fontSize: 13, opacity: 0.6, marginTop: 8 }}>
            基于 2017 版通信工程定额库
          </p>

          <div style={{
            marginTop: 48, display: 'flex', gap: 32, justifyContent: 'center',
          }}>
            {[
              { num: '2564+', label: '定额条目' },
              { num: '5册', label: '定额册数' },
              { num: '三级', label: '匹配策略' },
            ].map(item => (
              <div key={item.label} style={{ textAlign: 'center' }}>
                <div style={{ color: '#38bdf8', fontSize: 24, fontWeight: 700 }}>{item.num}</div>
                <div style={{ color: '#64748b', fontSize: 13, marginTop: 4 }}>{item.label}</div>
              </div>
            ))}
          </div>
        </div>
        {/* 版权信息 */}
        <div style={{
          position: 'absolute', bottom: 28, left: 0, right: 0,
          textAlign: 'center', zIndex: 1, pointerEvents: 'none',
        }}>
          <p style={{
            color: '#cbd5e1', fontSize: 13, margin: 0, opacity: 0.8,
            letterSpacing: 2, fontWeight: 500,
          }}>
            设计人：云数AI牛马工作组
          </p>
        </div>
      </div>

      {/* 右侧登录表单 */}
      <div style={{
        width: 440,
        minWidth: 440,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: '#f0f2f5',
        padding: 40,
        position: 'relative',
        overflow: 'hidden',
      }}>
        {/* 背景几何装饰 */}
        <div style={{ position: 'absolute', inset: 0, opacity: 0.8 }}>
          <svg width="100%" height="100%" viewBox="0 0 440 900"
            preserveAspectRatio="xMidYMid slice"
            xmlns="http://www.w3.org/2000/svg">
            <defs>
              <pattern id="dots" x="0" y="0" width="60" height="60" patternUnits="userSpaceOnUse">
                <circle cx="30" cy="30" r="1" fill="#0ea5e9" opacity="0.2"/>
              </pattern>
              <pattern id="grid" x="0" y="0" width="120" height="120" patternUnits="userSpaceOnUse">
                <line x1="0" y1="0" x2="120" y2="0" stroke="#0ea5e9" stroke-opacity="0.07" stroke-width="1"/>
                <line x1="0" y1="0" x2="0" y2="120" stroke="#0ea5e9" stroke-opacity="0.07" stroke-width="1"/>
              </pattern>
              <pattern id="slash" x="0" y="0" width="160" height="160" patternUnits="userSpaceOnUse">
                <line x1="0" y1="160" x2="160" y2="0" stroke="#6366f1" stroke-opacity="0.04" stroke-width="1"/>
              </pattern>
              <pattern id="hex" x="0" y="0" width="60" height="104" patternUnits="userSpaceOnUse">
                <path d="M30,0 L60,17 L60,52 L30,69 L0,52 L0,17 Z" fill="none" stroke="#0ea5e9" stroke-opacity="0.04" stroke-width="0.8"/>
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill="#edf0f5"/>
            <rect width="100%" height="100%" fill="url(#grid)"/>
            <rect width="100%" height="100%" fill="url(#slash)"/>
            <rect width="100%" height="100%" fill="url(#hex)"/>
            <rect width="100%" height="100%" fill="url(#dots)"/>
            {/* 装饰三角形 */}
            <polygon points="440,0 240,0 440,200" fill="#0ea5e9" opacity="0.06"/>
            <polygon points="0,900 200,900 0,700" fill="#6366f1" opacity="0.06"/>
            <polygon points="440,400 340,400 440,500" fill="#0ea5e9" opacity="0.04"/>
            <polygon points="0,200 100,200 0,300" fill="#6366f1" opacity="0.04"/>
            {/* 装饰弧线 */}
            <path d="M440,150 Q350,250 440,350" stroke="#0ea5e9" stroke-opacity="0.12" stroke-width="2" fill="none"/>
            <path d="M440,550 Q370,620 440,690" stroke="#0ea5e9" stroke-opacity="0.08" stroke-width="1.5" fill="none"/>
            <path d="M0,450 Q90,530 0,610" stroke="#6366f1" stroke-opacity="0.12" stroke-width="2" fill="none"/>
            <path d="M0,100 Q70,180 0,260" stroke="#6366f1" stroke-opacity="0.08" stroke-width="1.5" fill="none"/>
            {/* 顶部装饰线 */}
            <line x1="220" y1="0" x2="440" y2="0" stroke="#0ea5e9" stroke-opacity="0.15" stroke-width="2"/>
            <line x1="0" y1="900" x2="220" y2="900" stroke="#6366f1" stroke-opacity="0.15" stroke-width="2"/>
            {/* 散落装饰点 */}
            <circle cx="370" cy="70" r="2.5" fill="#0ea5e9" opacity="0.15"/>
            <circle cx="70" cy="830" r="2.5" fill="#6366f1" opacity="0.15"/>
            <circle cx="410" cy="300" r="1.5" fill="#0ea5e9" opacity="0.1"/>
            <circle cx="30" cy="600" r="1.5" fill="#6366f1" opacity="0.1"/>
            <circle cx="390" cy="750" r="2" fill="#0ea5e9" opacity="0.08"/>
            <circle cx="50" cy="150" r="2" fill="#6366f1" opacity="0.08"/>
          </svg>
        </div>
        {/* 右上光晕 */}
        <div style={{
          position: 'absolute', top: -120, right: -120,
          width: 400, height: 400, borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(56,189,248,0.15) 0%, transparent 70%)',
          pointerEvents: 'none',
        }} />
        {/* 左下光晕 */}
        <div style={{
          position: 'absolute', bottom: -120, left: -120,
          width: 400, height: 400, borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(99,102,241,0.12) 0%, transparent 70%)',
          pointerEvents: 'none',
        }} />
        {/* 表单卡片 */}
        <div style={{
          width: '100%', maxWidth: 360,
          position: 'relative', zIndex: 1,
        }}>
          <div style={{
            background: 'rgba(255,255,255,0.92)',
            backdropFilter: 'blur(16px)',
            borderRadius: 16,
            padding: '40px 32px',
            boxShadow: '0 4px 6px rgba(0,0,0,0.02), 0 12px 40px rgba(0,0,0,0.06)',
            border: '1px solid rgba(255,255,255,0.9)',
          }}>
            <div style={{ marginBottom: 28, textAlign: 'center' }}>
              <h2 style={{
                fontSize: 22, fontWeight: 600, color: '#0f172a',
                margin: '0 0 4px',
              }}>欢迎回来</h2>
              <p style={{ fontSize: 14, color: '#94a3b8', margin: 0 }}>
                请登录您的账号继续
              </p>
            </div>

            <Tabs
              centered
              activeKey={activeTab}
              onChange={setActiveTab}
              items={[
                {
                  key: 'login',
                  label: '登录',
                  children: (
                    <Form ref={loginFormRef} onFinish={onLogin} layout="vertical" size="large">
                      {loginError && (
                        <Alert
                          type="error"
                          showIcon
                          message={loginError}
                          style={{ marginBottom: 16, borderRadius: 8 }}
                        />
                      )}
                      <Form.Item name="username" rules={[{ required: true, message: '请输入用户名或邮箱' }]}>
                        <Input
                          prefix={<UserOutlined style={{ color: '#94a3b8' }} />}
                          placeholder="用户名 / 邮箱"
                          style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                        />
                      </Form.Item>
                      <Form.Item name="password" rules={[{ required: true, message: '请输入密码' }]}>
                        <Input.Password
                          prefix={<LockOutlined style={{ color: '#94a3b8' }} />}
                          placeholder="密码"
                          style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                        />
                      </Form.Item>
                      <Button
                        type="primary"
                        htmlType="submit"
                        block
                        loading={loading}
                        style={{
                          height: 44, borderRadius: 8, fontSize: 15,
                          background: 'linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%)',
                          border: 'none',
                          boxShadow: '0 4px 12px rgba(14,165,233,0.3)',
                        }}
                      >
                        登录
                      </Button>
                    </Form>
                  ),
                },
                {
                  key: 'register',
                  label: '注册',
                  children: (
                    <Form ref={registerFormRef} onFinish={onRegister} layout="vertical" size="large">
                      {registerError && (
                        <Alert
                          type="error"
                          showIcon
                          message={registerError}
                          style={{ marginBottom: 16, borderRadius: 8 }}
                        />
                      )}
                      <Form.Item name="username" rules={[{ required: true, message: '请输入用户名' }]}>
                        <Input
                          prefix={<UserOutlined style={{ color: '#94a3b8' }} />}
                          placeholder="用户名"
                          style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                        />
                      </Form.Item>
                      <Form.Item name="password" rules={[{ required: true, message: '请输入密码' }]}>
                        <Input.Password
                          prefix={<LockOutlined style={{ color: '#94a3b8' }} />}
                          placeholder="密码"
                          style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                        />
                      </Form.Item>
                      {emailEnabled && (
                        <>
                          <Form.Item
                            name="email"
                            rules={[
                              { required: true, message: '请输入公司邮箱' },
                              { pattern: /^[^@\s]+@chinaccs\.cn$/i, message: '仅支持 @chinaccs.cn 公司邮箱' },
                            ]}
                          >
                            <Input
                              prefix={<MailOutlined style={{ color: '#94a3b8' }} />}
                              placeholder="公司邮箱（@chinaccs.cn）"
                              style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                            />
                          </Form.Item>
                          <Form.Item
                            name="code"
                            rules={[{ required: true, message: '请输入邮箱验证码' }]}
                          >
                            <Space.Compact style={{ width: '100%' }}>
                              <Input
                                placeholder="邮箱验证码"
                                maxLength={6}
                                style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                              />
                              <Button
                                onClick={onSendCode}
                                loading={sending}
                                disabled={countdown > 0}
                                style={{ height: 44, borderRadius: 8, marginLeft: 8, minWidth: 120 }}
                              >
                                {countdown > 0 ? `${countdown}s` : '发送验证码'}
                              </Button>
                            </Space.Compact>
                          </Form.Item>
                        </>
                      )}
                      <Form.Item name="display_name">
                        <Input
                          placeholder="显示名称（可选）"
                          style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                        />
                      </Form.Item>
                      <Button
                        type="primary"
                        htmlType="submit"
                        block
                        loading={loading}
                        style={{
                          height: 44, borderRadius: 8, fontSize: 15,
                          background: 'linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%)',
                          border: 'none',
                          boxShadow: '0 4px 12px rgba(14,165,233,0.3)',
                        }}
                      >
                        注册
                      </Button>
                    </Form>
                  ),
                },
              ]}
            />
          </div>

          <div style={{
            marginTop: 16, textAlign: 'center',
          }}>
            <p style={{ fontSize: 12, color: '#94a3b8', opacity: 0.6, margin: 0 }}>
              通信工程概预算定额匹配系统 v1.0
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default LoginPage;
