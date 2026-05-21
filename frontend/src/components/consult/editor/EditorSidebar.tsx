"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  ChevronLeft,
  ChevronRight,
  ListTree,
  MessageSquare,
  Send,
  Loader2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type { TocNode } from "@/types/consult";

interface EditorSidebarProps {
  catalog: TocNode[];
  articleTitle: string;
  activeSectionId: string | null;
  onScrollToSection: (sectionId: string) => void;
  onAskAI?: (question: string) => void;
  aiLoading?: boolean;
  aiResponse?: string;
}

type TabKey = "toc" | "ai";

export default function EditorSidebar({
  catalog,
  articleTitle,
  activeSectionId,
  onScrollToSection,
  onAskAI,
  aiLoading = false,
  aiResponse,
}: EditorSidebarProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState<TabKey>("toc");
  const [aiInput, setAiInput] = useState("");

  const handleSendAi = () => {
    if (!aiInput.trim() || !onAskAI) return;
    onAskAI(aiInput.trim());
    setAiInput("");
  };

  return (
    <div className="relative flex h-full">
      <AnimatePresence initial={false}>
        {!collapsed && (
          <motion.div
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 280, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="overflow-hidden border-l bg-card"
          >
            <div className="flex h-full w-[280px] flex-col">
              {/* Tabs */}
              <div className="flex border-b">
                <button
                  type="button"
                  className={cn(
                    "flex-1 py-2.5 text-xs font-medium transition-colors",
                    activeTab === "toc"
                      ? "border-b-2 border-primary text-primary"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                  onClick={() => setActiveTab("toc")}
                >
                  <ListTree className="mr-1 inline-block h-3.5 w-3.5" />
                  目录
                </button>
                <button
                  type="button"
                  className={cn(
                    "flex-1 py-2.5 text-xs font-medium transition-colors",
                    activeTab === "ai"
                      ? "border-b-2 border-primary text-primary"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                  onClick={() => setActiveTab("ai")}
                >
                  <MessageSquare className="mr-1 inline-block h-3.5 w-3.5" />
                  AI助手
                </button>
              </div>

              {/* Content */}
              <div className="flex-1 overflow-auto p-3">
                {activeTab === "toc" && (
                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                      文档大纲
                    </h4>
                    <p className="text-sm font-medium leading-tight">
                      {articleTitle || "未命名文档"}
                    </p>
                    {catalog.length === 0 ? (
                      <p className="py-8 text-center text-xs text-muted-foreground">
                        暂无目录内容
                      </p>
                    ) : (
                      <div className="mt-3 space-y-0.5">
                      {catalog.map((node, idx) => (
                        <div key={node.id || idx}>
                          <button
                            type="button"
                            className={cn(
                              "w-full rounded px-2 py-1.5 text-left text-xs transition-colors hover:bg-muted",
                              activeSectionId === node.id &&
                                "bg-primary/10 text-primary font-medium"
                            )}
                            onClick={() =>
                              node.id && onScrollToSection(node.id)
                            }
                          >
                            <span className="text-muted-foreground mr-1">
                              {node.level}
                            </span>
                            {node.title || "未命名章节"}
                          </button>
                          {node.subheadings?.map((sub) => (
                            <button
                              key={sub.id}
                              type="button"
                              className={cn(
                                "ml-4 w-full rounded px-2 py-1 text-left text-xs transition-colors hover:bg-muted",
                                activeSectionId === sub.id &&
                                  "bg-primary/10 text-primary font-medium"
                              )}
                              onClick={() =>
                                sub.id && onScrollToSection(sub.id)
                              }
                            >
                              <span className="text-muted-foreground mr-1">
                                {sub.level}
                              </span>
                              {sub.title || "未命名子章节"}
                            </button>
                          ))}
                        </div>
                      ))}
                      </div>
                    )}
                  </div>
                )}

                {activeTab === "ai" && (
                  <div className="flex h-full flex-col">
                    <div className="flex-1 overflow-auto">
                      {aiLoading && (
                        <div className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
                          <Loader2 className="h-4 w-4 animate-spin" />
                          AI正在思考...
                        </div>
                      )}
                      {aiResponse && !aiLoading && (
                        <div className="rounded-lg bg-muted p-3 text-xs leading-relaxed whitespace-pre-wrap">
                          {aiResponse}
                        </div>
                      )}
                      {!aiLoading && !aiResponse && (
                        <p className="py-8 text-center text-xs text-muted-foreground">
                          向AI助手提问，获取写作建议
                        </p>
                      )}
                    </div>

                    {/* Input */}
                    <div className="mt-3 flex gap-2 border-t pt-3">
                      <Textarea
                        value={aiInput}
                        onChange={(e) => setAiInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey) {
                            e.preventDefault();
                            handleSendAi();
                          }
                        }}
                        placeholder="输入问题..."
                        className="min-h-[60px] flex-1 resize-none text-xs"
                        disabled={!onAskAI || aiLoading}
                      />
                      <Button
                        size="icon"
                        className="h-8 w-8 shrink-0"
                        disabled={!aiInput.trim() || !onAskAI || aiLoading}
                        onClick={handleSendAi}
                      >
                        <Send className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Toggle button */}
      <Button
        variant="ghost"
        size="icon"
        className="absolute left-0 top-2 z-10 h-7 w-7 -translate-x-full rounded-full shadow"
        onClick={() => setCollapsed(!collapsed)}
      >
        {collapsed ? (
          <ChevronLeft className="h-4 w-4" />
        ) : (
          <ChevronRight className="h-4 w-4" />
        )}
      </Button>
    </div>
  );
}
