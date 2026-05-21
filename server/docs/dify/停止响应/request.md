停止响应
仅支持流式模式。

Path
task_id (string) 任务 ID，可在流式返回 Chunk 中获取
Request Body
user (string) Required 用户标识，用于定义终端用户的身份，必须和发送消息接口传入 user 保持一致。API 无法访问 WebApp 创建的会话。

请求示例：

curl -X POST 'http://172.16.56.70/v1/chat-messages/:task_id/stop' \
-H 'Authorization: Bearer {api_key}' \
-H 'Content-Type: application/json' \
--data-raw '{
  "user": "abc-123"
}'
