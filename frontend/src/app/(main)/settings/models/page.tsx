"use client";

import { useState } from "react";
import { Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useModelConfigs, useProviders } from "@/hooks/use-model-configs";
import { ModelConfigCard } from "@/components/settings/model-config-card";
import { ModelConfigForm } from "@/components/settings/model-config-form";
import type { ModelConfig } from "@/types/model-config";

export default function ModelsPage() {
  const { data: configs, isLoading: configsLoading } = useModelConfigs();
  const { data: providers, isLoading: providersLoading } = useProviders();
  const [formOpen, setFormOpen] = useState(false);
  const [editingConfig, setEditingConfig] = useState<ModelConfig | null>(null);

  const handleEdit = (config: ModelConfig) => {
    setEditingConfig(config);
    setFormOpen(true);
  };

  const handleCreate = () => {
    setEditingConfig(null);
    setFormOpen(true);
  };

  const handleClose = () => {
    setFormOpen(false);
    setEditingConfig(null);
  };

  const isLoading = configsLoading || providersLoading;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold">模型配置</h2>
          <p className="text-sm text-muted-foreground">
            配置你的 LLM API，在聊天时选择使用
          </p>
        </div>
        <Button onClick={handleCreate}>
          <Plus className="mr-2 h-4 w-4" />
          添加配置
        </Button>
      </div>

      {isLoading ? (
        <div className="flex h-32 items-center justify-center text-muted-foreground">
          加载中...
        </div>
      ) : configs?.length === 0 ? (
        <div className="flex h-32 flex-col items-center justify-center gap-2 rounded-lg border border-dashed">
          <p className="text-muted-foreground">暂无模型配置</p>
          <Button variant="outline" size="sm" onClick={handleCreate}>
            <Plus className="mr-2 h-4 w-4" />
            添加第一个配置
          </Button>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {configs?.map((config) => (
            <ModelConfigCard
              key={config.id}
              config={config}
              providerName={
                providers?.find((p) => p.id === config.provider)?.name ||
                config.provider
              }
              onEdit={() => handleEdit(config)}
            />
          ))}
        </div>
      )}

      {providers && (
        <ModelConfigForm
          open={formOpen}
          onOpenChange={handleClose}
          providers={providers}
          editingConfig={editingConfig}
        />
      )}
    </div>
  );
}
