.PHONY: build build-frontend build-server clean

# 默认：构建完整项目
build: build-frontend build-server
	@echo "✅ Build complete: telechat-server"

# 构建前端（静态导出）
build-frontend:
	cd frontend && pnpm install && pnpm build
	rm -rf server/public
	cp -r frontend/out server/public
	@echo "✅ Frontend built and copied to server/public"

# 构建 Go 服务端（单二进制文件，内嵌前端）
build-server:
	cd server && go build -o ../telechat-server .
	@echo "✅ Server built: telechat-server"

# 清理构建产物
clean:
	rm -rf server/public frontend/out telechat-server
	@echo "✅ Cleaned"
