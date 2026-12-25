import { StrictMode, useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Spin } from "antd";
import "./index.css";
import "./agentPage.css";
import App from "./App.jsx";

function Root() {
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const isInIframe = window.self !== window.top;

    // Listen for token updates (both initial and refresh)
    const handler = (event) => {
      if (event.data?.type === "QUOTA_AUTH_TOKEN" && event.data.token) {
        localStorage.setItem("token", event.data.token);
        localStorage.setItem(
          "user",
          JSON.stringify({
            username: event.data.username || "iframe_user",
          })
        );
        if (!ready) setReady(true);
      }
    };

    window.addEventListener("message", handler);

    if (!isInIframe) {
      // Standalone mode — render immediately
      setReady(true);
      return () => window.removeEventListener("message", handler);
    }

    // Tell parent we're ready to receive
    window.parent.postMessage({ type: "QUOTA_IFRAME_READY" }, "*");

    // Timeout fallback — render after 8s even without token
    const timeout = setTimeout(() => {
      if (!ready) setReady(true);
    }, 8000);

    return () => {
      window.removeEventListener("message", handler);
      clearTimeout(timeout);
    };
  }, []);

  if (!ready) {
    return (
      <div
        style={{
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          height: "100vh",
        }}
      >
        <Spin size="large" tip="正在连接..." />
      </div>
    );
  }

  return (
    <StrictMode>
      <App />
    </StrictMode>
  );
}

createRoot(document.getElementById("root")).render(<Root />);
