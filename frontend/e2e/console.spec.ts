// Author: Animesh Kumar Dubey
// What people do in the console, in a real browser against the running platform. Every page is also
// checked against the WCAG rules and at the width of a phone, and the pictures of the README are taken.
import { readFileSync } from "node:fs";
import { createHmac } from "node:crypto";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import axe from "axe-core";

const REALM = JSON.parse(readFileSync(new URL("../../infra/keycloak/opspilot-realm.json", import.meta.url), "utf8"));
const KEYCLOAK = "http://localhost:8084";
let problems: string[] = [];

test.beforeEach(({ page, baseURL }) => {
  problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  // The content security policy reports here too.
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
  page.on("request", (request) => {
    const { origin, protocol } = new URL(request.url());
    if (protocol.startsWith("http") && ![baseURL, KEYCLOAK].includes(origin)) problems.push(`A request left for ${request.url()}`);
  });
});
test.afterEach(() => expect(problems).toEqual([]));

async function open(page: Page, person: string, path = "") {
  await page.goto(`/#/${path}`);
  await page.locator("#username").fill(person);
  await page.locator("#password").fill(REALM.users.find((user: { username: string }) => user.username === person).credentials[0].value);
  await page.locator("#kc-login").click();
  await expect(page.locator(".user-chip")).toContainText(person);
}

/** Breaks a service of the sandbox, or repairs all of them. */
async function control(request: APIRequestContext, what: "faults" | "calm", body = {}) {
  expect((await request.post(`http://localhost:8092/control/${what}`, { data: body })).ok()).toBe(true);
}

/** An alert from the company's own monitoring, signed like all of them. Returns the id of its incident. */
async function alert(request: APIRequestContext, service: string, name: string): Promise<string> {
  const path = "/api/v1/alerts";
  const at = Math.floor(Date.now() / 1000);
  const data = JSON.stringify({ service, name, severity: "WARNING", status: "FIRING", summary: `${name} on ${service}`, startedAt: new Date().toISOString() });
  const signature = createHmac("sha256", "local-estate-secret").update(`${at}.${path}.${data}`).digest("hex");
  const sent = await request.post(path, {
    data,
    headers: { "Content-Type": "application/json", "X-Source": "estate", "X-Signed-At": String(at), "X-Signature": signature, "Idempotency-Key": crypto.randomUUID() },
  });
  expect(sent.status()).toBe(202);
  return (await sent.json()).incidentId;
}

/** Signing out ends at the sign-in page, which then belongs to the next person. */
async function signOut(page: Page) {
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.locator("#username")).toBeVisible();
}

/** The WCAG rules, no sideways scrolling on a phone, and a picture at both widths. */
async function look(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(axe.source);
  const found = await page.evaluate(async () => {
    const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] });
    return violations.map((rule) => `${rule.id}: ${rule.nodes.map((node) => node.target).join(" | ")}`);
  });
  expect.soft(found, name).toEqual([]);
  await page.screenshot({ path: `e2e/artifacts/pictures/${name}.png` });
  await page.setViewportSize({ width: 390, height: 800 });
  const sticksOut = await page.evaluate(() => {
    const visible = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth <= visible) return [];
    return [...document.querySelectorAll("body *")].filter((part) => part.getBoundingClientRect().right > visible)
      .map((part) => `${part.tagName} ${part.getAttribute("class") ?? ""} ${part.textContent?.slice(0, 30)}`).slice(-8);
  });
  expect.soft(sticksOut, `${name} fits a phone`).toEqual([]);
  await page.screenshot({ path: `e2e/artifacts/pictures/${name}-phone.png` });
  await page.setViewportSize({ width: 1360, height: 900 });
}

test("the agents find a bad deployment, and two people take it back", async ({ page, browser, request }) => {
  test.setTimeout(480_000);
  await control(request, "calm");
  await control(request, "faults", { kind: "BAD_DEPLOY", service: "checkout-api" });
  await open(page, "ravi");
  await expect(page.locator(".metric-label").getByText("OPEN INCIDENTS")).toBeVisible();
  // The most serious one is on top, and one fault is one incident, however many services complain.
  await page.locator('a[href^="#/incidents/"]').first().click({ timeout: 120_000 });
  await expect(page.getByRole("heading", { name: "What the agents advise", exact: true })).toBeVisible({ timeout: 240_000 });
  await expect(page.getByText("Return checkout-api to the version before").first()).toBeVisible();
  await look(page, "incident");
  await page.getByRole("button", { name: "Try it in the sandbox" }).click();
  await expect(page.getByText("The simulation says that it helps")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("You asked for this, so somebody else has to approve it.")).toBeVisible();

  const other = await browser.newContext();
  const mona = await other.newPage();
  await open(mona, "mona", "approvals");
  await expect(mona.getByRole("button", { name: "Approve and run it" })).toBeVisible();
  await look(mona, "approvals");
  await mona.getByLabel("Note").fill("The errors began with this version.");
  await mona.getByRole("button", { name: "Approve and run it" }).click();
  await mona.getByRole("button", { name: "All of the last days" }).click();
  await expect(mona.getByText("Afterwards the service was well").first()).toBeVisible({ timeout: 180_000 });
  await other.close();
  // Nobody has to reload: the first person sees it too.
  await expect(page.getByText("Afterwards the service was well")).toBeVisible();
  await expect(page.getByText("mona approved")).toBeVisible();

  await page.goto("/#/evidence/checkout-api");
  await expect(page.getByRole("heading", { name: "checkout-api", exact: true })).toBeVisible();
  await expect(page.getByText("A dashed line is a deployment or a changed setting.")).toBeVisible();
  await page.getByLabel("Words in the line").fill("timeout");
  await page.getByLabel("In all services").check();
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.locator(".logs time").first()).toBeVisible();
  await look(page, "evidence");
  await page.getByRole("link", { name: "Agent runs" }).click();
  await expect(page.getByRole("table").first()).toBeVisible();
  await look(page, "agents");
});

test("a person takes an incident, stops all changes, and closes it", async ({ page, request }) => {
  const id = await alert(request, "notifications", `Browser-${Date.now()}`);
  await open(page, "ravi", `incidents/${id}`);
  await page.getByRole("button", { name: "I take it" }).click();
  await expect(page.locator("dd").getByText("ravi")).toBeVisible();
  await page.getByLabel("Write something down").fill("The queue was moved on purpose.");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.locator(".timeline").getByText("The queue was moved on purpose.")).toBeVisible();
  await page.goto("/#/");
  await page.getByLabel("Why").fill("Nothing may change during the sale");
  await page.getByRole("button", { name: "Stop all changes" }).click();
  await expect(page.getByRole("alert").getByText("Nothing may change during the sale")).toBeVisible();
  await expect(page.getByText("A platform admin can allow them again.")).toBeVisible();
  await page.goto(`/#/incidents/${id}`);
  await page.getByText("Close this incident").click();
  await page.getByLabel("How did it end").selectOption("FALSE_ALARM");
  await page.getByLabel("What should others know").fill("The queue was moved on purpose.");
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByRole("button", { name: "I take it" })).toHaveCount(0);
  await signOut(page);

  await open(page, "ada");
  await page.getByLabel("Why").fill("The sale is over");
  await page.getByRole("button", { name: "Allow changes again" }).click();
  await expect(page.getByRole("heading", { name: "Changes are allowed" })).toBeVisible();
  await look(page, "overview");
  await page.getByRole("link", { name: "Runbooks" }).click();
  await page.getByLabel("Short name").fill("RB-80");
  await page.getByLabel("Title").fill("The sale has begun");
  await page.getByLabel("Heading").fill("What to look at");
  await page.getByLabel("Text", { exact: true }).fill("Many more people than usual come at nine. Add replicas before that.");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("RB-80 is saved, and the agents use it from now on.")).toBeVisible();
  await look(page, "runbooks");
});

test("who notices when a service fails", async ({ page }) => {
  await open(page, "vera", "services/orders-db");
  await expect(page.getByRole("heading", { name: "When orders-db fails" })).toBeVisible();
  await expect(page.getByText("web-edge calls").first()).toBeVisible();
  await expect(page.getByText("A platform admin can change it.")).toBeVisible();
  await look(page, "services");
});

test("an auditor reads everything and changes nothing", async ({ page }) => {
  await open(page, "iris", "audit");
  await page.getByRole("button", { name: "Check the chain" }).click();
  await expect(page.getByText(/All [\d,]+ entries are as they were written/)).toBeVisible();
  await look(page, "audit");
  await page.getByRole("link", { name: "Reports" }).click();
  await expect(page.getByRole("table").first()).toBeVisible({ timeout: 90_000 });
  await look(page, "reports");
  await page.getByRole("link", { name: "Incidents" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What is going wrong");
  await look(page, "incidents");
});
