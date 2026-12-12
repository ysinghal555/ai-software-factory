import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import "@coditas-ai/sunset-ui/styles.css"
import "@coditas-ai/sunset-ui/base.css"
import { SunsetProvider } from "@coditas-ai/sunset-ui"
import App from "./App.jsx"

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <SunsetProvider theme="light" canvas>
      <App />
    </SunsetProvider>
  </StrictMode>,
)
