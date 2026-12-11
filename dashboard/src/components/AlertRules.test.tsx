import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse, makeSettings } from "../test/fixtures";
import { AlertRules } from "./AlertRules";

let puts: unknown[];
function stub() {
  puts = [];
  vi.stubGlobal("fetch", vi.fn((_url: string, init?: RequestInit) => {
    if (init?.method === "PUT") {
      puts.push(JSON.parse(init.body as string));
      return Promise.resolve(jsonResponse(makeSettings({ ...(puts.at(-1) as object) })));
    }
    return Promise.resolve(jsonResponse(makeSettings()));
  }));
}

describe("AlertRules", () => {
  it("loads the current rules and saves the edited ones", async () => {
    stub();
    render(<AlertRules />);
    const limit = await screen.findByLabelText(/Default limit/);
    expect(limit).toHaveValue(32);
    await userEvent.clear(limit);
    await userEvent.type(limit, "29");
    await userEvent.click(screen.getByLabelText(/Airflow blockage alerts/));
    await userEvent.click(screen.getByRole("button", { name: "Save alert rules" }));
    expect(await screen.findByText(/Alert rules saved/)).toBeInTheDocument();
    expect(puts).toEqual([{ default_temp_threshold: 29, temperature_enabled: true, airflow_enabled: false, airflow_rise_delta: 3 }]);
  });

  it("validates before sending", async () => {
    stub();
    render(<AlertRules />);
    const delta = await screen.findByLabelText(/Airflow alert when/);
    await userEvent.clear(delta);
    await userEvent.type(delta, "0");
    await userEvent.click(screen.getByRole("button", { name: "Save alert rules" }));
    expect(screen.getByText("Airflow rise must be between 0.5 and 20")).toBeInTheDocument();
    await waitFor(() => { expect(puts).toEqual([]); });
  });

  it("reports a load failure", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ detail: "boom" }, 500))));
    render(<AlertRules />);
    expect(await screen.findByText("Cannot load alert rules: boom")).toBeInTheDocument();
  });
});
