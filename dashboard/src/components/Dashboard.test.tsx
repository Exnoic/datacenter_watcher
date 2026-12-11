import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Dashboard } from "./Dashboard";
import { jsonResponse, makeNotification, makeSensor, makeServer } from "../test/fixtures";

function stubApi(overrides: Record<string, () => Response> = {}) {
  const routes: Record<string, () => Response> = {
    "/api/servers": () => jsonResponse([makeServer(), makeServer({ serial_number: "SN2", name: "db-1", health: "Critical", position: 1 })]),
    "/api/sensors": () => jsonResponse([makeSensor()]),
    "/api/temperatures/latest": () =>
      jsonResponse({ servers: [{ id: "SN1", value: 24, timestamp: "t" }, { id: "SN2", value: 31.5, timestamp: "t" }], sensors: [] }),
    "/api/notifications": () => jsonResponse([makeNotification()]),
    "/api/servers/SN1/sensors": () => jsonResponse({ detail: "offline" }, 503),
    "/api/servers/SN1/history?minutes=60": () => jsonResponse([]),
    ...overrides,
  };
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(routes[url]?.() ?? new Response("", { status: 404 }))));
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

describe("Dashboard", () => {
  it("summarises servers, unhealthy count and hottest intake", async () => {
    stubApi();
    render(<Dashboard />);
    const stat = async (label: string) => (await screen.findByText(label)).parentElement!;
    await screen.findByText("web-1");
    expect(within(await stat("Servers")).getByText("2")).toBeInTheDocument();
    expect(within(await stat("Not OK")).getByText("1")).toBeInTheDocument();
    expect(within(await stat("Hottest intake")).getByText("31.5°C")).toBeInTheDocument();
    expect(within(await stat("Room sensors")).getByText("1")).toBeInTheDocument();
  });

  it("shows n/a for hottest intake when no readings exist", async () => {
    stubApi({ "/api/temperatures/latest": () => jsonResponse({ servers: [{ id: "SN1", value: null, timestamp: "t" }], sensors: [] }) });
    render(<Dashboard />);
    const label = await screen.findByText("Hottest intake");
    expect(within(label.parentElement!).getByText("n/a")).toBeInTheDocument();
  });

  it("shows a banner when the API is unreachable", async () => {
    stubApi({ "/api/servers": () => new Response("", { status: 500 }) });
    render(<Dashboard />);
    expect(await screen.findByText(/Cannot reach the API/)).toBeInTheDocument();
  });

  it("opens the side panel for a server and toggles it closed on second click", async () => {
    stubApi();
    render(<Dashboard />);
    const slot = (await screen.findByText("web-1")).closest("button")!;
    await userEvent.click(slot);
    expect(await screen.findByRole("complementary", { name: "web-1 details" })).toBeInTheDocument();
    await userEvent.click(slot);
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("closes the panel from its close button", async () => {
    stubApi();
    render(<Dashboard />);
    await userEvent.click((await screen.findByText("web-1")).closest("button")!);
    await userEvent.click(await screen.findByRole("button", { name: "Close panel" }));
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });
});
