"use client";

import { FileText } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import type { ArticleTypeOption } from "@/types/consult";

// ==================== Constants ====================

const HOT_TITLES = [
  "以高端制造业升级助力经济高质量发展",
  "以数字经济创新驱动塑造现代化产业体系",
  "以人工智能核心技术自主创新筑牢中国式现代化安全发展屏障",
];

const PALETTE: [string, string][] = [
  ["text-blue-500", "dark:text-blue-400"],
  ["text-orange-500", "dark:text-orange-400"],
  ["text-green-500", "dark:text-green-400"],
  ["text-purple-500", "dark:text-purple-400"],
  ["text-rose-500", "dark:text-rose-400"],
  ["text-cyan-500", "dark:text-cyan-400"],
];

// ==================== Props ====================

interface Step1BasicInfoProps {
  selectedCardType: string | null;
  basicType: string;
  onTypeChange: (type: string) => void;
  basicTitle: string;
  onTitleChange: (title: string) => void;
  getArticleTypeOptions: () => ArticleTypeOption[];
}

// ==================== Component ====================

export default function Step1BasicInfo({
  selectedCardType,
  basicType,
  onTypeChange,
  basicTitle,
  onTitleChange,
  getArticleTypeOptions,
}: Step1BasicInfoProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="text-lg font-semibold">基本信息</div>

      {/* Article Type */}
      <div className="space-y-2">
        <Label>文章类型</Label>
        {selectedCardType ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {getArticleTypeOptions().map((option, index) => {
              const [iconColor, iconColorDark] = PALETTE[index % PALETTE.length];
              return (
                <button
                  key={option.value}
                  type="button"
                  className={cn(
                    "flex flex-col items-center gap-2 rounded-xl border-2 p-4 transition-all",
                    basicType === option.value
                      ? "border-primary bg-primary/5"
                      : "border-border hover:border-primary/30",
                    option.disabled && "cursor-not-allowed opacity-40"
                  )}
                  disabled={option.disabled}
                  onClick={() => {
                    if (option.disabled) return;
                    onTypeChange(option.value);
                  }}
                >
                  <FileText className={cn("h-7 w-7", iconColor, iconColorDark)} />
                  <span className="text-sm font-medium">{option.label}</span>
                </button>
              );
            })}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            {`请从首页选择"调研写作"或"规划咨询"进入`}
          </p>
        )}
      </div>

      {/* Article Title */}
      <div className="space-y-2">
        <Label htmlFor="article-title">文章标题</Label>
        <Input
          id="article-title"
          placeholder="请输入标题"
          maxLength={50}
          value={basicTitle}
          onChange={(e) => onTitleChange(e.target.value)}
        />
        {basicTitle.length > 0 && (
          <p className="text-xs text-muted-foreground">{basicTitle.length}/50</p>
        )}

        {/* Hot title chips */}
        <div className="flex flex-wrap gap-2 pt-1">
          {HOT_TITLES.map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => onTitleChange(t)}
              className="rounded-full border bg-card px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/50 hover:text-foreground"
            >
              {t}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
