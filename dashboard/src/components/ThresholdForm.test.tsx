import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse, makeSettings } from "../test/fixtures";
import { ThresholdForm } from "./ThresholdForm";

let puts: { url: string; body: unknown }[];
function stubPut(status = 200) {
  puts = [];
  vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit) => {
    puts.push({ url, body: JSON.parse(init.body as string) });
    return Promise.resolve(status === 200 ? jsonResponse({ updated: 1 }) : jsonResponse({ detail: "Unknown device: S9" }, status));
  }));
}

describe("ThresholdForm", () => {
  it("saves an own limit for the device", async () => {
    stubPut();
    const onSaved = vi.fn();
    render(<ThresholdForm kind="servers" id="S1" own={null} settings={makeSettings()} onSaved={onSaved} />);
    expect(screen.getByText("Uses the default limit.")).toBeInTheDocument();
    expect(screen.getByLabelText("Alert above (°C)")).toHaveAttribute("placeholder", "32 (default)");
    await userEvent.type(screen.getByLabelText("Alert above (°C)"), "27.5");
    await userEvent.click(screen.getByRole("button", { name: "Save limit" }));
    await waitFor(() => { expect(onSaved).toHaveBeenCalled(); });
    expect(puts).toEqual([{ url: "/api/servers/temp-threshold", body: { ids: ["S1"], threshold: 27.5 } }]);
  });

  it("goes back to the default with null, and only when it has its own limit", async () => {
    stubPut();
    const { rerender } = render(<ThresholdForm kind="sensors" id="T1" own={null} settings={makeSettings()} onSaved={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Use default" })).toBeDisabled();
    rerender(<ThresholdForm kind="sensors" id="T1" own={24} settings={makeSettings()} onSaved={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Use default" }));
    await waitFor(() => { expect(puts).toHaveLength(1); });
    expect(puts[0]).toEqual({ url: "/api/sensors/temp-threshold", body: { ids: ["T1"], threshold: null } });
  });

  it("rejects out-of-range and non-numeric limits without calling the API", async () => {
    stubPut();
    render(<ThresholdForm kind="servers" id="S1" own={null} settings={makeSettings()} onSaved={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Alert above (°C)"), "99");
    await userEvent.click(screen.getByRole("button", { name: "Save limit" }));
    expect(screen.getByText("Limit must be between 10 and 60")).toBeInTheDocument();
    expect(puts).toEqual([]);
  });

  it("shows the server's error", async () => {
    stubPut(404);
    render(<ThresholdForm kind="servers" id="S9" own={null} settings={null} onSaved={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Alert above (°C)"), "30");
    await userEvent.click(screen.getByRole("button", { name: "Save limit" }));
    expect(await screen.findByText("Unknown device: S9")).toBeInTheDocument();
  });

  it("says when temperature alerts are switched off", () => {
    render(<ThresholdForm kind="servers" id="S1" own={30} settings={makeSettings({ temperature_enabled: false })} onSaved={vi.fn()} />);
    expect(screen.getByText(/Own limit: 30°C\. Temperature alerts are switched off\./)).toBeInTheDocument();
  });
});
