# ==================== Server Dockerfile ====================
# NestJS + Prisma 后端，多阶段构建减小镜像体积

# ---- Build Stage ----
FROM node:20-alpine AS builder

RUN corepack enable && corepack prepare pnpm@10.33.1 --activate

WORKDIR /app

# 安装依赖（利用缓存层）
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

# Prisma schema（生成 client 需要）
COPY prisma/ ./prisma/
RUN npx prisma generate

# 源码编译
COPY tsconfig.json tsconfig.build.json nest-cli.json ./
COPY src/ ./src/
RUN pnpm build

# ---- Production Stage ----
FROM node:20-alpine

RUN corepack enable && corepack prepare pnpm@10.33.1 --activate

WORKDIR /app

# 从 builder 复制编译产物和 prisma client
COPY --from=builder /app/dist ./dist
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/prisma ./prisma

# 生产环境需要 prisma client，无需源码
ENV NODE_ENV=production

EXPOSE 5000

# 启动命令
CMD ["node", "dist/main"]
