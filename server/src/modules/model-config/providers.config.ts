export interface ProviderExtraField {
  key: string;
  label: string;
  required: boolean;
  type: 'string' | 'password';
}

export interface ProviderInfo {
  id: string;
  name: string;
  requiresApiKey: boolean;
  requiresBaseUrl: boolean;
  defaultBaseUrl?: string;
  extraFields: ProviderExtraField[];
  popularModels: string[];
}

export const PROVIDERS: ProviderInfo[] = [
  {
    id: 'openai',
    name: 'OpenAI',
    requiresApiKey: true,
    requiresBaseUrl: false,
    defaultBaseUrl: 'https://api.openai.com/v1',
    extraFields: [],
    popularModels: ['gpt-4o', 'gpt-4o-mini', 'gpt-4-turbo', 'gpt-3.5-turbo'],
  },
  {
    id: 'dify',
    name: 'Dify',
    requiresApiKey: true,
    requiresBaseUrl: true,
    extraFields: [],
    popularModels: [],
  },
  {
    id: 'doubao',
    name: '豆包 (火山引擎)',
    requiresApiKey: true,
    requiresBaseUrl: false,
    defaultBaseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    extraFields: [],
    popularModels: ['doubao-seed-1-8-251228', 'doubao-seed-1-6-251015'],
  },
  {
    id: 'glm',
    name: 'GLM (智谱AI)',
    requiresApiKey: true,
    requiresBaseUrl: false,
    defaultBaseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    extraFields: [],
    popularModels: ['glm-4-7-251222'],
  },
  {
    id: 'kimi',
    name: 'Kimi (月之暗面)',
    requiresApiKey: true,
    requiresBaseUrl: false,
    defaultBaseUrl: 'https://api.moonshot.cn/v1',
    extraFields: [],
    popularModels: ['kimi-k2-thinking-251104'],
  },
  {
    id: 'telechat',
    name: 'TeleChat (星辰)',
    requiresApiKey: false,
    requiresBaseUrl: true,
    defaultBaseUrl:
      'https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35',
    extraFields: [
      { key: 'appId', label: 'App ID', required: true, type: 'string' },
      { key: 'appKey', label: 'App Key', required: true, type: 'password' },
      { key: 'orderNum', label: 'Order Num', required: true, type: 'string' },
    ],
    popularModels: ['telechat-35b'],
  },
  {
    id: 'custom',
    name: '自定义 (OpenAI 兼容)',
    requiresApiKey: false,
    requiresBaseUrl: true,
    extraFields: [],
    popularModels: [],
  },
];

export const PROVIDER_MAP = new Map(PROVIDERS.map((p) => [p.id, p]));
