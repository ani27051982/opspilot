// Author: Animesh Kumar Dubey
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/manrope";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { keycloak } from "./api";
import { App } from "./App";
import "./style.css";

const root = createRoot(document.getElementById("root")!);
keycloak
  .init({ onLoad: "login-required", pkceMethod: "S256", checkLoginIframe: false })
  .then(() => root.render(<StrictMode><App /></StrictMode>))
  .catch(() => root.render(<p className="alone" role="alert">The sign-in service does not answer. Load the page again in a moment.</p>));
