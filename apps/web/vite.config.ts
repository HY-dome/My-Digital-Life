import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    // MHR preview is a local development utility and is intentionally excluded from production output.
    rollupOptions: { input: "index.html" }
  },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
      "/mhr": {
        target: "http://127.0.0.1:8892",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/mhr/, "")
      }
    }
  }
});
