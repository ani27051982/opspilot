// Author: Animesh Kumar Dubey
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

window.CONSOLE_SETTINGS = { oidcUrl: "http://sso.unit", realm: "opspilot", clientId: "opspilot-console" };
window.scrollTo = () => undefined;
document.body.innerHTML = '<div id="root"></div>';
// Vitest runs without globals, so Testing Library cannot unmount between tests by itself.
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  window.location.hash = "";
});
