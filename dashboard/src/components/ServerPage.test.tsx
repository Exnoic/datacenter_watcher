import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ServerPage } from "./ServerPage";
import { jsonResponse, makeServer, makeSettings } from "../test/fixtures";
import { stubRoutes } from "../test/stubApi";
import type { HistoryPoint, LiveSensors } from "./types";

const ok = { state: "Enabled", health: "OK" };
const live: LiveSensors = {
  health: "OK",
  temperatures: [{ name: "Inlet", celsius: 25, context: "Intake", status: ok }],
  fans: [
    { name: "Fan1", reading: 40, units: "Percent", status: ok },
    { name: "Fan2", reading: 9000, units: "RPM", status: ok },
    { name: "Fan3", reading: null, units: null, status: ok },
  ],
  power_supplies: [{ name: "PSU1", output_watts: 300, status: ok }],
  redundancy: [{ name: "PSU redundancy", mode: "N+1", status: ok }],
};
const history = (values: number[]): HistoryPoint[] =>
  values.map((value, i) => ({ timestamp: new Date(Date.now() - (values.length - i) * 60000).toISOString(), value, min: value, max: value }));

function stub(extra: Record<string, () => Response> = {}) {
  return stubRoutes({
    "/api/servers": () => jsonResponse([makeServer({ position: 3 })]),
    "/api/sensors": () => jsonResponse([]),
    "/api/temperatures/latest": () => jsonResponse({ servers: [{ id: "SN1", value: 26.5, timestamp: "t" }], sensors: [] }),
    "/api/notifications": () => jsonResponse([]),
    "/api/settings": () => jsonResponse(makeSettings()),
    "/api/servers/SN1/sensors": () => jsonResponse(live),
    "/api/servers/SN1/history?minutes=1440": () => jsonResponse(history([20, 24])),
    ...extra,
  });
}

describe("ServerPage", () => {
  it("shows the server's details, current intake and a link back to the rack", async () => {
    stub();
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByRole("heading", { name: "web-1" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Back to rack" })).toHaveAttribute("href", "#/");
    expect(screen.getByText("Dell R740 · 10.0.0.1")).toBeInTheDocument();
    expect(screen.getByText("Rack 1, U4, zone 1")).toBeInTheDocument();
    expect(screen.getAllByText("26.5°C").length).toBeGreaterThan(0);
  });

  it("charts the last 24 hours by default and fetches another range when picked", async () => {
    const fetchMock = stub({ "/api/servers/SN1/history?minutes=10080": () => jsonResponse(history([21, 22, 23])) });
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByRole("img", { name: /Intake temperature: 20\.0°C to 24\.0°C/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "24h" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "7d" }));
    expect(await screen.findByRole("img", { name: /Intake temperature: 21\.0°C to 23\.0°C/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "7d" })).toHaveAttribute("aria-pressed", "true");
    expect(fetchMock).toHaveBeenCalledWith("/api/servers/SN1/history?minutes=10080", undefined);
  });

  it("summarises min, average and max of the range", async () => {
    stub();
    render(<ServerPage serial="SN1" />);
    const stats = (await screen.findByText("Average")).parentElement!;
    expect(within(stats).getByText("20.0°C")).toBeInTheDocument();
    expect(within(stats).getByText("22.0°C")).toBeInTheDocument();
    expect(within(stats).getByText("24.0°C")).toBeInTheDocument();
  });

  it("shows live readings, and the API's reason when they are unavailable, with history still charted", async () => {
    stub();
    const { unmount } = render(<ServerPage serial="SN1" />);
    expect(await screen.findByText("Inlet")).toBeInTheDocument();
    expect(screen.getByText("40 %")).toBeInTheDocument();
    expect(screen.getByText("9000 RPM")).toBeInTheDocument();
    expect(screen.getByText("n/a")).toBeInTheDocument();
    expect(screen.getByText("300 W")).toBeInTheDocument();
    expect(screen.getByText("N+1")).toBeInTheDocument();
    unmount();

    stub({ "/api/servers/SN1/sensors": () => jsonResponse({ detail: "BMC unreachable" }, 502) });
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByText(/BMC unreachable/)).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Intake temperature/ })).toBeInTheDocument();
  });

  it("keeps the last chart and says so when a refresh of the history fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let fail = false;
    stub({ "/api/servers/SN1/history?minutes=1440": () => (fail ? jsonResponse({ detail: "db down" }, 500) : jsonResponse(history([20, 24]))) });
    render(<ServerPage serial="SN1" />);
    await screen.findByRole("img", { name: /Intake temperature/ });
    fail = true;
    await vi.advanceTimersByTimeAsync(30000);
    expect(await screen.findByText(/Could not refresh history: db down/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Intake temperature/ })).toBeInTheDocument();
  });

  it("prefills the edit form with the placement and reloads the server after a save", async () => {
    const fetchMock = stub({ "/api/servers/SN1": () => jsonResponse({}) });
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByLabelText("Slot (U)")).toHaveValue(4);
    const before = fetchMock.mock.calls.filter(([u]) => u === "/api/servers").length;
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => { expect(fetchMock.mock.calls.filter(([u]) => u === "/api/servers").length).toBeGreaterThan(before); });
  });

  it("says the server is unknown once the list has loaded without it", async () => {
    stub({ "/api/servers": () => jsonResponse([]) });
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByRole("heading", { name: "Unknown server" })).toBeInTheDocument();
    expect(await screen.findByText("No server with id SN1.")).toBeInTheDocument();
  });

  it("stops polling after unmount", async () => {
    vi.useFakeTimers();
    const fetchMock = stub();
    const { unmount } = render(<ServerPage serial="SN1" />);
    await vi.advanceTimersByTimeAsync(0);
    unmount();
    const calls = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(120000);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });

  it("draws the default limit, and the server's own limit once it has one", async () => {
    stub();
    const { unmount } = render(<ServerPage serial="SN1" />);
    expect(await screen.findByText("Alert 32°C")).toBeInTheDocument();
    unmount();
    stubRoutes({
      "/api/servers": () => jsonResponse([makeServer({ temp_threshold: 27 })]),
      "/api/sensors": () => jsonResponse([]),
      "/api/temperatures/latest": () => jsonResponse({ servers: [], sensors: [] }),
      "/api/notifications": () => jsonResponse([]),
      "/api/settings": () => jsonResponse(makeSettings()),
      "/api/servers/SN1/sensors": () => jsonResponse(live),
      "/api/servers/SN1/history?minutes=1440": () => jsonResponse(history([20, 24])),
    });
    render(<ServerPage serial="SN1" />);
    expect(await screen.findByText("Alert 27°C")).toBeInTheDocument();
    expect(screen.getByText("Own limit: 27°C.")).toBeInTheDocument();
  });

  it("draws no limit when temperature alerts are off", async () => {
    stub({ "/api/settings": () => jsonResponse(makeSettings({ temperature_enabled: false })) });
    render(<ServerPage serial="SN1" />);
    await screen.findByRole("img", { name: /Intake temperature/ });
    expect(screen.queryByTestId("alert-line")).not.toBeInTheDocument();
  });
});
