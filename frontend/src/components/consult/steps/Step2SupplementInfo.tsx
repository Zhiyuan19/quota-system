"use client";

import { Plus, Bot, Loader2, Check, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import type { KeywordItem } from "@/types/consult";

// ==================== Props ====================

interface Step2SupplementInfoProps {
  keywords: KeywordItem[];
  aiGenerating: boolean;
  confirmedCount: number;
  supplementDetail: string;
  onDetailChange: (value: string) => void;
  onAddKeyword: () => void;
  onAIWrite: () => void;
  onUpdateKeyword: (id: string, value: string) => void;
  onConfirmKeyword: (id: string) => void;
  onRemoveKeyword: (id: string) => void;
}

// ==================== Component ====================

export default function Step2SupplementInfo({
  keywords,
  aiGenerating,
  confirmedCount,
  supplementDetail,
  onDetailChange,
  onAddKeyword,
  onAIWrite,
  onUpdateKeyword,
  onConfirmKeyword,
  onRemoveKeyword,
}: Step2SupplementInfoProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="text-lg font-semibold">补充信息</div>

      {/* Keywords Header */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <Label>关键词</Label>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">
              已添加 {confirmedCount}/10
            </span>
            <Button
              variant="ghost"
              size="sm"
              onClick={onAddKeyword}
            >
              <Plus className="mr-1 h-4 w-4" />
              添加
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={onAIWrite}
              disabled={aiGenerating}
            >
              {aiGenerating ? (
                <Loader2 className="mr-1 h-4 w-4 animate-spin" />
              ) : (
                <Bot className="mr-1 h-4 w-4" />
              )}
              {aiGenerating ? "AI生成中" : "AI帮我写"}
            </Button>
          </div>
        </div>

        {/* Keyword List */}
        {keywords.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {`还未添加关键词，您可以手动添加或使用"AI帮我写"添加关键词`}
          </p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {keywords.map((k) =>
              k.editing ? (
                <div
                  key={k.id}
                  className="flex items-center gap-1 rounded-lg border bg-card p-1"
                >
                  <Input
                    className="h-8 w-32 border-none bg-transparent text-sm focus-visible:ring-0"
                    placeholder="2-10字关键词"
                    value={k.value}
                    onChange={(e) => onUpdateKeyword(k.id, e.target.value)}
                  />
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6 text-emerald-500 hover:text-emerald-600 dark:text-emerald-400 dark:hover:text-emerald-300"
                    onClick={() => onConfirmKeyword(k.id)}
                  >
                    <Check className="h-3 w-3" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6 text-red-400 hover:text-red-500 dark:text-red-300 dark:hover:text-red-400"
                    onClick={() => onRemoveKeyword(k.id)}
                  >
                    <Trash2 className="h-3 w-3" />
                  </Button>
                </div>
              ) : (
                <span
                  key={k.id}
                  className="inline-flex items-center gap-1 rounded-full border bg-muted px-3 py-1 text-sm"
                >
                  {k.value}
                  <button
                    type="button"
                    className="ml-0.5 text-muted-foreground hover:text-foreground"
                    onClick={() => onRemoveKeyword(k.id)}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              )
            )}
          </div>
        )}
      </div>

      {/* Supplement Detail */}
      <div className="space-y-2">
        <Label htmlFor="supplement-detail">细节补充</Label>
        <Textarea
          id="supplement-detail"
          placeholder="复盘工作内容和收获，展望未来工作计划"
          maxLength={200}
          rows={5}
          value={supplementDetail}
          onChange={(e) => onDetailChange(e.target.value)}
        />
        {supplementDetail.length > 0 && (
          <p className="text-xs text-muted-foreground">
            {supplementDetail.length}/200
          </p>
        )}
      </div>
    </div>
  );
}
