"use client";

import { ThoughtChain } from "@ant-design/x";
import { Brain } from "lucide-react";

interface ThinkingChainProps {
  content: string;
  isStreaming?: boolean;
}

export function ThinkingChainView({
  content,
  isStreaming,
}: ThinkingChainProps) {
  return (
    <div className="mb-3">
      <ThoughtChain
        items={[
          {
            key: "thinking",
            icon: <Brain className="h-4 w-4" />,
            title: <span>思考过程</span>,
            content: (
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
                {content}
              </p>
            ),
            status: isStreaming ? "loading" : "success",
            collapsible: true,
          },
        ]}
        defaultExpandedKeys={[]}
        styles={{
          item: {
            background: "transparent",
          },
          itemContent: {
            background: "hsl(var(--muted) / 0.3)",
            borderRadius: 12,
            padding: 16,
            border: "1px solid hsl(var(--border) / 0.5)",
          },
        }}
      />
    </div>
  );
}
