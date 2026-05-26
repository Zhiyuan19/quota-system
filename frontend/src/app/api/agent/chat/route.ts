/**
 * Agent Chat API Route — 代理本地 Qwen 模型的 chat completion 请求
 * 避免浏览器直接调用本地模型服务器的 CORS 问题
 */
import { NextResponse } from "next/server";

const LOCAL_MODEL_URL = `${process.env.NEXT_PUBLIC_LLM_URL || "http://172.16.56.85:8001"}/v1/chat/completions`;
const LOCAL_MODEL_NAME =
  process.env.NEXT_PUBLIC_LLM_MODEL_NAME || "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf";

export async function POST(request: Request) {
  try {
    const body = await request.json();

    const payload = {
      model: LOCAL_MODEL_NAME,
      messages: body.messages || [],
      temperature: body.temperature ?? 0.3,
      max_tokens: body.max_tokens ?? 4096,
      ...(body.tools ? { tools: body.tools } : {}),
      ...(body.tool_choice ? { tool_choice: body.tool_choice } : {}),
    };

    const response = await fetch(LOCAL_MODEL_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const errText = await response.text();
      return NextResponse.json(
        { error: `Model server error: ${errText}` },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
