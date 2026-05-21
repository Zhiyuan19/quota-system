"use client";

import { useEffect, useMemo, useState, useCallback } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Search, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import { searchEngineQuery, favoriteSearchResult, getUserFavorites } from "@/lib/api/consult";

// ==================== Category Tabs ====================

const CATEGORIES = [
  { key: "general", label: "综合" },
  { key: "images", label: "图片" },
  { key: "videos", label: "视频" },
  { key: "news", label: "新闻" },
  { key: "maps", label: "地图" },
  { key: "music", label: "音乐" },
  { key: "it", label: "信息技术" },
  { key: "science", label: "科学" },
  { key: "files", label: "文件" },
  { key: "social", label: "社交媒体" },
];

// ==================== Helpers ====================

function formatParsedUrl(parsed: unknown): string {
  if (!Array.isArray(parsed) || parsed.length < 3) return "";
  const [protocol, host, path] = parsed as [string, string, string];
  const parts = (path || "").split("/").filter(Boolean);
  const crumbs = parts.length ? " > " + parts.join(" > ") : "";
  return `${protocol}://${host}${crumbs}`;
}

function formatDateTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const pad = (n: number) => (n < 10 ? `0${n}` : `${n}`);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

// ==================== Component ====================

export default function BrowsePage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const username = user?.username ?? "";

  const initialQuery = searchParams.get("q") || "";

  const [query, setQuery] = useState(initialQuery);
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  const [activeCat, setActiveCat] = useState("general");
  const [page, setPage] = useState(1);
  const [favoriteUrls, setFavoriteUrls] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);

  // Load favorites
  useEffect(() => {
    if (!username) return;
    getUserFavorites(username)
      .then((resp) => {
        const body = resp as Record<string, unknown>;
        if (body?.success && body?.favorites) {
          const urls = new Set<string>(
            (body.favorites as Array<{ url: string }>).map((f) => f.url)
          );
          setFavoriteUrls(urls);
        }
      })
      .catch(() => {});
  }, [username]);

  // Initial search
  useEffect(() => {
    if (initialQuery.trim()) {
      doSearch(1, "general", initialQuery);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery]);

  const doSearch = useCallback(
    async (nextPage: number, category?: string, searchQuery?: string) => {
      const q = searchQuery ?? query;
      if (!q.trim()) {
        toast.warning("搜索内容不能为空");
        return;
      }
      setLoading(true);
      try {
        const resp = await searchEngineQuery(q, nextPage, category || activeCat, "json");
        setData(resp as Record<string, unknown> | null);
      } catch {
        toast.error("搜索失败");
      } finally {
        setLoading(false);
      }
    },
    [query, activeCat]
  );

  const handleFavorite = useCallback(
    async (url: string, title: string, content: string, engine: string) => {
      if (!url || !username) return;
      try {
        const resp = await favoriteSearchResult(username, url, title, content, engine);
        const body = resp as Record<string, unknown> | null;
        if (body?.success) {
          const wasFavorited = favoriteUrls.has(url);
          setFavoriteUrls((prev) => {
            const next = new Set(prev);
            if (wasFavorited) next.delete(url);
            else next.add(url);
            return next;
          });
          toast.success(
            (body.message as string) || (wasFavorited ? "已取消收藏" : "已收藏")
          );
        }
      } catch {
        toast.error("操作失败");
      }
    },
    [favoriteUrls, username]
  );

  const results = useMemo(() => {
    const items: Array<Record<string, unknown>> =
      (data?.results as Array<Record<string, unknown>>) || [];
    return items;
  }, [data]);

  // Pagination
  const pageWindow = useMemo(() => {
    const windowSize = 10;
    const start = page <= 5 ? 1 : page - 4;
    const pages: number[] = [];
    for (let n = start; n < start + windowSize; n++) pages.push(n);
    return pages;
  }, [page]);

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <div className="mx-auto flex w-full max-w-4xl flex-col px-6 py-6">
        {/* Search Bar */}
        <div className="mb-4 flex items-center gap-3">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => router.push("/consult/search")}
            title="返回搜索主页"
          >
            <Search className="h-5 w-5 text-blue-500" />
          </Button>
          <div className="relative flex-1">
            <Input
              placeholder="搜索..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  setPage(1);
                  doSearch(1, "general");
                }
              }}
              className="h-10 rounded-full pr-16"
            />
            <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
              {query && (
                <button
                  onClick={() => setQuery("")}
                  className="p-1 text-gray-400 hover:text-gray-600"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
              <button
                onClick={() => {
                  setPage(1);
                  doSearch(1, "general");
                }}
                className="p-1 text-gray-400 hover:text-blue-500"
              >
                <Search className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Category Tabs */}
        <div className="mb-4 flex flex-wrap gap-1">
          {CATEGORIES.map((cat) => (
            <button
              key={cat.key}
              onClick={() => {
                setActiveCat(cat.key);
                setPage(1);
                doSearch(1, cat.key);
              }}
              className={`rounded-full px-4 py-1.5 text-sm transition-colors ${
                activeCat === cat.key
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>

        {/* Results */}
        <div className="min-h-0 flex-1">
          {loading ? (
            <div className="space-y-4 py-8">
              {Array.from({ length: 5 }).map((_, i) => (
                <div
                  key={i}
                  className="h-24 w-full animate-pulse rounded-lg bg-muted"
                />
              ))}
            </div>
          ) : results.length === 0 ? (
            <div className="py-16 text-center text-muted-foreground">
              {data ? "暂无搜索结果" : "请输入关键词搜索"}
            </div>
          ) : (
            <div className="space-y-4">
              {results.map((item, idx) => {
                const title = (item.title as string) || "";
                const url = (item.url as string) || "";
                const content = (item.content as string) || "";
                const published = formatDateTime(item.publishedDate as string);
                const engines: string[] = Array.isArray(item.engines)
                  ? (item.engines as string[])
                  : item.engine
                    ? [item.engine as string]
                    : [];
                const parsedUrl = formatParsedUrl(item.parsed_url);

                return (
                  <div
                    key={idx}
                    className="rounded-lg border bg-card p-4 transition-colors hover:bg-muted/30"
                  >
                    {parsedUrl && (
                      <p className="mb-1 text-xs text-muted-foreground">
                        {parsedUrl}
                      </p>
                    )}
                    {title && (
                      <h3 className="mb-1 text-base font-medium">
                        {url ? (
                          <a
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-blue-600 hover:underline dark:text-blue-400"
                          >
                            {title}
                          </a>
                        ) : (
                          title
                        )}
                      </h3>
                    )}
                    {published && (
                      <p className="mb-1 text-xs text-muted-foreground">
                        {published}
                      </p>
                    )}
                    {content && (
                      <p className="mb-2 text-sm text-muted-foreground line-clamp-3">
                        {content}
                      </p>
                    )}
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-muted-foreground">
                        {engines.join(", ")}
                      </span>
                      <button
                        onClick={() =>
                          handleFavorite(url, title, content, engines[0] || "")
                        }
                        className={`text-lg ${
                          favoriteUrls.has(url)
                            ? "text-yellow-500"
                            : "text-gray-300 hover:text-yellow-500"
                        }`}
                        title={favoriteUrls.has(url) ? "取消收藏" : "收藏"}
                      >
                        ★
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Pagination */}
        {results.length > 0 && (
          <div className="mt-6 flex items-center justify-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page === 1}
              onClick={() => {
                const prev = Math.max(1, page - 1);
                setPage(prev);
                doSearch(prev);
              }}
            >
              上一页
            </Button>
            {pageWindow.map((n) => (
              <Button
                key={n}
                variant={page === n ? "default" : "outline"}
                size="sm"
                onClick={() => {
                  setPage(n);
                  doSearch(n);
                }}
                className="h-8 w-8 p-0"
              >
                {n}
              </Button>
            ))}
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                const next = page + 1;
                setPage(next);
                doSearch(next);
              }}
            >
              下一页
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
