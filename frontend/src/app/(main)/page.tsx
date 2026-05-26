"use client";

import { useState, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { motion } from "framer-motion";
import { Sender, Attachments, Welcome } from "@ant-design/x";
import type { AttachmentsProps } from "@ant-design/x";
import type { GetProp, GetRef } from "antd";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
} from "@/components/ui/select";
import { Settings, Sparkles, Paperclip } from "lucide-react";
import { useModelConfigs } from "@/hooks/use-model-configs";
import { storePendingImages } from "@/hooks/use-image-attachments";

const MAX_IMAGES = 4;

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 6) return "夜深了";
  if (hour < 12) return "上午好";
  if (hour < 14) return "中午好";
  if (hour < 18) return "下午好";
  return "晚上好";
}

const containerVariants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: {
      staggerChildren: 0.15,
    },
  },
};

const itemVariants = {
  hidden: { opacity: 0, y: 20 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.5, ease: "easeOut" as const },
  },
};

type FileItem = GetProp<AttachmentsProps, "items">[number];

export default function HomePage() {
  const greeting = getGreeting();
  const [value, setValue] = useState("");
  const [isNavigating, setIsNavigating] = useState(false);
  const [selectedModelId, setSelectedModelId] = useState<string>();
  const [attachments, setAttachments] = useState<FileItem[]>([]);
  const attachmentsRef = useRef<GetRef<typeof Attachments>>(null);
  const router = useRouter();
  const { data: configs, isLoading: configsLoading, isError: configsError } = useModelConfigs();

  const hasModelConfig = configs && configs.length > 0;
  const defaultConfig = configs?.find((c) => c.isDefault);
  const currentModelId = selectedModelId || defaultConfig?.id;

  const handleSend = useCallback(async () => {
    const trimmed = value.trim();
    if ((!trimmed && attachments.length === 0) || isNavigating) return;

    setIsNavigating(true);
    setValue("");

    if (attachments.length > 0) {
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
      storePendingImages(images);
    }
    setAttachments([]);

    const params = new URLSearchParams();
    if (trimmed) {
      params.set("prompt", trimmed);
    }
    if (currentModelId) {
      params.set("modelConfigId", currentModelId);
    }
    router.push(`/chat/new?${params.toString()}`);
  }, [value, attachments, isNavigating, router, currentModelId]);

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
    <div className="relative flex flex-1 flex-col items-center justify-center px-4">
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

      <motion.div
        variants={containerVariants}
        initial="hidden"
        animate="visible"
        className="relative z-10 w-full max-w-2xl"
      >
        <motion.div variants={itemVariants} className="mb-8">
          <Welcome
            title={
              <>
                <span className="text-primary">{greeting}</span>
                <span className="text-foreground">，</span>
              </>
            }
            description="有什么可以帮忙的？"
            style={{
              background: "transparent",
              textAlign: "center",
            }}
            styles={{
              title: {
                fontSize: "2.25rem",
                fontWeight: 700,
                letterSpacing: "-0.025em",
              },
              description: {
                fontSize: "1.25rem",
                color: "hsl(var(--muted-foreground))",
              },
            }}
          />
        </motion.div>

        <motion.div variants={itemVariants}>
          {configsError ? (
            <motion.div
              className="flex flex-col items-center gap-4 rounded-2xl border border-dashed border-border/50 bg-card/50 p-8 backdrop-blur-sm"
              initial={{ scale: 0.95, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ delay: 0.3 }}
            >
              <div className="rounded-full bg-muted p-4">
                <Settings className="h-6 w-6 text-muted-foreground" />
              </div>
              <p className="text-center text-muted-foreground">
                模型配置加载失败，请刷新页面重试
              </p>
              <Button onClick={() => window.location.reload()}>
                刷新页面
              </Button>
            </motion.div>
          ) : !configsLoading && !hasModelConfig ? (
            <motion.div
              className="flex flex-col items-center gap-4 rounded-2xl border border-dashed border-border/50 bg-card/50 p-8 backdrop-blur-sm"
              initial={{ scale: 0.95, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ delay: 0.3 }}
            >
              <div className="rounded-full bg-muted p-4">
                <Settings className="h-6 w-6 text-muted-foreground" />
              </div>
              <p className="text-center text-muted-foreground">
                请先配置模型才能开始对话
              </p>
              <Button asChild>
                <Link href="/settings/models">
                  <Settings className="mr-2 h-4 w-4" />
                  去配置模型
                </Link>
              </Button>
            </motion.div>
          ) : (
            <Sender
              value={value}
              onChange={setValue}
              onSubmit={handleSend}
              submitType="enter"
              loading={isNavigating}
              disabled={configsLoading}
              placeholder="请输入任务，然后交给 TeleChat Agent"
              onPasteFile={handlePasteFile}
              header={senderHeader}
              suffix={false}
              footer={(_, { components }) => {
                const { SendButton } = components;
                return (
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1">
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-9 w-9 rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                        onClick={handleAttachClick}
                        disabled={
                          attachments.length >= MAX_IMAGES ||
                          isNavigating ||
                          configsLoading
                        }
                      >
                        <Paperclip className="h-4 w-4" />
                      </Button>
                      {configs && configs.length > 0 && (
                        <Select
                          value={currentModelId}
                          onValueChange={setSelectedModelId}
                        >
                          <SelectTrigger className="h-9 w-9 justify-center border-none bg-transparent p-0 text-muted-foreground hover:bg-muted hover:text-foreground focus:ring-0 [&>svg:last-child]:hidden">
                            <Sparkles className="h-4 w-4" />
                          </SelectTrigger>
                          <SelectContent>
                            {configs.map((config) => (
                              <SelectItem key={config.id} value={config.id}>
                                <div className="flex items-center gap-2">
                                  <span>{config.model}</span>
                                  <span className="text-xs text-muted-foreground">
                                    {config.name}
                                  </span>
                                </div>
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      )}
                      {attachments.length > 0 && (
                        <span className="ml-1 text-xs text-muted-foreground">
                          {attachments.length}/{MAX_IMAGES}
                        </span>
                      )}
                    </div>
                    <SendButton
                      disabled={
                        (!value.trim() && attachments.length === 0) ||
                        isNavigating ||
                        configsLoading
                      }
                    />
                  </div>
                );
              }}
              style={{
                borderRadius: 16,
                background: "hsl(var(--card))",
                border: "1px solid hsl(var(--border))",
              }}
              styles={{
                input: {
                  background: "transparent",
                  color: "hsl(var(--foreground))",
                  minHeight: 100,
                  textAlign: "left",
                  padding: "16px",
                },
                footer: {
                  padding: "8px 12px",
                },
              }}
            />
          )}
        </motion.div>

        <motion.p
          variants={itemVariants}
          className="mt-4 text-center text-xs text-muted-foreground/60"
        >
          按 Enter 发送，Shift + Enter 换行 · 支持拖拽或粘贴图片
        </motion.p>
      </motion.div>
    </div>
  );
}
