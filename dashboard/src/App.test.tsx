import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "./test/fixtures";
import App from "./App";

beforeEach(() => { window.location.hash = ""; });

vi.mock("./components/Dashboard", () => ({ Dashboard: () => <p>dashboard stub</p> }));

function stubApi(opts: { signedIn: boolean }) {
  let signedIn = opts.signedIn;
  const fetchMock = vi.fn((url: string) => {
    if (url === "/api/auth/me") return Promise.resolve(signedIn ? jsonResponse({ username: "admin" }) : jsonResponse({ detail: "no" }, 401));
    if (url === "/api/auth/login") { signedIn = true; return Promise.resolve(jsonResponse({ username: "admin" })); }
    if (url === "/api/auth/logout") { signedIn = false; return Promise.resolve(new Response(null, { status: 204 })); }
    return Promise.resolve(jsonResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("switches between the dashboard and the configuration page when signed in", async () => {
  stubApi({ signedIn: true });
  render(<App />);
  expect(await screen.findByText("dashboard stub")).toBeInTheDocument();
  expect(screen.getByText("Signed in as admin")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Server configuration" }));
  expect(screen.getByRole("heading", { name: "Server configuration" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Server configuration" })).toHaveAttribute("aria-current", "page");
  await userEvent.click(screen.getByRole("link", { name: "Dashboard" }));
  expect(await screen.findByText("dashboard stub")).toBeInTheDocument();
});

it("opens the server and sensor pages from a deep link and goes back to the rack", async () => {
  stubApi({ signedIn: true });
  window.location.hash = "#/servers/SN1";
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Unknown server" })).toBeInTheDocument();
  expect(screen.queryByText("dashboard stub")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "← Back to rack" }));
  expect(await screen.findByText("dashboard stub")).toBeInTheDocument();
  window.location.hash = "#/sensors/S1";
  expect(await screen.findByRole("heading", { name: "Unknown sensor" })).toBeInTheDocument();
});

it("shows only the login form until signed in, then can sign out", async () => {
  const fetchMock = stubApi({ signedIn: false });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  expect(screen.queryByText("dashboard stub")).not.toBeInTheDocument();
  expect(fetchMock).not.toHaveBeenCalledWith("/api/servers", expect.anything());
  expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Username"), " admin ");
  await userEvent.type(screen.getByLabelText("Password"), "secret");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("dashboard stub")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith("/api/auth/login", expect.objectContaining({
    method: "POST", body: JSON.stringify({ username: "admin", password: "secret" }),
  }));
  await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", { method: "POST" });
});

it("warns when sign-out fails on the server", async () => {
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(
    url === "/api/auth/me" ? jsonResponse({ username: "admin" })
      : url === "/api/auth/logout" ? jsonResponse({ detail: "db down" }, 500) : jsonResponse([]))));
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  expect(await screen.findByText(/Sign-out failed \(db down\)\. Your session may still be active/)).toBeInTheDocument();
});

it("lets the user retry when the API cannot be reached at startup", async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse({ detail: "boom" }, 500))
    .mockResolvedValue(jsonResponse({ username: "admin" }));
  vi.stubGlobal("fetch", fetchMock);
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Signed in as admin")).toBeInTheDocument();
});

it("shows an error and clears the password on a wrong login", async () => {
  vi.stubGlobal("fetch", vi.fn((url: string) =>
    Promise.resolve(url === "/api/auth/login" ? jsonResponse({ detail: "bad" }, 401) : jsonResponse({}, 401))));
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Username"), "admin");
  await userEvent.type(screen.getByLabelText("Password"), "nope");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Wrong username or password.")).toBeInTheDocument();
  expect(screen.getByLabelText("Password")).toHaveValue("");
});

it("returns to the login form when any API call is answered 401", async () => {
  let expired = false;
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url === "/api/auth/me") return Promise.resolve(jsonResponse({ username: "admin" }));
    if (url === "/api/ad-templates" && expired) return Promise.resolve(jsonResponse({ detail: "expired" }, 401));
    if (url === "/api/servers") { expired = true; }
    return Promise.resolve(jsonResponse([]));
  }));
  render(<App />);
  await userEvent.click(await screen.findByRole("link", { name: "Server configuration" }));
  expect(await screen.findByText("Your session has ended. Please sign in again.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Server configuration" })).not.toBeInTheDocument();
});

it("reports an unreachable API instead of the login form", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "boom" }, 500)));
  render(<App />);
  expect(await screen.findByText("Cannot reach the API: boom")).toBeInTheDocument();
});

it.each([
  [429, "7", "Too many attempts. Try again in 7 seconds."],
  [503, "1", "Too many attempts. Try again in 1 second."],
  [429, "soon", "Too many attempts."],
  [503, null, "Too many attempts."],
])("shows the wait time when login answers %i with Retry-After %s", async (status, retryAfter, expected) => {
  const headers: Record<string, string> = { "Content-Type": "application/json", ...(retryAfter === null ? {} : { "Retry-After": retryAfter }) };
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url === "/api/auth/login"
    ? new Response(JSON.stringify({ detail: "Too many attempts." }), { status, headers })
    : jsonResponse({}, 401))));
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Username"), "admin");
  await userEvent.type(screen.getByLabelText("Password"), "x");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText(expected)).toBeInTheDocument();
});
