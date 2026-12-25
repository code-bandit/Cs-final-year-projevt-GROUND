// QA D-17: the sign-in screen, rendered with React's own test utilities (no extra packages).
import { act } from "react";
import { createRoot, Root } from "react-dom/client";
import { Simulate } from "react-dom/test-utils";
import App from "./App";
import { severityOf } from "./ui";

jest.mock("./MapView", () => ({ MapView: () => null, LEVEL_COLOUR: {} }));   // Leaflet needs a real browser

let box: HTMLDivElement;
let root: Root;
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const respond = (routes: Record<string, number>) =>
  jest.fn(async (url: string) => {
    const status = routes[url] ?? 404;
    return { ok: status < 300, status, statusText: String(status), json: async () => ({}) } as Response;
  }) as unknown as typeof fetch;

beforeEach(() => { box = document.createElement("div"); document.body.appendChild(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

async function signIn(status: number) {
  global.fetch = respond({ "/api/auth/me": 401, "/api/auth/login": status });
  await act(async () => { root.render(<App />); });
  await flush();
  expect(box.textContent).toContain("Sign in");
  const [user, pass] = Array.from(box.querySelectorAll("input"));
  act(() => { Simulate.change(user, { target: { value: "op" } as never }); });
  act(() => { Simulate.change(pass, { target: { value: "wrong" } as never }); });
  await act(async () => { Simulate.submit(box.querySelector("form")!); });
  await flush();
}

test("a wrong password says so", async () => {
  await signIn(401);
  expect(box.textContent).toContain("Wrong username or password.");
});

test("a locked account (429) says to wait, not that the password is wrong", async () => {
  await signIn(429);
  expect(box.textContent).toContain("Too many failed sign-ins");
  expect(box.textContent).not.toContain("Wrong username or password.");
});

test("unknown severities fall back to Watch", () => {
  expect(severityOf("red").name).toBe("Red");
  expect(severityOf("something-else").name).toBe("Watch");
});
