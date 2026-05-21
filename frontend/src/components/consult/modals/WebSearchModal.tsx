"use client";

import { Loader2, Globe, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import type { WebSearchResult } from "@/types/consult";

// ==================== Props ====================

interface WebSearchModalProps {
  open: boolean;
  searchQuery: string;
  onQueryChange: (value: string) => void;
  onSearch: () => void;
  onCancel: () => void;
  onOk: () => void;
  loading: boolean;
  results: WebSearchResult[];
  checkedIds: Set<string>;
  onToggleChecked: (id: string) => void;
}

// ==================== Component ====================

export default function WebSearchModal({
  open,
  searchQuery,
  onQueryChange,
  onSearch,
  onCancel,
  onOk,
  loading,
  results,
  checkedIds,
  onToggleChecked,
}: WebSearchModalProps) {
  return (
    <Dialog open={open} onOpenChange={onCancel}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center justify-between">
            <span>联网搜索</span>
            <span className="text-sm font-normal text-muted-foreground">
              已勾选: {checkedIds.size}
            </span>
          </DialogTitle>
        </DialogHeader>

        {/* Search Input */}
        <div className="flex gap-2">
          <Input
            placeholder="请输入搜索关键词"
            value={searchQuery}
            onChange={(e) => onQueryChange(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && onSearch()}
          />
          <Button variant="outline" size="icon" onClick={onSearch} disabled={loading}>
            <Search className="h-4 w-4" />
          </Button>
        </div>

        {/* Results */}
        <div className="max-h-80 overflow-y-auto">
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
            </div>
          ) : results.length === 0 ? (
            <div className="py-12 text-center text-sm text-muted-foreground">
              无相关数据
            </div>
          ) : (
            <div className="space-y-1">
              {results.map((item, idx) => {
                const id = `${item.url || ""}_${idx}`;
                const isChecked = checkedIds.has(id);
                const engines: string[] = Array.isArray(item.engines)
                  ? item.engines
                  : item.engine
                    ? [item.engine]
                    : [];
                const engine = engines.length > 0 ? engines[0] : null;

                return (
                  <div
                    key={id}
                    className={`flex cursor-pointer items-center gap-3 rounded-md px-3 py-2.5 transition-colors hover:bg-muted/50 ${
                      isChecked ? "bg-primary/5" : ""
                    }`}
                    onClick={() => onToggleChecked(id)}
                  >
                    <Checkbox
                      checked={isChecked}
                      onCheckedChange={() => onToggleChecked(id)}
                    />
                    <Globe className="h-4 w-4 shrink-0 text-blue-500 dark:text-blue-400" />
                    <div className="min-w-0 flex-1">
                      {item.title ? (
                        <a
                          href={item.url || "#"}
                          target="_blank"
                          rel="noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="truncate text-sm text-primary hover:underline"
                        >
                          {item.title}
                        </a>
                      ) : (
                        <span className="truncate text-sm">无标题</span>
                      )}
                    </div>
                    {engine && (
                      <span className="shrink-0 text-xs text-muted-foreground">
                        {engine}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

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
