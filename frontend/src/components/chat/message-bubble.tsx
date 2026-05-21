"use client";

import { memo } from "react";
import { motion } from "framer-motion";
import { cn } from "@/lib/utils";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Bot, User } from "lucide-react";
import { ThinkingProcess } from "./thinking-process";
import type { MessageRole } from "@/types/chat";

interface MessageBubbleProps {
  role: MessageRole;
  content: string;
  images?: string[];
  isStreaming?: boolean;
  isLoading?: boolean;
  isThinkingStreaming?: boolean;
  avatar?: string | null;
  name?: string;
  thinkingContent?: string | null;
}

function MessageBubbleInner({
  role,
  content,
  images,
  isStreaming,
  isLoading,
  isThinkingStreaming,
  avatar,
  name,
  thinkingContent,
}: MessageBubbleProps) {
  const isUser = role === "user";

  return (
    <div className={cn("flex gap-3 px-4 py-3", isUser ? "flex-row-reverse" : "")}>
      <Avatar className="h-8 w-8 shrink-0 ring-2 ring-background shadow-sm">
        {avatar ? <AvatarImage src={avatar} alt={name || role} /> : null}
        <AvatarFallback
          className={cn(
            isUser
              ? "bg-primary text-primary-foreground"
              : "bg-muted text-muted-foreground"
          )}
        >
          {isUser ? (
            <User className="h-4 w-4" />
          ) : (
            <Bot className="h-4 w-4" />
          )}
        </AvatarFallback>
      </Avatar>

      <div className={cn("max-w-[75%]", isUser && "text-right")}>
        {/* Thinking process for AI messages */}
        {!isUser && thinkingContent && (
          <ThinkingProcess
            content={thinkingContent}
            isStreaming={isThinkingStreaming}
          />
        )}

        {/* Message bubble */}
        <div
          className={cn(
            "relative rounded-2xl px-4 py-2.5 shadow-sm",
            isUser
              ? "bg-primary text-primary-foreground"
              : "bg-card text-foreground border border-border"
          )}
        >
          {isLoading ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <div className="flex gap-1">
                {[0, 1, 2].map((i) => (
                  <motion.div
                    key={i}
                    className="h-2 w-2 rounded-full bg-primary/60"
                    animate={{
                      y: [0, -6, 0],
                      opacity: [0.5, 1, 0.5],
                    }}
                    transition={{
                      duration: 0.8,
                      repeat: Infinity,
                      delay: i * 0.15,
                      ease: "easeInOut",
                    }}
                  />
                ))}
              </div>
              <span className="text-muted-foreground">正在思考...</span>
            </div>
          ) : (
            <div className="space-y-2">
              {images && images.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {images.map((src, idx) => (
                    <img
                      key={idx}
                      src={src}
                      alt={`attached-${idx}`}
                      className="max-h-48 max-w-full rounded-lg object-contain"
                    />
                  ))}
                </div>
              )}
              {content && (
                <div className="relative whitespace-pre-wrap break-words text-sm leading-relaxed">
                  {content}
                  {isStreaming && (
                    <motion.span
                      className="ml-1 inline-block h-4 w-1.5 rounded-sm bg-primary"
                      animate={{
                        opacity: [1, 0.3, 1],
                      }}
                      transition={{
                        duration: 0.8,
                        repeat: Infinity,
                        ease: "easeInOut",
                      }}
                    />
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export const MessageBubble = memo(MessageBubbleInner, (prev, next) => {
  if (prev.isStreaming || next.isStreaming) return false;
  if (prev.isLoading || next.isLoading) return false;
  if (prev.isThinkingStreaming || next.isThinkingStreaming) return false;
  return (
    prev.role === next.role &&
    prev.content === next.content &&
    prev.avatar === next.avatar &&
    prev.name === next.name &&
    prev.thinkingContent === next.thinkingContent &&
    prev.images === next.images
  );
});
