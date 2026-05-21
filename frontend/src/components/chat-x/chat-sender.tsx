"use client";

import { useState, useRef } from "react";
import { Sender, Attachments } from "@ant-design/x";
import type { AttachmentsProps } from "@ant-design/x";
import type { GetProp, GetRef } from "antd";
import { Paperclip } from "lucide-react";
import { Button } from "@/components/ui/button";

const MAX_IMAGES = 4;

interface ChatSenderProps {
  onSend: (content: string, images?: string[]) => void;
  onStop?: () => void;
  isStreaming?: boolean;
  disabled?: boolean;
  placeholder?: string;
}

type FileItem = GetProp<AttachmentsProps, "items">[number];

export function ChatSender({
  onSend,
  onStop,
  isStreaming,
  disabled,
  placeholder = "请输入你的需求，按「Enter」发送",
}: ChatSenderProps) {
  const [value, setValue] = useState("");
  const [attachments, setAttachments] = useState<FileItem[]>([]);
  const attachmentsRef = useRef<GetRef<typeof Attachments>>(null);

  const handleSubmit = async (content: string) => {
    const trimmed = content.trim();
    if (!trimmed && attachments.length === 0) return;

    const images = await Promise.all(
      attachments
        .filter((item) => item.originFileObj)
        .map((item) => {
          return new Promise<string>((resolve) => {
            const reader = new FileReader();
            reader.onload = (e) => resolve(e.target?.result as string);
            reader.readAsDataURL(item.originFileObj as File);
          });
        })
    );

    onSend(trimmed, images.length > 0 ? images : undefined);
    setValue("");
    setAttachments([]);
  };

  const handleAttachClick = () => {
    attachmentsRef.current?.select();
  };

  const handlePasteFile = (files: FileList) => {
    const remainingSlots = MAX_IMAGES - attachments.length;
    if (remainingSlots <= 0) return;

    const newFiles = Array.from(files)
      .filter((file) => file.type.startsWith("image/"))
      .slice(0, remainingSlots);

    if (newFiles.length === 0) return;

    const newAttachments: FileItem[] = newFiles.map((file) => ({
      uid: `paste-${Date.now()}-${Math.random().toString(36).slice(2)}`,
      name: file.name || "pasted-image.png",
      status: "done" as const,
      originFileObj: file as unknown as FileItem["originFileObj"],
    }));

    setAttachments((prev) => [...prev, ...newAttachments]);
  };

  const senderHeader = attachments.length > 0 && (
    <Attachments
      items={attachments}
      onChange={(info) => setAttachments(info.fileList)}
      overflow="scrollX"
      styles={{
        list: {
          padding: "8px 12px",
        },
      }}
    />
  );

  return (
    <div className="bg-gradient-to-t from-background via-background to-transparent px-4 pb-4 pt-2">
      <div className="mx-auto max-w-3xl">
        <Attachments
          ref={attachmentsRef}
          accept="image/*"
          multiple
          maxCount={MAX_IMAGES}
          items={attachments}
          onChange={(info) => setAttachments(info.fileList)}
          getDropContainer={() => document.body}
          style={{ display: "none" }}
        />

        <Sender
          value={value}
          onChange={setValue}
          onSubmit={handleSubmit}
          submitType="enter"
          disabled={disabled || isStreaming}
          placeholder={placeholder}
          onPasteFile={handlePasteFile}
          header={senderHeader}
          suffix={false}
          footer={(_, { components }) => {
            const { SendButton, LoadingButton } = components;
            return (
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1">
                  <Button
                    size="icon"
                    variant="ghost"
                    className="h-9 w-9 rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                    onClick={handleAttachClick}
                    disabled={attachments.length >= MAX_IMAGES || disabled}
                  >
                    <Paperclip className="h-4 w-4" />
                  </Button>
                  {attachments.length > 0 && (
                    <span className="text-xs text-muted-foreground">
                      {attachments.length}/{MAX_IMAGES}
                    </span>
                  )}
                </div>
                {isStreaming ? (
                  <LoadingButton type="default" onClick={onStop} />
                ) : (
                  <SendButton
                    disabled={
                      (!value.trim() && attachments.length === 0) || disabled
                    }
                  />
                )}
              </div>
            );
          }}
          style={{
            borderRadius: 16,
            background: "hsl(var(--card) / 0.8)",
            backdropFilter: "blur(8px)",
            border: "1px solid hsl(var(--border))",
          }}
          styles={{
            input: {
              background: "transparent",
              color: "hsl(var(--foreground))",
              minHeight: 80,
              textAlign: "left",
              padding: "12px 16px",
            },
            footer: {
              padding: "8px 12px",
            },
          }}
        />

        <p className="mt-2 text-center text-xs text-muted-foreground/60">
          Shift + Enter 换行 · 支持拖拽或粘贴图片
        </p>
      </div>
    </div>
  );
}
