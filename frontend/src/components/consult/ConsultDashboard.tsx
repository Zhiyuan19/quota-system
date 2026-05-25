"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { PenTool, FileText, MessageSquare, Bell } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/card";

import { useAuth } from "@/hooks/use-auth";
import { useConsultRecentRecords } from "@/hooks/use-consult";
import type { OutlineRecord } from "@/types/consult";
import { cn } from "@/lib/utils";

// ==================== Types ====================

interface RecordItem {
  key: React.Key;
  title: string;
  created_by: string;
  updatedAt: string;
  raw: OutlineRecord;
}

interface FeatureCard {
  title: string;
  desc: string;
  icon: React.ComponentType<{ className?: string }>;
  enabled: boolean;
  color: string;
  bg: string;
}

// ==================== Constants ====================

const cardItems: FeatureCard[] = [
  {
    title: "规划咨询",
    desc: "开始写作",
    icon: PenTool,
    enabled: true,
    color: "text-blue-500 dark:text-blue-400",
    bg: "bg-blue-500/10 dark:bg-blue-400/15",
  },
  {
    title: "调研写作",
    desc: "敬请期待",
    icon: FileText,
    enabled: false,
    color: "text-orange-500 dark:text-orange-400",
    bg: "bg-orange-500/10 dark:bg-orange-400/15",
  },
  {
    title: "会议发言",
    desc: "敬请期待",
    icon: MessageSquare,
    enabled: false,
    color: "text-green-500 dark:text-green-400",
    bg: "bg-green-500/10 dark:bg-green-400/15",
  },
  {
    title: "通知公告",
    desc: "敬请期待",
    icon: Bell,
    enabled: false,
    color: "text-purple-500 dark:text-purple-400",
    bg: "bg-purple-500/10 dark:bg-purple-400/15",
  },
];

const containerVariants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { staggerChildren: 0.12 },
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

// ==================== Helpers ====================

function normalizeRecord(raw: OutlineRecord): RecordItem {
  return {
    key: raw.id ?? raw.outline_id ?? raw.section_id ?? "",
    title:
      raw.article_title || raw.title || raw.section_title || "未命名",
    created_by: raw.created_by || raw.createdBy || raw.author || "-",
    updatedAt: raw.updated_at || raw.update_time || raw.updatedAt || "-",
    raw,
  };
}

// ==================== Component ====================

export default function ConsultDashboard() {
  const router = useRouter();
  const { user } = useAuth();
  const username = user?.username;
  const [page, setPage] = useState(1);
  const pageSize = 10;
  const { data, isLoading } = useConsultRecentRecords(username, page, pageSize);

  const records: RecordItem[] = useMemo(() => {
    const items: OutlineRecord[] = data?.data ?? [];
    return items.map(normalizeRecord);
  }, [data]);

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const handleCardClick = (card: FeatureCard) => {
    if (!card.enabled) return;
    router.push(`/consult/new?cardType=${encodeURIComponent(card.title)}`);
  };

  const handleView = (record: RecordItem) => {
    router.push(`/consult/editor-tiptap?outlineId=${record.key}`);
  };

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <motion.div
        variants={containerVariants}
        initial="hidden"
        animate="visible"
        className="mx-auto w-full max-w-5xl px-6 py-12"
      >
        {/* Hero */}
        <motion.div variants={itemVariants} className="mb-10 text-center">
          <h1 className="text-3xl font-bold tracking-tight">AI 写作</h1>
          <p className="mt-3 text-muted-foreground">
            聚合多源知识库与调研录音素材，生成规范规划咨询方案。
          </p>
        </motion.div>

        {/* Feature Cards */}
        <motion.div
          variants={itemVariants}
          className="mb-12 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          {cardItems.map((card) => {
            const Icon = card.icon;
            return (
              <Card
                key={card.title}
                className={cn(
                  "group relative cursor-pointer transition-all duration-300",
                  card.enabled
                    ? "hover:border-primary/50 hover:shadow-lg hover:shadow-primary/5"
                    : "cursor-default opacity-60"
                )}
                onClick={() => handleCardClick(card)}
              >
                <CardHeader className="pb-2">
                  <div
                    className={cn(
                      "mb-2 flex h-10 w-10 items-center justify-center rounded-lg",
                      card.bg
                    )}
                  >
                    <Icon className={cn("h-5 w-5", card.color)} />
                  </div>
                  <CardTitle className="text-base">{card.title}</CardTitle>
                  <CardDescription>
                    {card.enabled ? (
                      <span className="flex items-center gap-1 text-primary">
                        {card.desc}
                        <span className="transition-transform duration-300 group-hover:translate-x-0.5">
                          &rarr;
                        </span>
                      </span>
                    ) : (
                      card.desc
                    )}
                  </CardDescription>
                </CardHeader>
              </Card>
            );
          })}
        </motion.div>

        {/* Recent Records */}
        <motion.div variants={itemVariants}>
          <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">最近记录</h3>
              {total > 0 && (
                <span className="text-xs text-muted-foreground">
                  共 {total} 条
                </span>
              )}
            </div>
          <Card className="mt-4">
                <CardContent className="p-0">
                  {isLoading ? (
                    <div className="space-y-3 p-6">
                      {Array.from({ length: 4 }).map((_, i) => (
                        <div
                          key={i}
                          className="h-12 w-full animate-pulse rounded-md bg-muted"
                        />
                      ))}
                    </div>
                  ) : records.length === 0 ? (
                    <div className="flex flex-col items-center gap-3 py-16 text-muted-foreground">
                      <PenTool className="h-10 w-10 opacity-30" />
                      <p className="text-sm">
                        暂无记录，开始你的第一篇 AI 写作
                      </p>
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full">
                        <thead>
                          <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                            <th className="w-20 px-6 py-3">序号</th>
                            <th className="px-6 py-3">任务文章标题</th>
                            <th className="hidden w-40 px-6 py-3 md:table-cell">
                              任务创建者
                            </th>
                            <th className="hidden w-48 px-6 py-3 lg:table-cell">
                              更新时间
                            </th>
                            <th className="w-24 px-6 py-3 text-center">
                              操作
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y">
                          {records.map((record, index) => (
                            <tr
                              key={record.key}
                              className="transition-colors hover:bg-muted/30"
                            >
                              <td className="px-6 py-3 text-sm text-muted-foreground">
                                {index + 1}
                              </td>
                              <td className="max-w-80 truncate px-6 py-3 text-sm font-medium">
                                {record.title}
                              </td>
                              <td className="hidden px-6 py-3 text-sm text-muted-foreground md:table-cell">
                                {record.created_by}
                              </td>
                              <td className="hidden px-6 py-3 text-sm text-muted-foreground lg:table-cell">
                                {record.updatedAt}
                              </td>
                              <td className="px-6 py-3 text-center">
                                <button
                                  className="text-sm text-primary hover:underline"
                                  onClick={() => handleView(record)}
                                >
                                  查看
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>
          {total > pageSize && (
            <div className="mt-4 flex items-center justify-center gap-1">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 1}
                onClick={() => setPage(page - 1)}
              >
                上一页
              </Button>
              {Array.from(
                { length: Math.min(totalPages, 5) },
                (_, i) => {
                  const start = Math.max(1, page - 2);
                  const end = Math.min(totalPages, start + 4);
                  const adjustedStart = Math.max(1, end - 4);
                  const n = adjustedStart + i;
                  if (n > end) return null;
                  return (
                    <Button
                      key={n}
                      variant={page === n ? "default" : "outline"}
                      size="sm"
                      onClick={() => setPage(n)}
                      className="h-8 w-8 p-0"
                    >
                      {n}
                    </Button>
                  );
                }
              )}
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </Button>
            </div>
          )}
        </motion.div>
      </motion.div>
    </div>
  );
}
