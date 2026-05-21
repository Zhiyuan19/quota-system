"use client";

import { useState, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { FileText, InboxIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import { uploads_recording } from "@/lib/api/consult";
import { cn } from "@/lib/utils";
import CreateProjectModal from "@/components/consult/CreateProjectModal";
import { resolveConsultUsername } from "@/lib/consult-utils";

const containerVariants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { staggerChildren: 0.15 },
  },
};

const itemVariants = {
  hidden: { opacity: 0, y: 24 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.4, ease: "easeOut" as const },
  },
};

export default function ConsultHomePage() {
  const router = useRouter();
  const { user } = useAuth();
  const username = resolveConsultUsername(user);

  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFileSelect = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const handleUpload = useCallback(
    async (file: File) => {
      setUploading(true);
      try {
        const result = await uploads_recording(file, username);
        if (result) {
          toast.success(`${file.name} 文件上传成功`);
        } else {
          toast.error(`${file.name} 文件上传失败`);
        }
      } catch {
        toast.error(`${file.name} 文件上传失败`);
      } finally {
        setUploading(false);
      }
    },
    [username]
  );

  const handleFileChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (file) {
        if (file.size > 300 * 1024 * 1024) {
          toast.error("文件大小不能超过 300MB");
          return;
        }
        handleUpload(file);
      }
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    },
    [handleUpload]
  );

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      const file = e.dataTransfer.files?.[0];
      if (file) {
        if (file.size > 300 * 1024 * 1024) {
          toast.error("文件大小不能超过 300MB");
          return;
        }
        handleUpload(file);
      }
    },
    [handleUpload]
  );

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
  }, []);

  const handleProjectCreated = useCallback(
    (projectId: number | string) => {
      setModalOpen(false);
      router.push(`/consult/project?project_id=${projectId}`);
    },
    [router]
  );

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <motion.div
        variants={containerVariants}
        initial="hidden"
        animate="visible"
        className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center px-6 py-16"
      >
        {/* Hero */}
        <motion.div variants={itemVariants} className="mb-12 text-center">
          <h1
            className="mb-4 text-4xl font-bold tracking-tight"
            style={{ color: "#1890ff" }}
          >
            转写一下,轻松工作
          </h1>
          <p
            className="text-xl"
            style={{ color: "#666" }}
          >
            音频转写、纪要整理、调研纪要、咨询文本生成一站式处理
          </p>
        </motion.div>

        {/* Cards Row */}
        <motion.div
          variants={itemVariants}
          className="grid w-full grid-cols-1 gap-6 md:grid-cols-2"
        >
          {/* Upload Card */}
          <Card
            className={cn(
              "flex flex-col items-center p-8 transition-colors",
              dragOver
                ? "border-primary bg-primary/5"
                : "hover:border-primary/50"
            )}
            onDrop={handleDrop}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
          >
            <InboxIcon
              className="mb-4 h-12 w-12"
              style={{ color: "#1890ff" }}
            />
            <p
              className="mb-4 text-base"
              style={{ color: "#666" }}
            >
              将文件拖到这里,或
            </p>
            <Button
              size="lg"
              onClick={handleFileSelect}
              disabled={uploading}
              className="mb-4"
            >
              {uploading ? "上传中..." : "选择文件上传"}
            </Button>
            <p className="text-sm" style={{ color: "#999" }}>
              支持格式: MP3、WAV、M4A、MKV、MKA、DOCX、DOC、PDF、TXT
            </p>
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              accept=".mp3,.wav,.m4a,.mkv,.mka,.docx,.doc,.pdf,.txt"
              onChange={handleFileChange}
            />
          </Card>

          {/* Create Project Card */}
          <Card className="flex flex-col items-center justify-center p-8 hover:border-primary/50">
            <FileText
              className="mb-6 h-10 w-10"
              style={{ color: "#1890ff" }}
            />
            <p
              className="mb-4 text-base"
              style={{ color: "#666" }}
            >
              创建项目，开启无限可能
            </p>
            <Button
              size="lg"
              onClick={() => setModalOpen(true)}
            >
              创建项目
            </Button>
            <p
              className="mt-5 text-sm"
              style={{ color: "#999" }}
            >
              项目文档，一键生成
            </p>
          </Card>
        </motion.div>
      </motion.div>

      {/* Create Project Modal */}
      <CreateProjectModal
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onCreated={handleProjectCreated}
      />
    </div>
  );
}
