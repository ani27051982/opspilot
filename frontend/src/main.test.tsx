// Author: Animesh Kumar Dubey
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { auth, backend, overview, page, signIn } from "./test-backend";

vi.mock("keycloak-js", async () => ({ default: (await import("./test-backend")).FakeKeycloak }));

import { ticks } from "./charts";
import { useLive } from "./live";
import { day, left } from "./format";
import { columns } from "./Services";

it("signs in first and then shows the console", async () => {
  signIn();
  backend({ "GET /overview": [overview()], "GET /incidents": [page([])] });
  await act(() => import("./main"));
  expect(await screen.findByRole("heading", { name: "Incident intelligence" })).toBeVisible();
  expect(auth.init).toHaveBeenCalledWith(expect.objectContaining({ onLoad: "login-required", pkceMethod: "S256" }));
});

it("explains when the sign-in service is away", async () => {
  vi.resetModules();
  document.body.innerHTML = '<div id="root"></div>';
  auth.init.mockRejectedValueOnce(new Error("away"));
  await act(() => import("./main"));
  expect(await screen.findByText(/The sign-in service does not answer/)).toBeVisible();
});

it("picks round steps for an axis", () => {
  expect(ticks(0, 8)).toEqual([0, 2, 4, 6, 8]);
  expect(ticks(1_700_000, 9_100_000)).toEqual([2e6, 4e6, 6e6, 8e6]);
  expect(ticks(5, 5)).toEqual([5]);
});

it("drops an answer that belongs to another page and loads nothing without a path", async () => {
  let late: (value: unknown) => void = () => undefined;
  const api = backend({ "GET /a": [() => new Promise((done) => { late = done; })], "GET /b": [{ from: "b" }] });
  const { result, rerender } = renderHook(({ path }: { path: string | null }) => useLive<{ from: string }>(path), { initialProps: { path: "/a" as string | null } });
  await waitFor(() => expect(api.calls).toHaveLength(1));
  rerender({ path: "/b" });
  await waitFor(() => expect(result.current.data).toEqual({ from: "b" }));
  await act(async () => late({ from: "a" }));
  expect(result.current.data).toEqual({ from: "b" });
  rerender({ path: null });
  expect(result.current.data).toBeUndefined();
  await act(() => result.current.reload());
  expect(api.calls).toHaveLength(2);
});

it("keeps the newer answer when an older question is answered late", async () => {
  let late: (value: unknown) => void = () => undefined;
  const api = backend({ "GET /change": [() => new Promise((done) => { late = done; }), { status: "APPROVED" }] });
  const { result } = renderHook(() => useLive<{ status: string }>("/change"));
  await waitFor(() => expect(api.calls).toHaveLength(1));
  await act(() => result.current.reload());
  expect(result.current.data).toEqual({ status: "APPROVED" });
  await act(async () => late({ status: "WAITING_APPROVAL" }));
  expect(result.current.data).toEqual({ status: "APPROVED" });
});

it("shows the day of a report as it was counted, also west of Greenwich", () => {
  vi.stubEnv("TZ", "America/New_York");
  expect(new Date("2026-12-14T00:00:00Z").getDate()).toBe(13);
  expect(day("2026-12-14T00:00:00Z")).toBe("14 Dec 2026");
  vi.unstubAllEnvs();
});

it("puts services into columns, also when they call each other in a circle", () => {
  const service = (name: string) => ({ name, team: "t", tier: 1 });
  expect(columns({ services: ["a", "b", "c"].map(service), calls: [{ from: "a", to: "b" }, { from: "a", to: "c" }, { from: "b", to: "c" }] })).toEqual([["a"], ["b"], ["c"]]);
  expect(columns({ services: ["a", "b"].map(service), calls: [{ from: "a", to: "b" }, { from: "b", to: "a" }] }).flat().sort()).toEqual(["a", "b"]);
});

it("says when a time is over", () => {
  expect(left("2026-12-20T10:00:00Z", Date.parse("2026-12-20T10:01:00Z"))).toBe("Time is over");
  expect(left("2026-12-20T10:00:00Z", Date.parse("2026-12-20T07:55:00Z"))).toBe("2 h 5 min left");
});
