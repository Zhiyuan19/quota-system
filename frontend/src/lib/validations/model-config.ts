import { z } from "zod";

const providerEnum = z.enum([
  "openai",
  "dify",
  "doubao",
  "glm",
  "kimi",
  "telechat",
  "ollama",
  "custom",
]);

export const modelConfigSchema = z
  .object({
    name: z
      .string()
      .min(1, "请输入配置名称")
      .max(50, "配置名称不能超过50个字符"),
    provider: providerEnum,
    model: z.string().optional().or(z.literal("")),
    baseUrl: z.string().url("请输入有效的 URL").optional().or(z.literal("")),
    apiKey: z.string().optional(),
    extra: z.record(z.string(), z.unknown()).optional(),
    isDefault: z.boolean().optional(),
  })
  .superRefine((data, ctx) => {
    // OpenAI/Dify/Doubao/GLM/Kimi 需要 apiKey
    if (
      (data.provider === "openai" ||
        data.provider === "dify" ||
        data.provider === "doubao" ||
        data.provider === "glm" ||
        data.provider === "kimi") &&
      !data.apiKey
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "请输入 API Key",
        path: ["apiKey"],
      });
    }

    // Dify/TeleChat/Ollama/Custom 需要 baseUrl
    if (
      (data.provider === "dify" ||
        data.provider === "telechat" ||
        data.provider === "ollama" ||
        data.provider === "custom") &&
      !data.baseUrl
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "请输入 API 端点",
        path: ["baseUrl"],
      });
    }

    // Dify 之外需要 model
    if (data.provider !== "dify" && !data.model) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "请输入模型名称",
        path: ["model"],
      });
    }

    // TeleChat 需要 extra 字段
    if (data.provider === "telechat") {
      const extra = data.extra as Record<string, string> | undefined;
      if (!extra?.appId) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "请输入 App ID",
          path: ["extra.appId"],
        });
      }
      if (!extra?.appKey) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "请输入 App Key",
          path: ["extra.appKey"],
        });
      }
      if (!extra?.orderNum) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "请输入 Order Num",
          path: ["extra.orderNum"],
        });
      }
    }
  });

export type ModelConfigFormData = z.infer<typeof modelConfigSchema>;
