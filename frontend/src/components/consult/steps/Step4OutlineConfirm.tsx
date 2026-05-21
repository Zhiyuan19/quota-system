"use client";

import { Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";

// ==================== Props ====================

interface Step4OutlineConfirmProps {
  assignModalVisible: boolean;
  assignLoading: boolean;
  projectMembers: string[];
  assignSelectedUser: string;
  onAssignUserChange: (user: string) => void;
  onAssignOk: () => void;
  onAssignCancel: () => void;
  okButtonDisabled: boolean;
  tocLoading: boolean;
  articleTitle: string;
  onArticleTitleChange: (value: string) => void;
  hasCatalogData: boolean;
  tocDataExists: boolean;
  onAddChapter: () => void;
  children: React.ReactNode;
}

// ==================== Component ====================

export default function Step4OutlineConfirm({
  assignModalVisible,
  assignLoading,
  projectMembers,
  assignSelectedUser,
  onAssignUserChange,
  onAssignOk,
  onAssignCancel,
  okButtonDisabled,
  tocLoading,
  articleTitle,
  onArticleTitleChange,
  hasCatalogData,
  tocDataExists,
  onAddChapter,
  children,
}: Step4OutlineConfirmProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="text-lg font-semibold">大纲确认</div>

      {/* Assignee Modal */}
      <Dialog open={assignModalVisible} onOpenChange={onAssignCancel}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>选择章节负责人</DialogTitle>
          </DialogHeader>

          {assignLoading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          ) : projectMembers.length > 0 ? (
            <RadioGroup
              value={assignSelectedUser}
              onValueChange={onAssignUserChange}
            >
              <div className="flex flex-col gap-2">
                {projectMembers.map((u) => (
                  <label
                    key={u}
                    className="flex cursor-pointer items-center gap-3 rounded-lg border px-4 py-3 hover:bg-muted/50"
                  >
                    <RadioGroupItem value={u} />
                    <span className="text-sm">{u}</span>
                  </label>
                ))}
              </div>
            </RadioGroup>
          ) : (
            <div className="py-8 text-center text-sm text-muted-foreground">
              暂无可选成员
            </div>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={onAssignCancel}>
              取消
            </Button>
            <Button onClick={onAssignOk} disabled={okButtonDisabled}>
              确定
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* TOC Content */}
      {tocLoading ? (
        <div className="flex flex-col items-center gap-3 py-16">
          <Loader2 className="h-8 w-8 animate-spin text-primary" />
          <p className="text-sm text-muted-foreground">AI生成目录中...</p>
        </div>
      ) : tocDataExists ? (
        hasCatalogData ? (
          <div className="space-y-4">
            {/* Article Title */}
            <div className="space-y-2">
              <Label htmlFor="article-title">标题</Label>
              <Input
                id="article-title"
                value={articleTitle}
                maxLength={30}
                onChange={(e) => onArticleTitleChange(e.target.value)}
              />
              {articleTitle.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  {articleTitle.length}/30
                </p>
              )}
            </div>

            {/* Catalog tree */}
            <div className="space-y-2">{children}</div>

            {/* Add Chapter */}
            <Button
              variant="outline"
              className="w-full border-dashed"
              onClick={onAddChapter}
            >
              <Plus className="mr-2 h-4 w-4" />
              新增章节
            </Button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 py-12 text-muted-foreground">
            <p className="text-sm">未检索到目录内容</p>
          </div>
        )
      ) : (
        <div className="flex flex-col items-center gap-3 py-12 text-muted-foreground">
          <p className="text-sm">暂无大纲，请稍后重试</p>
        </div>
      )}
    </div>
  );
}
