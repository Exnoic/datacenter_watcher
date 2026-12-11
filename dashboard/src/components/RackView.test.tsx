import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RackView } from "./RackView";
import { makeSensor, makeServer } from "../test/fixtures";

const temps = {
  servers: [{ id: "SN1", value: 24.04, timestamp: "t" }],
  sensors: [{ id: "S1", value: 21, timestamp: "t" }],
};

describe("RackView", () => {
  it("renders one rack per rack number, ordered by position within the rack", () => {
    render(
      <RackView
        servers={[
          makeServer({ serial_number: "B", name: "second", rack: 2, position: 1 }),
          makeServer({ serial_number: "A", name: "low", rack: 1, position: 5 }),
          makeServer({ serial_number: "C", name: "high", rack: 1, position: 2 }),
        ]}
        sensors={[]}
        temps={{ servers: [], sensors: [] }}
        onSelect={() => undefined}
      />,
    );
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Rack 1", "Rack 2"]);
    const names = screen.getAllByRole("button").map((b) => b.querySelector(".slot-name")?.textContent);
    expect(names).toEqual(["high", "low", "second"]);
  });

  it("shows server intake temperature, 1-based U position and zone sensor reading", () => {
    render(<RackView servers={[makeServer()]} sensors={[makeSensor()]} temps={temps} onSelect={() => undefined} />);
    expect(screen.getByText("24.0°C")).toBeInTheDocument();
    expect(screen.getByText("U1")).toBeInTheDocument();
    expect(screen.getByText("Front top")).toBeInTheDocument();
    expect(screen.getByText("21.0°C")).toBeInTheDocument();
  });

  it("shows n/a when there is no reading and falls back to a zone label", () => {
    render(
      <RackView servers={[makeServer()]} sensors={[makeSensor({ location: "" })]} temps={{ servers: [], sensors: [] }} onSelect={() => undefined} />,
    );
    expect(screen.getAllByText("n/a")).toHaveLength(2);
    expect(screen.getByText("Zone 1")).toBeInTheDocument();
  });

  it("marks the selected server and reports clicks", async () => {
    const onSelect = vi.fn();
    render(<RackView servers={[makeServer()]} sensors={[]} temps={temps} selection={{ kind: "server", id: "SN1" }} onSelect={onSelect} />);
    const slot = screen.getByRole("button", { pressed: true });
    await userEvent.click(slot);
    expect(onSelect).toHaveBeenCalledWith({ kind: "server", id: "SN1" });
  });

  it("makes the zone sensor selectable and marks it when selected", async () => {
    const onSelect = vi.fn();
    const { rerender } = render(<RackView servers={[makeServer()]} sensors={[makeSensor()]} temps={temps} onSelect={onSelect} />);
    const head = screen.getByRole("button", { name: /Front top/ });
    expect(head).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(head);
    expect(onSelect).toHaveBeenCalledWith({ kind: "sensor", id: "S1" });
    rerender(<RackView servers={[makeServer()]} sensors={[makeSensor()]} temps={temps} selection={{ kind: "sensor", id: "S1" }} onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: /Front top/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /web-1/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("does not confuse a server and a sensor that share an id", () => {
    render(
      <RackView servers={[makeServer({ serial_number: "X" })]} sensors={[makeSensor({ sensor_id: "X" })]} temps={temps}
        selection={{ kind: "sensor", id: "X" }} onSelect={() => undefined} />,
    );
    expect(screen.getAllByRole("button", { pressed: true })).toHaveLength(1);
    expect(screen.getByRole("button", { name: /web-1/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("renders only the legend when there are no servers", () => {
    render(<RackView servers={[]} sensors={[]} temps={{ servers: [], sensors: [] }} onSelect={() => undefined} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
