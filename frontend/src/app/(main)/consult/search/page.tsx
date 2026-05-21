"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { Search, Mic, Globe } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { toast } from "sonner";
import { searchEngineQuery } from "@/lib/api/consult";

export default function SearchEnginePage() {
  const [query, setQuery] = useState("");
  const router = useRouter();

  const handleSearch = async () => {
    if (!query.trim()) {
      toast.warning("搜索内容不能为空");
      return;
    }
    try {
      const data = await searchEngineQuery(query, 1, "general", "json");
      if (!data) {
        toast.error("搜索失败，请稍后重试");
        return;
      }
      router.push(
        `/consult/search/browse?q=${encodeURIComponent(query)}`
      );
    } catch {
      toast.error("搜索接口调用异常");
    }
  };

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <div className="mx-auto flex w-full max-w-3xl flex-col items-center px-6 pt-24">
        {/* Title */}
        <motion.h1
          initial={{ opacity: 0, y: -20 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-10 text-6xl font-bold"
          style={{ color: "#4c7dff" }}
        >
          Search DXY
        </motion.h1>

        {/* Search Box */}
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1 }}
          className="w-full max-w-xl"
        >
          <div className="relative">
            <Input
              placeholder="搜索..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSearch()}
              className="h-12 rounded-full border-gray-200 pl-5 pr-12 text-base shadow-lg transition-shadow focus-visible:ring-blue-400 dark:border-gray-700"
            />
            <button
              onClick={handleSearch}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-blue-500"
            >
              <Search className="h-5 w-5" />
            </button>
          </div>
        </motion.div>

        {/* Feature Cards */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
          className="mt-16 grid w-full max-w-2xl grid-cols-1 gap-6 md:grid-cols-2"
        >
          <Card className="flex flex-col items-center p-8 hover:border-primary/50">
            <Mic className="mb-6 h-10 w-10" style={{ color: "#1890ff" }} />
            <p className="mb-4 text-base" style={{ color: "#666" }}>
              音频转写，高效便捷
            </p>
            <Button
              size="lg"
              onClick={() => router.push("/consult/record")}
            >
              音频转写
            </Button>
            <p className="mt-5 text-sm" style={{ color: "#999" }}>
              支持多种音频格式，快速转写
            </p>
          </Card>

          <Card className="flex flex-col items-center p-8 hover:border-primary/50">
            <Globe className="mb-6 h-10 w-10" style={{ color: "#1890ff" }} />
            <p className="mb-4 text-base" style={{ color: "#666" }}>
              网页抓取，一键获取
            </p>
            <Button
              size="lg"
              onClick={() => router.push("/consult/search/webcatch")}
            >
              网页抓取
            </Button>
            <p className="mt-5 text-sm" style={{ color: "#999" }}>
              快速抓取网页内容，智能提取
            </p>
          </Card>
        </motion.div>
      </div>
    </div>
  );
}
