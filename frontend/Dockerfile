# ==================== Frontend Dockerfile ====================
# Next.js 14 SSR 模式，多阶段构建

# ---- Build Stage ----
FROM node:20-alpine AS builder

RUN corepack enable && corepack prepare pnpm@10.33.1 --activate

WORKDIR /app

# 安装依赖
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

# 源码
COPY . .

# ── NEXT_PUBLIC_* 环境变量 ──
# 编辑 .env.production 文件，Next.js 编译时会自动读取。
# 如需构建时覆盖，用 --build-arg 并配合修改 CMD 加入 export。
RUN pnpm build

# ---- Production Stage ----
FROM node:20-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production

# Next.js standalone 模式需要的最小文件集
COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

EXPOSE 3000

ENV PORT=3000
ENV HOSTNAME=0.0.0.0

CMD ["node", "server.js"]
