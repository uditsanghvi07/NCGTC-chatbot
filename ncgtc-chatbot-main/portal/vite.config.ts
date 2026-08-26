import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vite";

const API_TARGET = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000";

function apiProxy(): ProxyOptions {
  return {
    target: API_TARGET,
    changeOrigin: true,
    secure: false,
    xfwd: true,
    timeout: 0,
    proxyTimeout: 0,
    configure: (proxy) => {
      proxy.on("error", (err, _req, res) => {
        console.error("[portal vite proxy → API]", err.message);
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

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@shared": path.resolve(__dirname, "../shared"),
    },
  },
  server: {
    host: true,
    port: 5175,
    strictPort: false,
    allowedHosts: true,
    proxy: {
      "/chat": apiProxy(),
      "/health": apiProxy(),
    },
  },
  preview: {
    host: true,
    port: 5175,
    allowedHosts: true,
    proxy: {
      "/chat": apiProxy(),
      "/health": apiProxy(),
    },
  },
});
