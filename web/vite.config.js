// Builds one file, static/orb/orb.js, that the existing page loads as a module (no hash: FastAPI serves it as is).
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../static/orb",
    emptyOutDir: false,                 // keeps perlin-noise.png
    rollupOptions: {
      input: "src/main.tsx",
      output: { entryFileNames: "orb.js", format: "es", inlineDynamicImports: true },
    },
  },
})
