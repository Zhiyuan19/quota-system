# 设计文档: quota 用户注册邮箱验证(方案 A)

- 日期: 2026-08-28
- 状态: 已与用户逐节确认(流程/接口 → 邮件与错误处理 → 数据模型与范围)
- 范围: 仅 quota 子项目

## 1. 背景与目标

quota 系统当前注册(POST /api/auth/register)仅校验用户名重复, 无邮箱概念(users 表无 email 列)。目标:

1. **域名限制**: 仅允许公司域名邮箱(默认 @chinaccs.cn, 可配置)注册
2. **邮箱真实性**: 6 位验证码邮件确认邮箱可用后方可完成注册
3. **登录互通**: 登录时输入用户名或邮箱任一均可登录
4. **存量兼容**: 存量用户(含 Telechat 联动自动建的用户)完全不受影响

## 2. 已确认的需求决策

| 决策点 | 结论 |
|---|---|
| 功能目的 | 域名限制 + 验证码确认邮箱真实(两者都要) |
| 邮件通道 | 公司邮箱服务器 SMTP(地址/账号经 .env 配置) |
| 验证方式 | 6 位验证码(非激活链接) |
| 存量用户 | 不动; 邮箱验证仅对新注册生效 |
| 域名白名单 | chinaccs.cn(.env 可配, 逗号分隔多个) |
| 用户名/邮箱互通 | 登录互通; 注册仍是用户名+邮箱双字段 |
| 存储方案 | 方案 A: 验证码存后端进程内存(单实例部署, 接受重启丢失; 多副本时再迁 Redis/表) |

## 3. 总体流程

### 注册流程(启用邮件验证时)

    注册 Tab 填 用户名/密码/显示名/公司邮箱
      -> 点发送验证码(按钮 60s 倒计时)
      -> 收到 6 位验证码邮件(10 分钟有效)
      -> 填入验证码点注册
      -> 后端校验通过 -> 建用户(带 email) -> 作废验证码
      -> 前端自动切回登录 Tab 并预填用户名(沿用现有交互)

### 登录互通

    输入含 @ 且域名命中白名单 -> 按 email 精确查询用户
    否则                      -> 按 username 查询
    -> 统一密码校验(bcrypt) -> 签发 JWT
    失败提示统一'用户名或密码错误'(不区分账号不存在/密码错)
## 4. 接口设计

### 新增 POST /api/auth/send-code

- 入参: { "email": "..." }
- 校验链: 域名白名单(400) -> 频控(429, 附剩余秒数) -> 生成 6 位码(secrets 模块)
- **先发信成功才写入内存存储**(避免提示已发送但邮件不来的状态错乱)
- 返回: { "ok": true, "expires_in": 600 }
- SMTP 失败返回 502, 统一文案'验证码邮件发送失败, 请稍后重试; 持续失败请联系管理员'
- **防邮箱枚举**: 不回显邮箱是否已注册, 已注册邮箱照发码, 注册提交时才报'邮箱已被使用'

### 修改 POST /api/auth/register

- 入参增加必填 email + code(仅当功能启用时)
- 校验: 域名白名单 -> 验证码存在/未过期/未作废 -> 哈希比对(失败 5 次作废) -> 用户名/邮箱双向唯一性 -> 建用户 + 删码(同请求内完成)
- SMTP_HOST 未配置(功能关闭)时: code/email 不强制, 行为与现状一致(向后兼容)

### 新增 GET /api/auth/email-verify-enabled

- 返回 { "enabled": bool }(即 SMTP_HOST 是否配置)
- 前端据此决定注册 Tab 是否渲染邮箱/验证码控件

### 修改 POST /api/auth/login

- username 字段兼收: 含 @ 且域名命中白名单 -> 按 email 查; 否则按 username 查

## 5. 数据模型变更

    users 表新增:
    email = Column(String(128), unique=True, nullable=True, index=True)

- nullable: 存量用户与 Telechat 联动用户无邮箱
- 迁移: 沿用 init_db() 启动时轻量迁移模式(检测缺列 -> ALTER TABLE ADD COLUMN + 唯一索引), 不引入 Alembic
- 唯一性空间: 新注册校验 (1) email 全局唯一 (2) username 不得等于任何已有 email (3) email 不得等于任何已有 username(为互通预留不撞名)
## 6. 内存验证码存储(app/services/email_verify.py)

    _store: dict[email, CodeEntry]
    CodeEntry: {code_hash(sha256), expires_at, failed_attempts, last_sent_at, hourly_timestamps}

- 有效期 10 分钟(CODE_TTL_SECONDS=600); 验证成功即删; 失败 5 次作废
- 频控: 同邮箱 60s 内 1 条(SEND_INTERVAL_SECONDS), 1 小时 5 条(SEND_HOURLY_LIMIT)
- 每次写入时顺带清理过期/超窗条目, 不启定时任务
- 单进程假设(单实例 compose 部署); 未来扩副本时仅替换本模块存储实现为 Redis/表, 接口不变

## 7. 邮件发送(app/services/mailer.py)

- 依赖: aiosmtplib(requirements.txt 唯一新增依赖) + 标准库 email.mime
- 异步原生, timeout=10s; start_tls(587) 与隐式 TLS(465) 按端口/配置启用, 25 明文默认
- HTML 模板: 主题'【通信工程概预算系统】您的邮箱验证码'; 验证码大字展示; 不夹带链接与图片(内网客户端兼容最稳)
- 发件人显示 SMTP_FROM(如 quota@chinaccs.cn)

## 8. 配置项(.env / config.py, 均带默认值)

    SMTP_HOST=                      # 空 = 功能关闭(注册回退为无验证码, 本地开发友好)
    SMTP_PORT=25
    SMTP_USER=
    SMTP_PASSWORD=
    SMTP_FROM=quota@chinaccs.cn
    SMTP_START_TLS=false
    EMAIL_DOMAIN_WHITELIST=chinaccs.cn
    CODE_TTL_SECONDS=600
    SEND_INTERVAL_SECONDS=60
    SEND_HOURLY_LIMIT=5

## 9. 前端改动(LoginPage.jsx)

- 注册 Tab: 公司邮箱输入框(失焦校验白名单后缀, 红字即时提示) + 发送验证码按钮(60s 倒计时, 期间禁用) + 验证码输入框
- 登录 Tab: placeholder 改'用户名 / 邮箱'
- 错误提示沿用现有表单内红色 Alert 风格
- 页面加载探测 email-verify-enabled: 未启用则完全隐藏邮箱/验证码控件, 注册请求不带 code

## 10. 错误处理与安全要点

| 场景 | 行为 |
|---|---|
| SMTP 超时/拒连(10s) | send-code 返回 502, 表单红色 Alert; 日志 ERROR |
| SMTP 认证失败 | 同上, 日志提示管理员检查配置; 不向用户暴露细节 |
| 域名不合规 | 400 '仅支持 @chinaccs.cn 公司邮箱注册' |
| 频控 | 429 + 剩余秒数 |
| 码错/过期/作废 | 400, 文案区分错误与已过期 |
| 唯一约束冲突 | 400 '用户名/邮箱已被使用' |
| 并发注册同码 | 建用户+删码单请求内完成, DB 唯一约束兜底 |
| 邮箱枚举 | send-code 不回显注册状态 |
| 验证码强度 | secrets 随机 6 位; 存 sha256 哈希不存明文 |

## 11. 测试策略

- **单元**(email_verify): 白名单校验; 码生成/过期/5 次作废; 两级频控; 哈希存取
- **单元**(login 互通): 用户名登录/邮箱登录; 带 @ 未知邮箱统一报错; 跨字段唯一性
- **集成**(API + TestClient): SMTP 未配置 400; 本地假 SMTP(debug 服务)全流程 发码->注册->邮箱登录; 注册后码不可复用
- **兼容**: SMTP_HOST 空时注册 Tab 无邮箱控件、老流程不变
- **手工**: 本地 18080 全流程; 公司 Exchange 真实收信
- 顺带补最小 backend/tests/ 基建(pytest), 仅覆盖本功能, 不扩散

## 12. 实施范围

- 后端 5 文件: services/email_verify.py(新), services/mailer.py(新), api/auth.py, models/__init__.py, init_db 轻量迁移处
- 前端 1 文件: pages/LoginPage.jsx(api.js 预计无需改, 实施时确认)
- 配置 3 处: requirements.txt(+aiosmtplib), config.py(新配置项), .env 示例/部署文档注释

## 13. 明确不做(YAGNI)

- 激活链接、未激活用户状态机、管理员邮箱管理界面
- 登录逻辑改动(互通查询除外)
- 存量用户邮箱补录/批量导入
- 多实例共享存储(留升级路径, 见第 6 节)
