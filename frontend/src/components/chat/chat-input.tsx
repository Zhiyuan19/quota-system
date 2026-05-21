"use client";

import { useState, useRef, useCallback, KeyboardEvent } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { ArrowUp, Square, Loader2, Paperclip, Sparkles, X } from "lucide-react";
import {
  useImageAttachments,
  MAX_IMAGES,
  ACCEPTED_IMAGE_TYPES,
} from "@/hooks/use-image-attachments";

interface ChatInputProps {
  onSend: (content: string, images?: string[]) => void;
  onStop?: () => void;
  isStreaming?: boolean;
  disabled?: boolean;
  placeholder?: string;
}

export function ChatInput({
  onSend,
  onStop,
  isStreaming,
  disabled,
  placeholder = "请输入你的需求，按「Enter」发送",
}: ChatInputProps) {
  const [value, setValue] = useState("");
  const [isFocused, setIsFocused] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const {
    images,
    isDragging,
    fileInputRef,
    handleFileSelect,
    handleRemoveImage,
    handleDragOver,
    handleDragLeave,
    handleDrop,
    handlePaste,
    handleAttachClick,
    clearImages,
  } = useImageAttachments();

  const adjustHeight = useCallback(() => {
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.style.height = "auto";
      textarea.style.height = `${Math.min(textarea.scrollHeight, 200)}px`;
    }
  }, []);

  const handleSend = useCallback(() => {
    const trimmed = value.trim();
    if ((!trimmed && images.length === 0) || isStreaming || disabled) return;

    onSend(trimmed, images.length > 0 ? images : undefined);
    setValue("");
    clearImages();
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  }, [value, images, isStreaming, disabled, onSend, clearImages]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value);
    adjustHeight();
  };

  const canSend = value.trim() || images.length > 0;

  return (
    <div className="bg-gradient-to-t from-background via-background to-transparent px-4 pb-4 pt-2">
      <div className="mx-auto max-w-3xl">
        <div
          className={cn(
            "relative rounded-2xl border bg-card/80 backdrop-blur-sm transition-all duration-300",
            isFocused
              ? "border-primary"
              : "border-border hover:border-border",
            isDragging && "border-primary border-dashed bg-primary/5"
          )}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          {images.length > 0 && (
            <div className="flex flex-wrap gap-2 px-4 pt-3">
              {images.map((image, index) => (
                <div
                  key={index}
                  className="group relative h-16 w-16 overflow-hidden rounded-lg border border-border"
                >
                  <img
                    src={image}
                    alt={`已选择图片 ${index + 1}`}
                    className="h-full w-full object-cover"
                  />
                  <button
                    type="button"
                    onClick={() => handleRemoveImage(index)}
                    className="absolute -right-1 -top-1 flex h-5 w-5 items-center justify-center rounded-full bg-destructive text-destructive-foreground opacity-0 transition-opacity group-hover:opacity-100"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}

          <textarea
            ref={textareaRef}
            value={value}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            onFocus={() => setIsFocused(true)}
            onBlur={() => setIsFocused(false)}
            placeholder={placeholder}
            disabled={disabled}
            rows={1}
            className={cn(
              "w-full resize-none bg-transparent px-4 pb-2 pt-4",
              "text-sm placeholder:text-muted-foreground",
              "focus:outline-none",
              "disabled:cursor-not-allowed disabled:opacity-50",
              "max-h-[200px] min-h-[60px]"
            )}
          />

          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPTED_IMAGE_TYPES.join(",")}
            multiple
            onChange={handleFileSelect}
            className="hidden"
          />

          <div className="flex items-center justify-between px-3 pb-3">
            <div className="flex items-center gap-1">
              <Button
                size="icon"
                variant="ghost"
                className="h-9 w-9 rounded-lg text-muted-foreground transition-colors hover:text-foreground"
                onClick={handleAttachClick}
                disabled={images.length >= MAX_IMAGES || disabled}
              >
                <Paperclip className="h-4 w-4" />
              </Button>
              {images.length > 0 && (
                <span className="text-xs text-muted-foreground">
                  {images.length}/{MAX_IMAGES}
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                className="h-8 gap-1.5 text-muted-foreground transition-colors hover:text-foreground"
                disabled
              >
                <Sparkles className="h-4 w-4" />
                自定义
              </Button>

              {isStreaming ? (
                <Button
                  size="icon"
                  variant="destructive"
                  onClick={onStop}
                  className="h-9 w-9 rounded-lg"
                >
                  <Square className="h-4 w-4" />
                </Button>
              ) : (
                <Button
                  size="icon"
                  onClick={handleSend}
                  disabled={!canSend || disabled}
                  className="h-9 w-9 rounded-lg"
                >
                  {disabled ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowUp className="h-4 w-4" />
                  )}
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Subtle hint text */}
        <p className="mt-2 text-center text-xs text-muted-foreground/60">
          Shift + Enter 换行 · 支持拖拽或粘贴图片
        </p>
      </div>
    </div>
  );
}
