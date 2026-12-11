import { render, screen } from "@testing-library/react";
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
       
      />,
    );
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Rack 1", "Rack 2"]);
    const names = screen.getAllByRole("link").map((b) => b.querySelector(".slot-name")?.textContent);
    expect(names).toEqual(["high", "low", "second"]);
  });

  it("shows server intake temperature, 1-based U position and zone sensor reading", () => {
    render(<RackView servers={[makeServer()]} sensors={[makeSensor()]} temps={temps} />);
    expect(screen.getByText("24.0°C")).toBeInTheDocument();
    expect(screen.getByText("U1")).toBeInTheDocument();
    expect(screen.getByText("Front top")).toBeInTheDocument();
    expect(screen.getByText("21.0°C")).toBeInTheDocument();
  });

  it("shows n/a when there is no reading and falls back to a zone label", () => {
    render(
      <RackView servers={[makeServer()]} sensors={[makeSensor({ location: "" })]} temps={{ servers: [], sensors: [] }} />,
    );
    expect(screen.getAllByText("n/a")).toHaveLength(2);
    expect(screen.getByText("Zone 1")).toBeInTheDocument();
  });

  it("links each server and zone sensor to its own page", () => {
    render(<RackView servers={[makeServer({ serial_number: "A/1" })]} sensors={[makeSensor()]} temps={temps} />);
    expect(screen.getByRole("link", { name: /web-1/ })).toHaveAttribute("href", "#/servers/A%2F1");
    expect(screen.getByRole("link", { name: /Front top/ })).toHaveAttribute("href", "#/sensors/S1");
  });

  it("renders only the legend when there are no servers", () => {
    render(<RackView servers={[]} sensors={[]} temps={{ servers: [], sensors: [] }} />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
