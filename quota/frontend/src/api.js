import axios from "axios";

const API_BASE = "/api";

const api = axios.create({
  baseURL: API_BASE,
  timeout: 60000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      const token = localStorage.getItem("token");
      localStorage.removeItem("token");
      localStorage.removeItem("user");

      const isInIframe = window.self !== window.top;
      if (isInIframe) {
        // Notify parent to refresh token, only if we had a token
        if (token) {
          window.parent.postMessage({ type: "QUOTA_AUTH_EXPIRED" }, "*");
        }
        return Promise.reject(error);
      }

      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

export default api;
