// Builds the browser app (React, D48) into static/ui/: ui.js + ui.css with fixed names (FastAPI serves them as is;
// the page shell static/index.html adds ?v=<code version> so browsers never keep an old copy).
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../static/ui",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      input: "src/main.tsx",
      output: { entryFileNames: "ui.js", assetFileNames: "ui[extname]", format: "es", inlineDynamicImports: true },
    },
  },
})
