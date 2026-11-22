// Entry of the browser app (React, D48). Built by Vite into static/ui/ui.js + ui.css.
import { createRoot } from "react-dom/client"
import { App } from "./App"
import "./styles.css"

createRoot(document.getElementById("root")!).render(<App />)
