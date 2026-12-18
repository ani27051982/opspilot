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

  it("switches the investigation to the chosen incident and resets its actions", () => {
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Run sandbox simulation" }));
    fireEvent.click(screen.getByRole("button", { name: "Request approval" }));
    expect(screen.getByRole("button", { name: "Request approval" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /Consumer lag above threshold/ }));

    expect(screen.getByRole("heading", { level: 3, name: "Consumer lag above threshold" })).toBeInTheDocument();
    expect(screen.getByText(/INC-2838 · ledger-stream · started 22 min ago/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Consumer lag above threshold/ })).toHaveClass("row-active");
    expect(screen.getByRole("button", { name: /Checkout latency elevated/ })).not.toHaveClass("row-active");
    expect(screen.getByRole("status")).toHaveTextContent("Simulation: Not run · Not requested");
    expect(screen.getByRole("button", { name: "Request approval" })).toBeEnabled();
  });
});
