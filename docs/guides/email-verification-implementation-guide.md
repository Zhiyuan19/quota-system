# 邮箱验证码注册功能 —— 通用实现说明(团队复用蓝图)

> 适用范围: 任何 Web 系统的注册邮箱验证功能。本文以 quota 系统(Python/FastAPI + React)的实际生产实现为蓝本, 同时给出 Go + Vue 技术栈的关键参考片段。
> 生产出处: quota/backend/app/services/email_verify.py、mailer.py、api/auth.py(2026-08 上线)

## 1. 功能一句话

用户注册时必须提供白名单域名的公司邮箱, 并回填系统发出的 6 位数字验证码方可完成注册; 验证码限时、一次性、限频; 登录支持用户名或邮箱互通。

## 2. 总体流程

    注册页
      | 1. 输入 用户名/密码/公司邮箱
      | 2. 点[发送验证码] --> POST /send-code
      |      服务端: 域名校验 -> 频控 -> 生成码 -> 存哈希 -> 发邮件
      | 3. 用户收信, 回填 6 位码
      | 4. 提交注册 --> POST /register
      |      服务端: 域名校验 -> 唯一性 -> 验码(限时/限次/一次性) -> 建号 -> 删码
      v 5. 自动切回登录页并预填用户名
    登录页: 用户名 或 邮箱 任一均可登录(互通)

时序要点(状态一致性核心): 验证码先落存储、再发邮件; 发送失败立即回滚删除——保证提示已发送与邮件真的发出原子一致。

## 3. 安全设计(本蓝图的核心价值)

| # | 威胁 | 对策 | 参数建议 |
|---|------|------|----------|
| 1 | 验证码被长期囤积重放 | 令牌限时 | 10 分钟(600s) |
| 2 | 已用码被重放注册 | 一次性: 验证成功即删除 | - |
| 3 | 暴力枚举 6 位码 | 错误计数, 超限作废 | 5 次作废 |
| 4 | 邮件轰炸/接口滥用 | 两级频控 | 同邮箱 60s 重发间隔; 每小时 <=5 条 |
| 5 | 数据泄露波及验证码 | 存哈希不存明文 | SHA-256(码空间 10^6 且 10 分钟过期, 无需慢哈希) |
| 6 | 非公司人员注册 | 域名白名单精确匹配(防 a@chinaccs.cn.evil.com 子域伪造) | chinaccs.cn |
| 7 | 探测已注册邮箱 | 发码接口不回显注册状态 | - |
| 8 | 发码成功但邮件丢失 | 先落库后发信, 失败回滚 | - |
| 9 | 用户名/邮箱身份混淆 | 双向唯一: username 不得等于任何 email, 反之亦然 | - |
| 10 | 登录撞库 | 失败提示统一, 不区分账号不存在 | - |

唯一性的三层含义(实现时最容易漏):
1. 一次性——验证成功即删, 同码不可复用;
2. 同邮箱单活——存储以邮箱为 key, 重发覆盖旧码, 旧码立即失效;
3. 每邮箱独立——A 的码对 B 无效(按条目哈希比对)。

## 4. 接口契约(3 个)

### 4.1 GET /email-verify-enabled

    { "enabled": true }

前端据此决定是否渲染邮箱/验证码控件。功能开关 = SMTP_HOST 是否配置(未配即关闭, 注册回退旧流程, 向后兼容)。

### 4.2 POST /send-code

    请求: { "email": "user@chinaccs.cn" }
    成功 200: { "ok": true, "expires_in": 600 }
    400 仅支持公司邮箱(@chinaccs.cn)注册    # 域名不合法
    429 发送过于频繁, 请 {n} 秒后再试       # 频控
    502 验证码邮件发送失败, 请稍后重试       # SMTP 异常(不暴露内部细节)

### 4.3 POST /register(改造)

    请求(功能开启时 email/code 必填):
    { "username": "...", "password": "...", "display_name": "...",
      "email": "user@chinaccs.cn", "code": "385921" }
    200 用户对象 / 400 各类校验失败(域名/验证码/唯一性)

### 4.4 POST /login(互通改造)

    username 字段兼收: 含 @ 且域名命中白名单 -> 按 email 查; 否则按 username 查

## 5. 数据与存储

users 表加一列(唯一对库的改动):

    ALTER TABLE users ADD COLUMN email VARCHAR(128);
    CREATE UNIQUE INDEX ix_users_email ON users(email);   -- nullable: 存量用户为 NULL

迁移策略: 启动时检测缺列再执行(SQLite/PG 通用), 不强制引入迁移框架。

验证码存储(不进数据库, 单实例 vs 多实例见 7.1):

    { "email(normalized)": {
        "code_hash": str,      # sha256(码)
        "expires_at": float,   # unix 时间戳
        "failed": int,         # 错误次数
        "sent_at": float,      # 上次发送时间(60s 频控)
        "hourly": [ts, ...]    # 1 小时窗口内发送时间戳
    } }

邮箱入库前统一 normalize: strip + lower(大小写邮箱视为同一邮箱)。

## 6. 配置项(全部带默认值, 关键是功能开关)

    SMTP_HOST=smtp.chinaccs.cn     # 空 = 功能关闭
    SMTP_PORT=25                   # 25 明文 / 465 SSL / 587 STARTTLS
    SMTP_USER= / SMTP_PASSWORD= / SMTP_FROM=
    EMAIL_DOMAIN_WHITELIST=chinaccs.cn      # 逗号分隔多个
    CODE_TTL_SECONDS=600
    SEND_INTERVAL_SECONDS=60
    SEND_HOURLY_LIMIT=5
## 7. 实现要点

### 7.1 存储选型(先想清楚再写代码)

| 部署形态 | 方案 |
|---|---|
| 单实例(单容器/单进程) | 进程内存 dict——最简单, 重启丢码仅损失正在注册的请求 |
| 多副本/负载均衡 | Redis(EXPIRE 600s 天然对齐 TTL)或 DB 表; 接口签名不变, 只换存储实现 |

quota 落地: 单实例内存 dict, 升级路径已在接口层预留。

### 7.2 Python/FastAPI(quota 实际实现, 节选)

两段式 API 设计(避免同步回调里 await 的经典错误):

    # services/email_verify.py 核心
    def check_rate_limit(email) -> int:      # 返回剩余秒数, 0=可发(60s 间隔+hourly 窗口)
    def store_code(email) -> str:            # 生成+落哈希, 返回明文(仅供发信)
        code = ''.join(secrets.choice('0123456789') for _ in range(6))
        _store[e] = {'code_hash': sha256(code), 'expires_at': now+TTL, ...}
        return code
    def verify_code(email, code) -> None:    # 成功即删; 失败计数/过期/作废抛业务异常

    # api/auth.py send-code 时序
    remaining = check_rate_limit(email)
    if remaining > 0:
        raise HTTPException(429, f'发送过于频繁, 请 {remaining} 秒后再试')
    code = store_code(email)                 # 先落内存
    try:
        await mailer.send_verification_code(email, code)
    except Exception:
        _store.pop(email, None)              # 失败回滚!
        raise HTTPException(502, '验证码邮件发送失败, 请稍后重试; 持续失败请联系管理员')

### 7.3 Go(net/http + 标准库)参考片段

验证码服务(内存存储 + sync.Mutex; 生产多副本请换 redis SETNX+TTL):

    package auth

    import (
        "crypto/rand"
        "crypto/sha256"
        "encoding/hex"
        "errors"
        "fmt"
        "math/big"
        "strings"
        "sync"
        "time"
    )

    type codeEntry struct {
        codeHash  string
        expiresAt time.Time
        failed    int
        sentAt    time.Time
        hourly    []time.Time
    }

    var (
        store = map[string]*codeEntry{}
        mu    sync.Mutex
    )

    const (
        ttl         = 10 * time.Minute
        resendGap   = 60 * time.Second
        hourlyLimit = 5
        maxAttempts = 5
    )

    func normalize(email string) string { return strings.ToLower(strings.TrimSpace(email)) }

    func hashCode(code string) string {
        h := sha256.Sum256([]byte(code))
        return hex.EncodeToString(h[:])
    }

    // CheckRateLimit 返回剩余等待秒数(0=可发)
    func CheckRateLimit(email string) int {
        e := normalize(email)
        mu.Lock()
        defer mu.Unlock()
        now := time.Now()
        if ent, ok := store[e]; ok {
            if since := now.Sub(ent.sentAt); since < resendGap {
                return int((resendGap - since).Seconds()) + 1
            }
            live := 0
            for _, t := range ent.hourly {
                if now.Sub(t) < time.Hour {
                    live++
                }
            }
            if live >= hourlyLimit {
                return 3600
            }
        }
        return 0
    }

    // StoreCode 生成并存储, 返回明文码(仅供发送)
    func StoreCode(email string) (string, error) {
        e := normalize(email)
        n, err := rand.Int(rand.Reader, big.NewInt(1000000)) // crypto/rand, 非 math/rand
        if err != nil {
            return "", err
        }
        code := fmt.Sprintf("%06d", n.Int64())
        mu.Lock()
        defer mu.Unlock()
        old := store[e]
        ent := &codeEntry{codeHash: hashCode(code), expiresAt: time.Now().Add(ttl), sentAt: time.Now()}
        if old != nil {
            ent.hourly = append(old.hourly, time.Now())
        } else {
            ent.hourly = []time.Time{time.Now()}
        }
        store[e] = ent
        return code, nil
    }

    // VerifyCode 成功删除条目; 失败返回 error(调用方映射 400)
    func VerifyCode(email, code string) error {
        e := normalize(email)
        mu.Lock()
        defer mu.Unlock()
        ent, ok := store[e]
        if !ok {
            return errors.New("请先获取验证码")
        }
        now := time.Now()
        if now.After(ent.expiresAt) {
            delete(store, e)
            return errors.New("验证码已过期, 请重新发送")
        }
        if ent.codeHash != hashCode(strings.TrimSpace(code)) {
            ent.failed++
            if ent.failed >= maxAttempts {
                delete(store, e)
                return errors.New("错误次数过多, 验证码已作废, 请重新发送")
            }
            return errors.New("验证码错误")
        }
        delete(store, e) // 一次性
        return nil
    }

SMTP 发信(标准库 net/smtp, 25 明文; 587/465 建议改用 gomail/jordan-wright email 库):

    func SendVerificationCode(host string, port int, from, password, to, code string) error {
        subject := "=?UTF-8?B?" + base64.StdEncoding.EncodeToString(
            []byte("【系统名】您的邮箱验证码")) + "?="
        headers := map[string]string{
            "From": from, "To": to, "Subject": subject,
            "MIME-Version": "1.0",
            "Content-Type": `text/html; charset="utf-8"`,
        }
        var buf bytes.Buffer
        for k, v := range headers {
            fmt.Fprintf(&buf, "%s: %s\r\n", k, v)
        }
        buf.WriteString("\r\n" + renderCodeHTML(code))
        addr := fmt.Sprintf("%s:%d", host, port)
        auth := smtp.PlainAuth("", from, password, host)
        return smtp.SendMail(addr, auth, from, []string{to}, buf.Bytes())
    }
### 7.4 Vue 3(组合式 API)参考片段

    <script setup>
    import { ref, computed } from 'vue'
    import axios from 'axios'

    const email = ref('')
    const code = ref('')
    const countdown = ref(0)
    const sending = ref(false)
    const errMsg = ref('')

    const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
    const canSend = computed(() =>
      EMAIL_RE.test(email.value.trim()) && countdown.value === 0 && !sending.value)

    let timer = null
    async function sendCode() {
      sending.value = true
      errMsg.value = ''
      try {
        await axios.post('/api/auth/send-code',
          { email: email.value.trim().toLowerCase() })
        countdown.value = 60
        timer = setInterval(() => {
          if (--countdown.value <= 0) clearInterval(timer)
        }, 1000)
      } catch (e) {
        errMsg.value = e.response?.data?.detail || '发送失败，请稍后重试'
      } finally {
        sending.value = false
      }
    }

    async function register(form) {
      try {
        await axios.post('/api/auth/register', {
          ...form,
          email: email.value.trim().toLowerCase(),
          code: code.value.trim(),
        })
        // 成功: 跳登录页并预填用户名
      } catch (e) {
        errMsg.value = e.response?.data?.detail || '注册失败'
      }
    }
    </script>

    <template>
      <input v-model="email" placeholder="公司邮箱（@chinaccs.cn）" />
      <input v-model="code" maxlength="6" placeholder="邮箱验证码" />
      <button :disabled="!canSend" @click="sendCode">
        {{ countdown > 0 ? countdown + 's' : '发送验证码' }}
      </button>
      <p v-if="errMsg" class="error">{{ errMsg }}</p>
    </template>

前端交互三要点:
1. 倒计时期间按钮 disabled(防连点绕过频控产生 429 噪音);
2. 发送前本地先校验邮箱格式(省一次无效请求);
3. 错误展示在表单内(红条/红字), 不要只弹 toast——失败原因需要驻留可见。

### 7.5 SMTP 发送通用注意

- 异步框架下必须异步发送或丢线程池(Python: aiosmtplib; Go: goroutine 天然异步), 阻塞会拖垮整个服务;
- timeout 必设(10s), 否则 SMTP 对端挂起会堆积连接;
- 25 明文 / 587 STARTTLS / 465 隐式 TLS 三种模式按端口区分;
- 邮件正文纯排版 HTML, 不夹链接不嵌图片(企业邮箱客户端兼容性最稳);
- 密码含特殊字符时, .env 文件直接写无需引号; 命令行 -e 传入要加引号防 shell 解析。

## 8. 测试清单(实现后逐项勾选)

单元层:
- [ ] 域名校验: 合法/大小写/非法域名/无@/子域伪造
- [ ] 码生成: 6 位数字; 哈希落库非明文
- [ ] 过期: 拨快时钟后验码拒绝且条目被清
- [ ] 5 次作废: 第 5 次错误提示重新发送; 作废后正确码也无效
- [ ] 60s 间隔与每小时限额
- [ ] 一次性: 成功后同码复用失败

集成层:
- [ ] 功能关闭时: enabled=false, 注册不需要邮箱(向后兼容)
- [ ] send-code: 域名 400 / 频控 429 / SMTP 失败 502(且存储已回滚)
- [ ] 全流程: 发码 -> 注册 -> 邮箱登录 -> 用户名登录
- [ ] 唯一性: 邮箱重复注册拒绝; 用户名占用他人邮箱拒绝; 邮箱占用他人用户名拒绝
- [ ] 登录未知邮箱: 401 统一文案(不泄露字段)

手工验收:
- [ ] 真实 SMTP 收信(收件箱+垃圾箱都查)
- [ ] 倒计时按钮交互/表单内错误红条

## 9. 常见坑(实现者必读)

1. 同步回调里 await(Python/JS): 发送动作要从存储回调改为存储后由 async 端点显式 await——两段式 API 就是为此设计;
2. SQLite 的 ALTER TABLE 不支持 UNIQUE 约束: 用独立 CREATE UNIQUE INDEX;
3. .env 加载器的覆盖顺序: 多数加载器环境变量已存在则跳过, 但有的把空字符串当已设置——空值关功能可能被 .env 顶掉, 部署时从 .env 删行而非设空;
4. TestClient 不触发 lifespan: FastAPI 测试必须 with TestClient(app) 才会执行 startup 建表;
5. 测试数据串扰: 集成测试共享同一临时库, 用户名唯一断言要用随机后缀;
6. create_all 只建已 import 的模型: 迁移验证脚本先 import 全部模型再跑;
7. 验证码邮件别带激活链接: 链接方案要处理有效期/未激活登录拦截/客户端深链, 复杂度高且用码即达;
8. 存量用户: email 列必须 nullable, 老数据 NULL 不参与互通登录, 不需要数据迁移。

## 10. quota 系统落地记录(参考)

- 设计文档: docs/superpowers/specs/2026-08-28-email-verification-design.md
- 实施计划: docs/superpowers/plans/2026-08-28-email-verification.md
- 实现: quota/backend/app/services/{email_verify,mailer}.py, app/api/auth.py; 前端 LoginPage.jsx
- 测试: 22 项专项测试全通过(tests/test_email_verify.py, test_mailer.py, test_auth_email.py)
- 真实 SMTP 验证: smtp.chinaccs.cn:25 已通, 频控/域名拦截实测正确
