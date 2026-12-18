// Author: Animesh Kumar Dubey
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import App from "./App";

afterEach(cleanup);

describe("OpsPilot incident console", () => {
  it("shows an evidence-ranked investigation and safe action boundary", () => {
    render(<App />);
    expect(screen.getByRole("heading", { name: "Incident intelligence" })).toBeInTheDocument();
    expect(screen.getByText(/production changes require signed human approval/i)).toBeInTheDocument();
  });

  it("requires simulation before requesting approval", () => {
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Request approval" }));
    expect(screen.getByRole("status")).toHaveTextContent(/simulation required first/i);
    fireEvent.click(screen.getByRole("button", { name: "Run sandbox simulation" }));
    fireEvent.click(screen.getByRole("button", { name: "Request approval" }));
    expect(screen.getByRole("status")).toHaveTextContent(/awaiting second reviewer/i);
  });
});
