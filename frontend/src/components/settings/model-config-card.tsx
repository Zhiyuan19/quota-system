"use client";

import { useState } from "react";
import {
  MoreHorizontal,
  Star,
  Trash2,
  Pencil,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useDeleteModelConfig,
  useSetDefaultModelConfig,
  useTestModelConfig,
} from "@/hooks/use-model-configs";
import type { ModelConfig } from "@/types/model-config";
import { toast } from "sonner";

interface ModelConfigCardProps {
  config: ModelConfig;
  providerName: string;
  onEdit: () => void;
}

export function ModelConfigCard({
  config,
  providerName,
  onEdit,
}: ModelConfigCardProps) {
  const [, setTestResult] = useState<"success" | "error" | null>(null);

  const deleteMutation = useDeleteModelConfig();
  const setDefaultMutation = useSetDefaultModelConfig();
  const testMutation = useTestModelConfig();

  const handleDelete = () => {
    if (!confirm("确定要删除此配置吗？")) return;

    deleteMutation.mutate(config.id, {
      onSuccess: () => toast.success("配置已删除"),
      onError: () => toast.error("删除失败"),
    });
  };

  const handleSetDefault = () => {
    setDefaultMutation.mutate(config.id, {
      onSuccess: () => toast.success("已设为默认"),
      onError: () => toast.error("设置失败"),
    });
  };

  // Reserved for future "Test connection" button in UI
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const handleTest = () => {
    setTestResult(null);
    testMutation.mutate(config.id, {
      onSuccess: (data) => {
        if (data.success) {
          setTestResult("success");
          toast.success(data.message || "连接成功");
        } else {
          setTestResult("error");
          toast.error(data.error || "连接失败");
        }
      },
      onError: () => {
        setTestResult("error");
        toast.error("测试失败");
      },
    });
  };

  return (
    <Card className={cn(config.isDefault && "ring-2 ring-primary")}>
      <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-2">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <CardTitle className="text-base">{config.name}</CardTitle>
            {config.isDefault && (
              <Badge variant="secondary" className="gap-1">
                <Star className="h-3 w-3" />
                默认
              </Badge>
            )}
          </div>
          <p className="text-sm text-muted-foreground">
            {providerName} · {config.model}
          </p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="h-8 w-8">
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onClick={onEdit}>
              <Pencil className="mr-2 h-4 w-4" />
              编辑
            </DropdownMenuItem>
            {!config.isDefault && (
              <DropdownMenuItem onClick={handleSetDefault}>
                <Star className="mr-2 h-4 w-4" />
                设为默认
              </DropdownMenuItem>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuItem
              onClick={handleDelete}
              className="text-destructive"
            >
              <Trash2 className="mr-2 h-4 w-4" />
              删除
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </CardHeader>
      <CardContent>
        <div className="flex items-center justify-between">
          <div className="text-xs text-muted-foreground">
            {config.apiKey && <span>API Key: {config.apiKey}</span>}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
