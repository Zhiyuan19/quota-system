# TeleChat Server

一个基于 NestJS + Prisma 的后端服务，提供用户、角色权限、专家、会话、模型配置与聊天等能力。默认全局 API 前缀为 `/api`。

## 技术栈

- NestJS
- Prisma + MySQL
- Redis
- MinIO（对象存储）
- JWT 认证

## 快速开始

1) 安装依赖

```bash
pnpm install
```

2) 配置环境变量

```bash
cp .env.example .env.development
```

按需修改 `.env.development` 中的配置（数据库、Redis、MinIO、LLM 等）。开发环境默认使用 `NODE_ENV=development`，会加载 `.env.development`。

3) 初始化数据库并生成客户端

```bash
pnpm prisma generate
pnpm prisma migrate dev
```

4) 初始化数据（种子数据）

```bash
pnpm prisma db seed
```

5) 启动服务

```bash
pnpm start:dev
```

服务启动后会监听 `PORT`（默认 5005）。

## 初始化数据说明

`prisma/seed.ts` 会创建基础数据：

- 角色与权限
- 系统内置专家
- 默认用户与角色关联

默认账号（仅用于本地开发，请及时修改密码）：

- 管理员：`admin` / `admin123`
- 普通用户：`user` / `user123`

## 环境变量

以下为常用配置（完整示例见 `.env.example`）：

- `DATABASE_URL`：MySQL 连接串
- `JWT_SECRET` / `JWT_REFRESH_SECRET`
- `REDIS_HOST` / `REDIS_PORT`
- `MINIO_ENDPOINT` / `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY`
- `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_API_BASE_URL` / `LLM_MODEL`
- `TELECHAT_*`：当 `LLM_PROVIDER=telechat` 时使用

## 常用命令

```bash
pnpm start          # 开发环境启动
pnpm start:dev      # 监听模式
pnpm start:prod     # 生产模式
pnpm test           # 单元测试
pnpm prisma studio  # Prisma 数据可视化
```

## 生产部署提示

- 使用 `pnpm prisma migrate deploy` 应用迁移
- 配置生产环境的 `.env.production`
- 修改默认账号密码或禁用默认账号

## Docker 构建

```bash
docker build -f Dockerfile -t 172.16.52.17:8088/gpdi/telechat-server:v1.0.1 .
```

### 运行

```bash
docker run -d \
  --name telechat-server \
  -p 5000:5000 \
  --env-file .env.production \
  telechat-server
```

运行时通过 `--env-file` 传入 `.env.production` 环境变量（参考 `.env.example`）。
