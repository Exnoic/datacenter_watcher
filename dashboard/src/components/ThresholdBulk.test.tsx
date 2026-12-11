import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse, makeSensor } from "../test/fixtures";
import { ThresholdBulk } from "./ThresholdBulk";

let puts: { url: string; body: unknown }[];
function stub() {
  puts = [];
  vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => {
    if (init?.method === "PUT") {
      const body = JSON.parse(init.body as string) as { ids: string[] };
      puts.push({ url, body });
      return Promise.resolve(jsonResponse({ updated: body.ids.length }));
    }
    if (url === "/api/sensors") return Promise.resolve(jsonResponse([makeSensor({ sensor_id: "T1", location: "Front top" }), makeSensor({ sensor_id: "T2", location: "Back" })]));
    if (url.startsWith("/api/config/servers?")) {
      return Promise.resolve(jsonResponse({ items: [
        { serial_number: "SN1", name: "web-1", ip: "10.0.0.1" }, { serial_number: "SN2", name: "web-2", ip: "10.0.0.2" },
      ], has_more: false }));
    }
    return Promise.reject(new Error(`unexpected ${url}`));
  }));
}

describe("ThresholdBulk", () => {
  it("sets one limit on several searched servers", async () => {
    stub();
    render(<ThresholdBulk />);
    expect(screen.getByRole("button", { name: "Set limit" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Search servers to set limits for"), "web");
    await userEvent.click(await screen.findByRole("checkbox", { name: /web-1/ }));
    await userEvent.click(await screen.findByRole("checkbox", { name: /web-2/ }));
    await userEvent.type(screen.getByLabelText("Alert above (°C)"), "28");
    await userEvent.click(screen.getByRole("button", { name: "Set limit" }));
    expect(await screen.findByText("2 servers now alert above 28°C.")).toBeInTheDocument();
    expect(puts).toEqual([{ url: "/api/servers/temp-threshold", body: { ids: ["SN1", "SN2"], threshold: 28 } }]);
  });

  it("resets room sensors to the default", async () => {
    stub();
    render(<ThresholdBulk />);
    await userEvent.selectOptions(screen.getByLabelText("Devices"), "sensors");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Front top/ }));
    await userEvent.click(screen.getByRole("button", { name: "Use default" }));
    expect(await screen.findByText("1 sensor now use the default limit.")).toBeInTheDocument();
    expect(puts).toEqual([{ url: "/api/sensors/temp-threshold", body: { ids: ["T1"], threshold: null } }]);
  });

  it("refuses an invalid limit", async () => {
    stub();
    render(<ThresholdBulk />);
    await userEvent.selectOptions(screen.getByLabelText("Devices"), "sensors");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Back/ }));
    await userEvent.type(screen.getByLabelText("Alert above (°C)"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Set limit" }));
    expect(screen.getByText("Limit must be between 10 and 60")).toBeInTheDocument();
    expect(puts).toEqual([]);
  });
});
