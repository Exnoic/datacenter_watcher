import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Dashboard } from "./Dashboard";
import { jsonResponse, makeNotification, makeSensor, makeServer } from "../test/fixtures";

function stubApi(overrides: Record<string, () => Response> = {}) {
  const routes: Record<string, () => Response> = {
    "/api/servers": () => jsonResponse([
      makeServer(),
      makeServer({ serial_number: "SN2", name: "db-1", health: "Critical", position: 1 }),
      makeServer({ serial_number: "SN3", name: "db-2", health: "Critical", position: 2 }),
      makeServer({ serial_number: "SN4", name: "db-3", health: "Warning", position: 3 }),
    ]),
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
    expect(within(await stat("Servers")).getByText("4")).toBeInTheDocument();
    expect(within(await stat("Not OK")).getByText("3")).toBeInTheDocument();
    expect(within(await stat("Hottest intake")).getByText("31.5°C")).toBeInTheDocument();
    expect(within(await stat("Room sensors")).getByText("1")).toBeInTheDocument();
  });

  it("counts 0 not-OK servers when all are healthy", async () => {
    stubApi({ "/api/servers": () => jsonResponse([makeServer(), makeServer({ serial_number: "SN2", name: "db-1", position: 1 }), makeServer({ serial_number: "SN3", name: "db-2", position: 2 })]) });
    render(<Dashboard />);
    await screen.findByText("web-1");
    const label = screen.getByText("Not OK");
    expect(within(label.parentElement!).getByText("0")).toBeInTheDocument();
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

  it("opens the sensor panel from a zone head and switches between server and sensor", async () => {
    stubApi();
    render(<Dashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /Front top/ }));
    expect(await screen.findByRole("complementary", { name: "Front top details" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("web-1").closest("button")!);
    expect(await screen.findByRole("complementary", { name: "web-1 details" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Front top details" })).not.toBeInTheDocument();
  });

  it("refetches after a panel save", async () => {
    stubApi({ "/api/servers/SN1": () => jsonResponse({}) });
    render(<Dashboard />);
    await userEvent.click((await screen.findByText("web-1")).closest("button")!);
    const fetchMock = vi.mocked(fetch);
    const before = fetchMock.mock.calls.filter(([u]) => u === "/api/servers").length;
    await userEvent.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(() => { expect(fetchMock.mock.calls.filter(([u]) => u === "/api/servers").length).toBeGreaterThan(before); });
  });

  it("closes the panel from its close button", async () => {
    stubApi();
    render(<Dashboard />);
    await userEvent.click((await screen.findByText("web-1")).closest("button")!);
    await userEvent.click(await screen.findByRole("button", { name: "Close panel" }));
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });
});
