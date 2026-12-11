import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ServerPanel } from "./ServerPanel";
import { jsonResponse, makeServer } from "../test/fixtures";
import type { LiveSensors } from "./types";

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

function stub({ sensors, history }: { sensors: () => Response; history: () => Response }) {
  const fn = vi.fn((url: string) => Promise.resolve(url.includes("/history") ? history() : sensors()));
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => {
  // jsdom does not implement scrollIntoView.
  Element.prototype.scrollIntoView = vi.fn();
});

describe("ServerPanel", () => {
  it("shows hardware facts immediately and live readings once loaded", async () => {
    stub({ sensors: () => jsonResponse(live), history: () => jsonResponse([]) });
    render(<ServerPanel server={makeServer({ position: 3 })} onClose={() => undefined} />);
    expect(screen.getByText("Loading live readings…")).toBeInTheDocument();
    expect(screen.getByText("Rack 1, U4, zone 1")).toBeInTheDocument();
    expect(await screen.findByText("Inlet")).toBeInTheDocument();
    expect(screen.getByText("25.0°C")).toBeInTheDocument();
    expect(screen.getByText("40 %")).toBeInTheDocument();
    expect(screen.getByText("9000 RPM")).toBeInTheDocument();
    expect(screen.getByText("n/a")).toBeInTheDocument();
    expect(screen.getByText("300 W")).toBeInTheDocument();
    expect(screen.getByText("N+1")).toBeInTheDocument();
  });

  it("shows the API's reason when live readings are unavailable, but still renders history", async () => {
    const points = [20, 30].map((value, i) => ({ timestamp: `t${i}`, value }));
    stub({ sensors: () => jsonResponse({ detail: "BMC unreachable" }, 502), history: () => jsonResponse(points) });
    render(<ServerPanel server={makeServer()} onClose={() => undefined} />);
    expect(await screen.findByText(/BMC unreachable/)).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /intake temperature/i })).toBeInTheDocument();
    expect(screen.getByText(/20\.0°C – 30\.0°C/)).toBeInTheDocument();
  });

  it("asks for more history when there are fewer than two numeric points", async () => {
    stub({
      sensors: () => jsonResponse(live),
      history: () => jsonResponse([{ timestamp: "t", value: 22 }, { timestamp: "t2", value: null }]),
    });
    render(<ServerPanel server={makeServer()} onClose={() => undefined} />);
    await screen.findByText("Inlet");
    expect(screen.getByText("Not enough history yet.")).toBeInTheDocument();
  });

  it("requests data for the given server and calls onClose", async () => {
    const fetchMock = stub({ sensors: () => jsonResponse(live), history: () => jsonResponse([]) });
    const onClose = vi.fn();
    render(<ServerPanel server={makeServer({ serial_number: "ABC" })} onClose={onClose} />);
    await waitFor(() => { expect(fetchMock).toHaveBeenCalledWith("/api/servers/ABC/sensors", undefined); });
    expect(fetchMock).toHaveBeenCalledWith("/api/servers/ABC/history?minutes=60", undefined);
    await userEvent.click(screen.getByRole("button", { name: "Close panel" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("stops polling after unmount", async () => {
    vi.useFakeTimers();
    const fetchMock = stub({ sensors: () => jsonResponse(live), history: () => jsonResponse([]) });
    const { unmount } = render(<ServerPanel server={makeServer()} onClose={() => undefined} />);
    await vi.advanceTimersByTimeAsync(0);
    const calls = fetchMock.mock.calls.length;
    unmount();
    await vi.advanceTimersByTimeAsync(60000);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });
});
