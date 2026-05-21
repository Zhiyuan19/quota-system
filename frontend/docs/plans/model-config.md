# Model Config 模块开发计划

## 目标

支持用户配置和切换多种 LLM 模型，每个用户可保存自己的 API 凭证，在聊天时选择使用哪个模型配置。

---

## 数据模型

### Schema 变更

```prisma
model ModelConfig {
  id         String   @id @default(uuid())
  userId     String
  provider   String   // openai | telechat | deepseek | ollama | custom
  name       String   // 用户自定义名称，如 "我的GPT-4"
  baseUrl    String?  // API 端点 (custom/ollama 必填)
  model      String   // 具体模型，如 gpt-4o, telechat-35b
  apiKey     String?  @db.Text  // 加密存储，OpenAI 兼容类必填
  extra      Json?    // Provider 特有参数
  isDefault  Boolean  @default(false)
  createdAt  DateTime @default(now())
  updatedAt  DateTime @updatedAt

  @@unique([userId, name])
  @@index([userId, isDefault])
  @@map("model_configs")
}
```

### Provider 类型与参数映射

| Provider | apiKey | baseUrl | extra |
|----------|--------|---------|-------|
| `openai` | ✅ 必填 | 可选 (默认 OpenAI 官方) | - |
| `deepseek` | ✅ 必填 | 可选 (默认 Deepseek 官方) | - |
| `telechat` | ❌ 不需要 | ✅ 必填 | `{ appId, appKey, orderNum }` |
| `ollama` | ❌ 不需要 | ✅ 必填 | - |
| `custom` | 可选 | ✅ 必填 | 自定义 headers 等 |

### TeleChat extra 结构

```typescript
interface TeleChatExtra {
  appId: string;      // X-APP-ID header
  appKey: string;     // 用于 HMAC 签名
  orderNum: string;   // Order-Num header
}
```

---

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/model-configs | 获取我的模型配置列表 |
| GET | /api/model-configs/:id | 获取配置详情 |
| POST | /api/model-configs | 创建模型配置 |
| PATCH | /api/model-configs/:id | 更新配置 |
| DELETE | /api/model-configs/:id | 删除配置 |
| POST | /api/model-configs/:id/default | 设为默认 |
| POST | /api/model-configs/:id/test | 测试连通性 |
| GET | /api/model-configs/providers | 获取支持的 provider 列表 |

---

## DTO 设计

### CreateModelConfigDto

```typescript
export class CreateModelConfigDto {
  @IsString()
  @MaxLength(50)
  name: string;

  @IsEnum(['openai', 'deepseek', 'telechat', 'ollama', 'custom'])
  provider: string;

  @IsString()
  model: string;

  @IsOptional()
  @IsUrl()
  baseUrl?: string;

  @IsOptional()
  @IsString()
  apiKey?: string;

  @IsOptional()
  @IsObject()
  extra?: Record<string, unknown>;

  @IsOptional()
  @IsBoolean()
  isDefault?: boolean;
}
```

### UpdateModelConfigDto

```typescript
export class UpdateModelConfigDto extends PartialType(CreateModelConfigDto) {}
```

### ModelConfigResponseDto

```typescript
export class ModelConfigResponseDto {
  id: string;
  name: string;
  provider: string;
  model: string;
  baseUrl: string | null;
  apiKey: string | null;      // 脱敏: "sk-****1234"
  extra: Record<string, unknown> | null;  // 敏感字段脱敏
  isDefault: boolean;
  createdAt: Date;
  updatedAt: Date;
}
```

### ProviderInfoDto

```typescript
export class ProviderInfoDto {
  id: string;           // openai | telechat | ...
  name: string;         // 显示名称
  requiresApiKey: boolean;
  requiresBaseUrl: boolean;
  defaultBaseUrl?: string;
  extraFields?: Array<{
    key: string;
    label: string;
    required: boolean;
    type: 'string' | 'password';
  }>;
  popularModels: string[];  // 推荐模型列表
}
```

---

## GET /api/model-configs/providers 响应示例

```json
[
  {
    "id": "openai",
    "name": "OpenAI",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://api.openai.com/v1",
    "extraFields": [],
    "popularModels": ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"]
  },
  {
    "id": "deepseek",
    "name": "Deepseek",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://api.deepseek.com/v1",
    "extraFields": [],
    "popularModels": ["deepseek-chat", "deepseek-reasoner"]
  },
  {
    "id": "telechat",
    "name": "TeleChat",
    "requiresApiKey": false,
    "requiresBaseUrl": true,
    "defaultBaseUrl": "https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35",
    "extraFields": [
      { "key": "appId", "label": "App ID", "required": true, "type": "string" },
      { "key": "appKey", "label": "App Key", "required": true, "type": "password" },
      { "key": "orderNum", "label": "Order Num", "required": true, "type": "string" }
    ],
    "popularModels": ["telechat-35b", "telechat-7b"]
  },
  {
    "id": "ollama",
    "name": "Ollama (本地)",
    "requiresApiKey": false,
    "requiresBaseUrl": true,
    "defaultBaseUrl": "http://localhost:11434/v1",
    "extraFields": [],
    "popularModels": ["llama3", "qwen2", "deepseek-r1"]
  },
  {
    "id": "custom",
    "name": "自定义 (OpenAI 兼容)",
    "requiresApiKey": false,
    "requiresBaseUrl": true,
    "extraFields": [],
    "popularModels": []
  }
]
```

---

## 安全设计

### 1. 加密存储

使用 AES-256-GCM 加密敏感字段：

```typescript
// src/common/utils/crypto.util.ts
import { createCipheriv, createDecipheriv, randomBytes } from 'crypto';

const ALGORITHM = 'aes-256-gcm';
const KEY = Buffer.from(process.env.ENCRYPTION_KEY, 'hex'); // 32 bytes

export function encrypt(plaintext: string): string {
  const iv = randomBytes(12);
  const cipher = createCipheriv(ALGORITHM, KEY, iv);
  const encrypted = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([iv, tag, encrypted]).toString('base64');
}

export function decrypt(ciphertext: string): string {
  const data = Buffer.from(ciphertext, 'base64');
  const iv = data.subarray(0, 12);
  const tag = data.subarray(12, 28);
  const encrypted = data.subarray(28);
  const decipher = createDecipheriv(ALGORITHM, KEY, iv);
  decipher.setAuthTag(tag);
  return decipher.update(encrypted) + decipher.final('utf8');
}
```

### 2. 加密字段

| 字段 | 处理方式 |
|------|----------|
| `apiKey` | 加密存储，响应时脱敏 `sk-****xxxx` |
| `extra.appKey` | 加密存储，响应时脱敏 |

### 3. 脱敏函数

```typescript
export function maskSecret(value: string, visibleChars = 4): string {
  if (!value || value.length <= visibleChars) return '****';
  return `****${value.slice(-visibleChars)}`;
}
```

### 4. 权限隔离

- 只能操作 `userId = currentUserId` 的配置
- Service 层所有方法都验证归属

---

## 架构改造

### LLMProvider 接口扩展

当前 Provider 是单例，改为支持动态创建：

```typescript
// llm.interface.ts 新增
export interface LLMProviderConfig {
  provider: string;
  baseUrl?: string;
  apiKey?: string;
  model?: string;
  extra?: Record<string, unknown>;
}

// llm-factory.service.ts 新增
@Injectable()
export class LLMFactory {
  constructor(
    private redisService: RedisService,
  ) {}

  create(config: LLMProviderConfig): LLMProvider {
    switch (config.provider) {
      case 'telechat':
        return new TeleChatProvider(config, this.redisService);
      case 'ollama':
      case 'openai':
      case 'deepseek':
      case 'custom':
      default:
        return new OpenAIProvider(config);
    }
  }
}
```

### Provider 改造

Provider 构造函数改为接收配置对象而非 ConfigService：

```typescript
// openai.provider.ts
export class OpenAIProvider implements LLMProvider {
  constructor(private config: LLMProviderConfig) {
    this.apiKey = config.apiKey;
    this.baseUrl = config.baseUrl || 'https://api.openai.com/v1';
    this.defaultModel = config.model || 'gpt-4o-mini';
  }
}

// telechat.provider.ts
export class TeleChatProvider implements LLMProvider {
  constructor(
    private config: LLMProviderConfig,
    private redisService: RedisService,
  ) {
    this.apiUrl = config.baseUrl;
    this.appId = config.extra?.appId as string;
    this.appKey = config.extra?.appKey as string;
    this.orderNum = config.extra?.orderNum as string;
    this.defaultModel = config.model || 'telechat-35b';
  }
}
```

### ChatService 改造

```typescript
// chat.service.ts
@Injectable()
export class ChatService {
  constructor(
    private llmFactory: LLMFactory,
    private modelConfigService: ModelConfigService,
    private prisma: PrismaService,
  ) {}

  async *sendMessage(userId: string, dto: SendMessageDto) {
    // 获取 LLM Provider (必须有配置)
    const provider = await this.resolveProvider(userId, dto.modelConfigId);
    
    // ... 其余逻辑不变，但用 provider 替代 this.llmProvider
  }

  private async resolveProvider(
    userId: string,
    modelConfigId?: string,
  ): Promise<LLMProvider> {
    if (modelConfigId) {
      const config = await this.modelConfigService.findById(userId, modelConfigId);
      return this.llmFactory.create(config);
    }

    // 未指定时使用用户默认配置
    const defaultConfig = await this.modelConfigService.findDefault(userId);
    if (!defaultConfig) {
      throw new BadRequestException('请先在设置中配置模型');
    }
    return this.llmFactory.create(defaultConfig);
  }
}
```

### SendMessageDto 扩展

```typescript
export class SendMessageDto {
  @IsString()
  @MinLength(1)
  content: string;

  @IsOptional()
  @IsUUID()
  conversationId?: string;

  @IsOptional()
  @IsUUID()
  expertId?: string;

  @IsOptional()
  @IsArray()
  @IsUrl({}, { each: true })
  images?: string[];

  @IsOptional()
  @IsUUID()
  modelConfigId?: string;  // 新增: 指定模型配置
}
```

---

## 文件清单

| 文件 | 说明 |
|------|------|
| `model-config/model-config.module.ts` | 模块配置 |
| `model-config/model-config.controller.ts` | 端点定义 |
| `model-config/model-config.service.ts` | 核心逻辑 |
| `model-config/dto/model-config.dto.ts` | DTO 定义 |
| `model-config/providers.config.ts` | Provider 元数据 |
| `common/utils/crypto.util.ts` | 加密工具 |
| `chat/llm/llm-factory.service.ts` | Provider 工厂 |

---

## 环境变量

```env
# 加密密钥 (32字节 hex)
ENCRYPTION_KEY=your-64-char-hex-string
```

---

## 实现步骤

### Phase 1: 基础 CRUD

1. [x] 数据库迁移: 创建 `model_configs` 表
2. [x] 实现 `CryptoUtil` 加解密工具
3. [x] 实现 `ModelConfigService` CRUD
4. [x] 实现 `ModelConfigController` 端点
5. [x] 实现 `/providers` 端点返回 provider 元数据
6. [x] 补充单元测试

### Phase 2: LLM 集成

7. [x] 重构 `OpenAIProvider` 支持配置对象构造
8. [x] 重构 `TeleChatProvider` 支持配置对象构造
9. [x] 实现 `LLMFactory` 工厂服务
10. [x] 改造 `ChatService.sendMessage` 支持 `modelConfigId`
11. [x] 实现 `/test` 连通性测试端点
12. [x] 补充集成测试

### Phase 3: 优化

13. [x] 添加配置数量限制 (如每用户最多 10 个)
14. [ ] 添加使用统计 (可选)

---

## 单元测试

### model-config.service.spec.ts

```typescript
describe('ModelConfigService', () => {
  describe('create', () => {
    it('should create config with encrypted apiKey');
    it('should create telechat config with encrypted extra.appKey');
    it('should set isDefault=true and unset others');
    it('should reject duplicate name for same user');
    it('should validate required fields per provider');
  });

  describe('findAll', () => {
    it('should return only own configs');
    it('should mask apiKey in response');
    it('should mask extra.appKey in response');
  });

  describe('findById', () => {
    it('should return own config');
    it('should throw ForbiddenException for other user config');
  });

  describe('update', () => {
    it('should update and re-encrypt apiKey if changed');
    it('should not change apiKey if not provided');
  });

  describe('delete', () => {
    it('should delete own config');
    it('should throw ForbiddenException for other user config');
  });

  describe('setDefault', () => {
    it('should set config as default');
    it('should unset previous default');
  });

  describe('testConnection', () => {
    it('should return success for valid openai config');
    it('should return success for valid telechat config');
    it('should return error for invalid credentials');
  });
});
```

---

## 验收标准

- [ ] 用户可创建/编辑/删除模型配置
- [ ] 支持 OpenAI、Deepseek、TeleChat、Ollama、自定义 provider
- [ ] API Key 等敏感信息加密存储
- [ ] 响应中敏感信息脱敏显示
- [ ] 可设置默认配置
- [ ] 连通性测试功能正常
- [ ] 聊天时可指定 modelConfigId
- [ ] 未指定时使用用户默认配置，无配置则报错提示
- [ ] 单元测试覆盖率 > 80%
