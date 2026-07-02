import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";

// Canonicalize the origin so single-tab detection always works. `localhost` and
// `127.0.0.1` are *different origins* to BroadcastChannel, so a tab opened at
// one couldn't see a tab at the other. The shortcut uses 127.0.0.1; send any
// stray localhost visit there too. Production only — the Vite dev server runs on
// localhost and must be left alone.
if (import.meta.env.PROD && location.hostname === "localhost") {
  location.replace(location.href.replace("//localhost", "//127.0.0.1"));
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
