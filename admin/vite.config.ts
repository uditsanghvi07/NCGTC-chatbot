import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const API_TARGET = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@shared": path.resolve(__dirname, "../shared"),
    },
  },
  server: {
    host: true,
    port: 5173,
    strictPort: false,
    allowedHosts: true,
    proxy: {
      "/chat": {
        target: API_TARGET,
        changeOrigin: true,
        secure: false,
        xfwd: true,
        timeout: 0,
        proxyTimeout: 0,
      },
      "/admin": {
        target: API_TARGET,
        changeOrigin: true,
        secure: false,
        xfwd: true,
        timeout: 0,
        proxyTimeout: 0,
      },
      "/health": { target: API_TARGET, changeOrigin: true, secure: false, xfwd: true },
      "/docs": { target: API_TARGET, changeOrigin: true, secure: false },
      "/openapi.json": { target: API_TARGET, changeOrigin: true, secure: false },
    },
  },
  preview: {
    host: true,
    port: 5173,
    allowedHosts: true,
    proxy: {
      "/chat": { target: API_TARGET, changeOrigin: true },
      "/admin": { target: API_TARGET, changeOrigin: true },
      "/health": { target: API_TARGET, changeOrigin: true },
    },
  },
});
