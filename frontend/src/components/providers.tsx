"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider, useTheme } from "next-themes";
import { useState } from "react";
import { Toaster } from "@/components/ui/sonner";
import { ConfigProvider, theme as antdTheme } from "antd";

function AntdConfigProvider({ children }: { children: React.ReactNode }) {
  const { resolvedTheme } = useTheme();
  const isDark = resolvedTheme === "dark";

  return (
    <ConfigProvider
      theme={{
        algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
        token: {
          colorPrimary: "#6366f1",
          colorBgContainer: isDark ? "#1c1c1c" : "#ffffff",
          colorText: isDark ? "#fafafa" : "#0a0a0a",
          colorBorder: isDark ? "#27272a" : "#e4e4e7",
          colorBgElevated: isDark ? "#27272a" : "#ffffff",
          borderRadius: 8,
        },
        components: {
          Message: {
            contentBg: isDark ? "#27272a" : "#f4f4f5",
          },
        },
      }}
    >
      {children}
    </ConfigProvider>
  );
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60 * 1000,
            retry: 1,
          },
        },
      })
  );

  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      disableTransitionOnChange={false}
    >
      <QueryClientProvider client={queryClient}>
        <AntdConfigProvider>
          {children}
          <Toaster position="top-center" />
        </AntdConfigProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
