import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vite";

const API_TARGET = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000";

/**
 * Proxy /chat (including multipart document uploads) to FastAPI.
 * Long timeouts + streaming body so VS Code / Dev Tunnel port forwarding
 * can upload PDFs/CSVs through the shared widget URL alone.
 */
function apiProxy(): ProxyOptions {
  return {
    target: API_TARGET,
    changeOrigin: true,
    secure: false,
    // Forward client IP so rate limits / geo are not all "127.0.0.1" behind Vite.
    xfwd: true,
    // 0 = no timeout — large uploads + embed processing over a tunnel
    timeout: 0,
    proxyTimeout: 0,
    configure: (proxy) => {
      proxy.on("error", (err, _req, res) => {
        console.error("[vite proxy → API]", err.message);
        const serverRes = res as import("http").ServerResponse | undefined;
        if (serverRes && typeof serverRes.writeHead === "function" && !serverRes.headersSent) {
          try {
            serverRes.writeHead(502, { "Content-Type": "application/json" });
            serverRes.end(
              JSON.stringify({
                detail:
                  "API proxy error — is the backend running on port 8000? " + err.message,
              }),
            );
          } catch {
            /* ignore */
          }
        }
      });
    },
  };
}

/**
 * Same-origin Vite proxy so VS Code / Dev Tunnels port forwarding works with
 * a single shared URL (forward only this widget port — no separate API URL).
 */
const widgetRoot = path.resolve(__dirname);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    // One copy of React Router — admin/src + widget must share the same context
    // or useNavigate() throws "may be used only in the context of a <Router>".
    dedupe: ["react", "react-dom", "react-router-dom"],
    alias: {
      "@shared": path.resolve(__dirname, "../shared"),
      "@admin": path.resolve(__dirname, "../admin/src"),
      react: path.resolve(widgetRoot, "node_modules/react"),
      "react-dom": path.resolve(widgetRoot, "node_modules/react-dom"),
      "react-router-dom": path.resolve(widgetRoot, "node_modules/react-router-dom"),
    },
  },
  server: {
    host: true, // 0.0.0.0 — required for port forwarding
    port: 5174,
    strictPort: false,
    // Allow *.devtunnels.ms / github preview hosts when forwarding
    allowedHosts: true,
    fs: {
      allow: [path.resolve(__dirname, "..")],
    },
    proxy: {
      "/chat": apiProxy(),
      "/admin": apiProxy(),
      "/health": apiProxy(),
      "/docs": { target: API_TARGET, changeOrigin: true, secure: false },
      "/openapi.json": { target: API_TARGET, changeOrigin: true, secure: false },
    },
  },
  preview: {
    host: true,
    port: 5174,
    allowedHosts: true,
    proxy: {
      "/chat": apiProxy(),
      "/admin": apiProxy(),
      "/health": apiProxy(),
    },
  },
});
