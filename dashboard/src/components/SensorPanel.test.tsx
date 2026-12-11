import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SensorPanel } from "./SensorPanel";
import { jsonResponse, makeSensor } from "../test/fixtures";

describe("SensorPanel", () => {
  it("shows the sensor and falls back to its id when it has no label", () => {
    const { rerender } = render(<SensorPanel sensor={makeSensor()} onClose={() => undefined} onSaved={() => undefined} />);
    expect(screen.getByRole("heading", { name: "Front top" })).toBeInTheDocument();
    expect(screen.getByText(/Room sensor S1 · 10\.0\.1\.1/)).toBeInTheDocument();
    rerender(<SensorPanel sensor={makeSensor({ location: "" })} onClose={() => undefined} onSaved={() => undefined} />);
    expect(screen.getByRole("heading", { name: "S1" })).toBeInTheDocument();
  });

  it("closes and saves through its callbacks", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);
    const onClose = vi.fn();
    const onSaved = vi.fn();
    render(<SensorPanel sensor={makeSensor()} onClose={onClose} onSaved={onSaved} />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(fetchMock).toHaveBeenCalledWith("/api/sensors/S1", expect.objectContaining({ method: "PATCH" }));
    expect(onSaved).toHaveBeenCalledOnce();
    await userEvent.click(screen.getByRole("button", { name: "Close panel" }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
