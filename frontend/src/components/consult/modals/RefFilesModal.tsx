"use client";

import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

// ==================== Types ====================

export interface RefItem {
  id: string;
  title: string;
  ext: string;
  type?: string;
  url?: string;
  engine?: string;
}

export interface FavItem {
  id: string;
  title: string;
  url: string;
  engine?: string;
}

interface RefFilesModalProps {
  open: boolean;
  activeTab: string;
  onTabChange: (tab: string) => void;
  onCancel: () => void;
  onOk: () => void;
  checkedIds: Set<string>;
  onToggleChecked: (id: string) => void;
  transList: RefItem[];
  kbList: RefItem[];
  favList: FavItem[];
  favLoading: boolean;
}

// ==================== Helpers ====================

function CheckList({
  items,
  checkedIds,
  onToggle,
}: {
  items: (RefItem | FavItem)[];
  checkedIds: Set<string>;
  onToggle: (id: string) => void;
}) {
  return (
    <div className="max-h-80 space-y-0.5 overflow-y-auto">
      {items.map((item) => (
        <label
          key={item.id}
          className="flex cursor-pointer items-center gap-3 rounded-md px-3 py-2.5 hover:bg-muted/50"
        >
          <Checkbox
            checked={checkedIds.has(item.id)}
            onCheckedChange={() => onToggle(item.id)}
          />
          {"url" in item && item.url ? (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              onClick={(e) => e.stopPropagation()}
              className="min-w-0 flex-1 truncate text-sm text-primary hover:underline"
            >
              {item.title || item.url}
            </a>
          ) : (
            <span className="min-w-0 flex-1 truncate text-sm">
              {item.title || "无标题"}
            </span>
          )}
          {"engine" in item && item.engine && (
            <span className="shrink-0 text-xs text-muted-foreground">
              {item.engine}
            </span>
          )}
        </label>
      ))}
    </div>
  );
}

// ==================== Component ====================

export default function RefFilesModal({
  open,
  activeTab,
  onTabChange,
  onCancel,
  onOk,
  checkedIds,
  onToggleChecked,
  transList,
  kbList,
  favList,
  favLoading,
}: RefFilesModalProps) {
  return (
    <Dialog open={open} onOpenChange={onCancel}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>我的文件收藏</DialogTitle>
        </DialogHeader>

        <Tabs
          value={activeTab}
          onValueChange={onTabChange}
        >
          <div className="flex items-center justify-between">
            <TabsList>
              <TabsTrigger value="trans">转写文件</TabsTrigger>
              <TabsTrigger value="kb">知识库</TabsTrigger>
              <TabsTrigger value="fav">网页收藏</TabsTrigger>
            </TabsList>
            <span className="text-xs text-muted-foreground">
              已勾选: {checkedIds.size}
            </span>
          </div>

          <TabsContent value="trans" className="mt-3">
            {transList.length === 0 ? (
              <div className="py-12 text-center text-sm text-muted-foreground">
                暂无转写文件
              </div>
            ) : (
              <CheckList
                items={transList}
                checkedIds={checkedIds}
                onToggle={onToggleChecked}
              />
            )}
          </TabsContent>

          <TabsContent value="kb" className="mt-3">
            {kbList.length === 0 ? (
              <div className="py-12 text-center text-sm text-muted-foreground">
                暂无知识库文件
              </div>
            ) : (
              <CheckList
                items={kbList}
                checkedIds={checkedIds}
                onToggle={onToggleChecked}
              />
            )}
          </TabsContent>

          <TabsContent value="fav" className="mt-3">
            {favLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
              </div>
            ) : favList.length === 0 ? (
              <div className="py-12 text-center text-sm text-muted-foreground">
                暂无收藏
              </div>
            ) : (
              <CheckList
                items={favList}
                checkedIds={checkedIds}
                onToggle={onToggleChecked}
              />
            )}
          </TabsContent>
        </Tabs>

        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>
            取消
          </Button>
          <Button onClick={onOk}>确认</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
