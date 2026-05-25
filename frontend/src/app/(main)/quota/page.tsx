"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import Link from "next/link";
import Cookies from "js-cookie";
import { ChevronLeft } from "lucide-react";
import { Spin } from "antd";

const QUOTA_APP_URL =
  process.env.NEXT_PUBLIC_QUOTA_APP_URL || "http://localhost:5173";

export default function QuotaPage() {
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(false);

  const sendToken = useCallback(() => {
    const token = Cookies.get("accessToken");
    if (token && iframeRef.current?.contentWindow) {
      let username = "";
      try {
        const payload = JSON.parse(atob(token.split(".")[1]));
        username = payload.username || "";
      } catch {}
      iframeRef.current.contentWindow.postMessage(
        { type: "QUOTA_AUTH_TOKEN", token, username },
        QUOTA_APP_URL
      );
    }
  }, []);

  // Proactively refresh token every 10 min
  useEffect(() => {
    sendToken();
    const interval = setInterval(sendToken, 10 * 60 * 1000);
    return () => clearInterval(interval);
  }, [sendToken]);

  // Handle messages from iframe
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== QUOTA_APP_URL) return;

      if (event.data?.type === "QUOTA_IFRAME_READY") {
        sendToken();
      }

      if (event.data?.type === "QUOTA_AUTH_EXPIRED") {
        sendToken();
      }

      if (event.data?.type === "QUOTA_LOGOUT") {
        window.location.href = "/login";
      }
    };

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [sendToken]);

  return (
    <div className="flex h-full flex-col">
      {/* Back button bar */}
      <div className="flex h-12 items-center border-b px-4">
        <Link
          href="/"
          className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors"
        >
          <ChevronLeft className="h-4 w-4" />
          <span className="font-medium">概预算</span>
        </Link>
      </div>

      {/* Iframe */}
      <div className="relative flex-1">
        {!loaded && !error && (
          <div className="absolute inset-0 flex items-center justify-center">
            <Spin size="large" tip="加载概预算系统..." />
          </div>
        )}
        {error && (
          <div className="absolute inset-0 flex items-center justify-center text-muted-foreground">
            概预算系统暂不可用，请确认服务已启动
          </div>
        )}
        <iframe
          ref={iframeRef}
          src={QUOTA_APP_URL}
          className={`h-full w-full border-0 ${loaded ? "block" : "hidden"}`}
          title="概预算定额匹配系统"
          allow="clipboard-read; clipboard-write"
          onLoad={() => setLoaded(true)}
          onError={() => setError(true)}
        />
      </div>
    </div>
  );
}
