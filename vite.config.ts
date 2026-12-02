import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// /api/* goes to the Python backend (python3 -m backend.server, port 8000).
// If the backend is not running, the app works on the local model (header: LOCAL DEMO).
const api = { "/api": "http://127.0.0.1:8000" };

export default defineConfig({
  plugins: [react()],
  base: "./",
  server: { proxy: api },
  preview: { proxy: api }
});
