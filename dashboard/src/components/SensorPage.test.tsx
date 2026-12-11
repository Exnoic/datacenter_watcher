import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SensorPage } from "./SensorPage";
import { jsonResponse, makeSensor, makeServer } from "../test/fixtures";
import { stubRoutes } from "../test/stubApi";

function stub(extra: Record<string, () => Response> = {}) {
  const now = Date.now();
  return stubRoutes({
    "/api/servers": () => jsonResponse([
      makeServer({ name: "low", position: 5 }),
      makeServer({ serial_number: "SN2", name: "high", position: 1 }),
      makeServer({ serial_number: "SN3", name: "elsewhere", zone: 2 }),
    ]),
    "/api/sensors": () => jsonResponse([makeSensor()]),
    "/api/temperatures/latest": () => jsonResponse({ servers: [], sensors: [{ id: "S1", value: 21.2, timestamp: "t" }] }),
    "/api/notifications": () => jsonResponse([]),
    "/api/sensors/S1/history?minutes=1440": () => jsonResponse([
      { timestamp: new Date(now - 120000).toISOString(), value: 20, min: 19, max: 21 },
      { timestamp: new Date(now - 60000).toISOString(), value: 22, min: 21, max: 23 },
    ]),
    ...extra,
  });
}

describe("SensorPage", () => {
  it("shows the sensor, its current reading and a chart from the sensor history endpoint", async () => {
    const fetchMock = stub();
    render(<SensorPage sensorId="S1" />);
    expect(await screen.findByRole("heading", { name: "Front top" })).toBeInTheDocument();
    expect(screen.getByText("Room sensor S1 · 10.0.1.1")).toBeInTheDocument();
    expect(screen.getAllByText("21.2°C").length).toBeGreaterThan(0);
    expect(await screen.findByRole("img", { name: /Air temperature: 19\.0°C to 23\.0°C/ })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/sensors/S1/history?minutes=1440", undefined);
  });

  it("lists the servers in its zone, ordered by position, linking to their pages", async () => {
    stub();
    render(<SensorPage sensorId="S1" />);
    await screen.findByRole("heading", { name: "Front top" });
    const links = screen.getAllByRole("link").filter((l) => l.getAttribute("href")?.startsWith("#/servers/"));
    expect(links.map((l) => l.textContent)).toEqual(["high", "low"]);
    expect(links[0]).toHaveAttribute("href", "#/servers/SN2");
  });

  it("falls back to the sensor id when there is no location, and refetches on a range change", async () => {
    const fetchMock = stub({
      "/api/sensors": () => jsonResponse([makeSensor({ location: "" })]),
      "/api/sensors/S1/history?minutes=43200": () => jsonResponse([]),
    });
    render(<SensorPage sensorId="S1" />);
    expect(await screen.findByRole("heading", { name: "S1" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "30d" }));
    expect(await screen.findByText("Not enough history in this range yet.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/sensors/S1/history?minutes=43200", undefined);
  });

  it("says the sensor is unknown when it is not in the list", async () => {
    stub({ "/api/sensors": () => jsonResponse([]) });
    render(<SensorPage sensorId="S1" />);
    expect(await screen.findByText("No sensor with id S1.")).toBeInTheDocument();
  });
});
