import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "BACKEND_");
  const proxy = {
    "/api/v1": env.BACKEND_URL || "http://127.0.0.1:8000",
  };

  return {
    server: { host: "127.0.0.1", proxy },
    preview: { host: "127.0.0.1", proxy },
  };
});
