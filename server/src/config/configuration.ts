/**
 * 根据 NODE_ENV 返回环境变量文件加载顺序
 * 优先级: .env.{NODE_ENV}.local > .env.{NODE_ENV} > .env.local > .env
 */
export function getEnvFilePaths(): string[] {
  const env = process.env.NODE_ENV || 'development';
  return [`.env.${env}.local`, `.env.${env}`, '.env.local', '.env'];
}

export default () => ({
  port: parseInt(process.env.PORT, 10) || 5000,

  database: {
    url: process.env.DATABASE_URL,
  },

  jwt: {
    secret: process.env.JWT_SECRET,
    expiresIn: process.env.JWT_EXPIRES_IN || '15m',
    refreshSecret: process.env.JWT_REFRESH_SECRET,
    refreshExpiresIn: process.env.JWT_REFRESH_EXPIRES_IN || '7d',
  },

  redis: {
    host: process.env.REDIS_HOST || 'localhost',
    port: parseInt(process.env.REDIS_PORT, 10) || 6379,
    password: process.env.REDIS_PASSWORD || undefined,
  },

  minio: {
    endpoint: process.env.MINIO_ENDPOINT || 'localhost',
    port: parseInt(process.env.MINIO_PORT, 10) || 9000,
    accessKey: process.env.MINIO_ACCESS_KEY,
    secretKey: process.env.MINIO_SECRET_KEY,
    bucket: process.env.MINIO_BUCKET || 'telechat',
    useSSL: process.env.MINIO_USE_SSL === 'true',
  },

  llm: {
    provider: process.env.LLM_PROVIDER || 'openai',
    apiKey: process.env.LLM_API_KEY,
    baseUrl: process.env.LLM_API_BASE_URL || 'https://api.openai.com/v1',
    model: process.env.LLM_MODEL || 'gpt-4o',
  },

  telechat: {
    apiUrl:
      process.env.TELECHAT_API_URL ||
      'https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35',
    appId: process.env.TELECHAT_APP_ID,
    appKey: process.env.TELECHAT_APP_KEY,
    orderNum: process.env.TELECHAT_ORDER_NUM,
    model: process.env.TELECHAT_MODEL || 'telechat-35b',
    authExpiration: parseInt(process.env.TELECHAT_AUTH_EXPIRATION, 10) || 43200,
    authBuffer: parseInt(process.env.TELECHAT_AUTH_BUFFER, 10) || 600,
  },
  dify: {
    baseUrl: process.env.DIFY_BASE_URL || 'http://172.16.56.70',
    datasetToken: process.env.DIFY_DATASET_TOKEN,
    chatApiKey: process.env.DIFY_CHAT_API_KEY,
    /**
     * 某些内网环境可能是自签名证书；如需跳过证书校验，设置为 true
     * 建议仅在受信任内网/测试环境使用
     */
    insecureTLS: process.env.DIFY_INSECURE_TLS === 'true',
  },

  searchEngine: {
    baseUrl: process.env.SEARCH_ENGINE_URL || 'http://172.16.52.11:8881',
  },
});
