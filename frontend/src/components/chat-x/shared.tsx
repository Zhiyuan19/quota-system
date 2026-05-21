"use client";

import type { BubbleListProps } from "@ant-design/x";
import { Bot, User } from "lucide-react";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";

export const UserAvatar = () => (
  <Avatar className="h-8 w-8 ring-2 ring-background shadow-sm">
    <AvatarFallback className="bg-primary text-primary-foreground">
      <User className="h-4 w-4" />
    </AvatarFallback>
  </Avatar>
);

export const AssistantAvatar = ({ src }: { src?: string | null }) => (
  <Avatar className="h-8 w-8 ring-2 ring-background shadow-sm">
    {src ? <AvatarImage src={src} /> : null}
    <AvatarFallback className="bg-muted text-muted-foreground">
      <Bot className="h-4 w-4" />
    </AvatarFallback>
  </Avatar>
);

export const createBubbleRoleConfig = (
  expertAvatar?: string | null
): BubbleListProps["role"] => ({
  user: {
    placement: "end",
    avatar: <UserAvatar />,
    styles: {
      content: {
        background: "hsl(var(--primary))",
        color: "hsl(var(--primary-foreground))",
        borderRadius: 16,
        padding: "10px 16px",
      },
    },
  },
  assistant: {
    placement: "start",
    avatar: <AssistantAvatar src={expertAvatar} />,
    styles: {
      content: {
        background: "hsl(var(--card))",
        color: "hsl(var(--foreground))",
        border: "1px solid hsl(var(--border))",
        borderRadius: 16,
        padding: "10px 16px",
      },
    },
  },
});
