import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the API runs on :8000 (uvicorn); the production build is served behind nginx.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000" },
  },
  build: {
    target: "es2022",
    sourcemap: false,
    // The CSP has no data: source for fonts, so no asset may be inlined.
    assetsInlineLimit: 0,
  },
});
