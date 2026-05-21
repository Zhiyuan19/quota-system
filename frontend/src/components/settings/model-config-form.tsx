"use client";

import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  modelConfigSchema,
  type ModelConfigFormData,
} from "@/lib/validations/model-config";
import {
  useCreateModelConfig,
  useUpdateModelConfig,
} from "@/hooks/use-model-configs";
import type { ModelConfig, ProviderInfo } from "@/types/model-config";
import { toast } from "sonner";

interface ModelConfigFormProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  providers: ProviderInfo[];
  editingConfig: ModelConfig | null;
}

export function ModelConfigForm({
  open,
  onOpenChange,
  providers,
  editingConfig,
}: ModelConfigFormProps) {
  const createMutation = useCreateModelConfig();
  const updateMutation = useUpdateModelConfig();
  const isEditing = !!editingConfig;

  const {
    register,
    handleSubmit,
    watch,
    setValue,
    reset,
    formState: { errors },
  } = useForm<ModelConfigFormData>({
    resolver: zodResolver(modelConfigSchema),
    defaultValues: {
      name: "",
      provider: "telechat",
      model: "",
      baseUrl: "",
      apiKey: "",
      extra: {},
      isDefault: false,
    },
  });

  const selectedProvider = watch("provider");
  const providerInfo = providers.find((p) => p.id === selectedProvider);

  // Reset form when dialog opens/closes or editing config changes
  useEffect(() => {
    if (open) {
      if (editingConfig) {
        reset({
          name: editingConfig.name,
          provider: editingConfig.provider as ModelConfigFormData["provider"],
          model: editingConfig.model,
          baseUrl: editingConfig.baseUrl || "",
          apiKey: "", // Don't prefill for security
          extra: (editingConfig.extra as Record<string, unknown>) || {},
          isDefault: editingConfig.isDefault,
        });
      } else {
        reset({
          name: "",
          provider: "telechat",
          model: "",
          baseUrl: "",
          apiKey: "",
          extra: {},
          isDefault: false,
        });
      }
    }
  }, [open, editingConfig, reset]);

  // Auto-fill baseUrl when provider changes
  useEffect(() => {
    if (providerInfo?.defaultBaseUrl && !isEditing) {
      setValue("baseUrl", providerInfo.defaultBaseUrl);
    }
  }, [selectedProvider, providerInfo, setValue, isEditing]);

  const onSubmit = (data: ModelConfigFormData) => {
    const payload = {
      name: data.name,
      provider: data.provider,
      model: data.model || undefined,
      baseUrl: data.baseUrl || undefined,
      apiKey: data.apiKey || undefined,
      extra: Object.keys(data.extra || {}).length > 0 ? data.extra : undefined,
      isDefault: data.isDefault,
    };

    if (isEditing) {
      updateMutation.mutate(
        { id: editingConfig.id, data: payload },
        {
          onSuccess: () => {
            toast.success("配置已更新");
            onOpenChange(false);
          },
          onError: () => toast.error("更新失败"),
        }
      );
    } else {
      createMutation.mutate(payload, {
        onSuccess: () => {
          toast.success("配置已创建");
          onOpenChange(false);
        },
        onError: () => toast.error("创建失败"),
      });
    }
  };

  const isPending = createMutation.isPending || updateMutation.isPending;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{isEditing ? "编辑配置" : "添加模型配置"}</DialogTitle>
          <DialogDescription className="sr-only">
            {isEditing ? "修改模型配置信息" : "创建新的模型配置"}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          {/* Name */}
          <div className="space-y-2">
            <Label htmlFor="name">配置名称</Label>
            <Input
              id="name"
              placeholder="例如：我的 GPT-4"
              {...register("name")}
            />
            {errors.name && (
              <p className="text-sm text-destructive">{errors.name.message}</p>
            )}
          </div>

          {/* Provider */}
          <div className="space-y-2">
            <Label>Provider</Label>
            <Select
              value={selectedProvider}
              onValueChange={(v) =>
                setValue("provider", v as ModelConfigFormData["provider"])
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {providers.map((provider) => (
                  <SelectItem key={provider.id} value={provider.id}>
                    {provider.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Model */}
          <div className="space-y-2">
            <Label htmlFor="model">模型</Label>
            {providerInfo?.popularModels.length ? (
              <Select
                value={watch("model")}
                onValueChange={(v) => setValue("model", v)}
              >
                <SelectTrigger>
                  <SelectValue placeholder="选择模型" />
                </SelectTrigger>
                <SelectContent>
                  {providerInfo.popularModels.map((model) => (
                    <SelectItem key={model} value={model}>
                      {model}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input
                id="model"
                placeholder={
                  selectedProvider === "dify"
                    ? "可留空，默认 dify-chat"
                    : "输入模型名称"
                }
                {...register("model")}
              />
            )}
            {selectedProvider !== "dify" && (
              <p className="text-xs text-muted-foreground">非 Dify 必填</p>
            )}
            {errors.model && (
              <p className="text-sm text-destructive">{errors.model.message}</p>
            )}
          </div>

          {/* Base URL (conditional) */}
          {(providerInfo?.requiresBaseUrl || selectedProvider === "custom") && (
            <div className="space-y-2">
              <Label htmlFor="baseUrl">API 端点</Label>
              <Input
                id="baseUrl"
                placeholder={providerInfo?.defaultBaseUrl || "https://..."}
                {...register("baseUrl")}
              />
              {errors.baseUrl && (
                <p className="text-sm text-destructive">
                  {errors.baseUrl.message}
                </p>
              )}
            </div>
          )}

          {/* API Key (conditional) */}
          {providerInfo?.requiresApiKey && (
            <div className="space-y-2">
              <Label htmlFor="apiKey">API Key</Label>
              <Input
                id="apiKey"
                type="password"
                placeholder={isEditing ? "留空则不修改" : "sk-..."}
                {...register("apiKey")}
              />
              {errors.apiKey && (
                <p className="text-sm text-destructive">
                  {errors.apiKey.message}
                </p>
              )}
            </div>
          )}

          {/* Extra Fields (e.g., TeleChat) */}
          {providerInfo?.extraFields.map((field) => (
            <div key={field.key} className="space-y-2">
              <Label htmlFor={`extra.${field.key}`}>{field.label}</Label>
              <Input
                id={`extra.${field.key}`}
                type={field.type === "password" ? "password" : "text"}
                placeholder={isEditing ? "留空则不修改" : undefined}
                {...register(`extra.${field.key}` as `extra.${string}`)}
              />
            </div>
          ))}

          {/* Is Default */}
          <div className="flex items-center gap-2">
            <input
              type="checkbox"
              id="isDefault"
              className="h-4 w-4 rounded border-gray-300"
              {...register("isDefault")}
            />
            <Label htmlFor="isDefault" className="text-sm font-normal">
              设为默认配置
            </Label>
          </div>

          {/* Submit */}
          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {isEditing ? "保存" : "创建"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
