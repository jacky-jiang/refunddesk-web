import { defineConfig } from "vite";

export default defineConfig(({ command }) => {
  const base = command === "build" ? "/refunddesk/" : "/";

  return {
    base,

    define: {
      __RD_API_BASE__: JSON.stringify(base + "api"),
    },

    server: {
      proxy: {
        "/api": {
          target: process.env.REFUNDDESK_API
            || "http://127.0.0.1:8000",
        },
      },
    },
  };
});