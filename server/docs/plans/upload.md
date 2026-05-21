# Upload 模块开发计划

## 目标

实现文件上传功能，支持图片和文档，存储到 MinIO。

## API 端点

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | /api/upload/image | 上传图片 | 是 |
| POST | /api/upload/file | 上传文件 | 是 |
| GET | /api/upload/:key | 获取文件访问 URL | 是 |

## 实现思路

### 上传流程

```
1. 接收 multipart/form-data 文件
2. 校验文件类型和大小
3. 生成唯一文件名 (UUID + 扩展名)
4. 上传到 MinIO
5. 返回 file key 和预签名 URL
```

### 文件限制

| 类型 | 允许格式 | 最大大小 |
|------|----------|----------|
| 图片 | jpg, png, gif, webp | 10MB |
| 文件 | pdf, doc, docx, txt, md | 20MB |

### 访问控制

- 文件存储为私有
- 通过预签名 URL 访问 (有效期 1 小时)
- URL 过期后需重新获取

### MinIO 配置

```
Bucket: telechat
Region: us-east-1 (MinIO 默认)
Path Style: true (MinIO 需要)
```

## 依赖

- @aws-sdk/client-s3
- @aws-sdk/s3-request-presigner
- @nestjs/platform-express (Multer)

## 文件清单

| 文件 | 说明 |
|------|------|
| upload.controller.ts | 上传端点 |
| upload.service.ts | MinIO 操作 |
| upload.module.ts | 模块配置 |
| dto/upload.dto.ts | 响应 DTO |

## 实现步骤

1. [ ] 安装 Multer 依赖
2. [ ] 配置文件大小限制
3. [ ] UploadService 完善 uploadFile (已有基础)
4. [ ] UploadService 实现文件类型校验
5. [ ] UploadController 实现图片上传端点
6. [ ] UploadController 实现文件上传端点
7. [ ] UploadController 实现获取 URL 端点
8. [ ] 编写单元测试

## 单元测试

### upload.service.spec.ts

```typescript
describe('UploadService', () => {
  describe('uploadFile', () => {
    it('should upload file to MinIO');
    it('should generate unique key');
    it('should set correct content type');
  });

  describe('getSignedUrl', () => {
    it('should return presigned URL');
    it('should respect expiration time');
  });

  describe('validateImage', () => {
    it('should accept valid image types');
    it('should reject invalid types');
    it('should reject oversized files');
  });

  describe('validateFile', () => {
    it('should accept valid file types');
    it('should reject invalid types');
    it('should reject oversized files');
  });
});
```

### upload.controller.spec.ts

```typescript
describe('UploadController', () => {
  describe('uploadImage', () => {
    it('should return file key and URL');
    it('should reject non-image file');
  });

  describe('uploadFile', () => {
    it('should return file key and URL');
    it('should reject unsupported file type');
  });

  describe('getUrl', () => {
    it('should return presigned URL');
  });
});
```

## 验收标准

- [ ] 能上传图片并获取访问 URL
- [ ] 能上传文档并获取访问 URL
- [ ] 文件类型校验生效
- [ ] 文件大小限制生效
- [ ] 预签名 URL 可正常访问文件
- [ ] 单元测试覆盖率 > 80%

## 与 Chat 模块集成

上传的图片 URL 传递给 Chat 模块：

```typescript
// Chat 请求
{
  "content": "描述这张图片",
  "images": ["https://minio.../abc.jpg"]
}
```

Chat 模块将图片 URL 传给多模态 LLM。
