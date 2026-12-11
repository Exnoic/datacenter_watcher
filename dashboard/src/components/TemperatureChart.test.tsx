import { fireEvent, render, screen } from "@testing-library/react";
import { TemperatureChart } from "./TemperatureChart";
import type { HistoryPoint } from "./types";

const TO = Date.parse("2026-12-11T12:00:00Z");
const point = (minAgo: number, value: number | null, min = value, max = value): HistoryPoint =>
  ({ timestamp: new Date(TO - minAgo * 60000).toISOString(), value, min, max });

describe("TemperatureChart", () => {
  it("asks for more history with fewer than two readings", () => {
    render(<TemperatureChart points={[point(1, 20), point(2, null)]} rangeMinutes={60} to={TO} label="Intake" threshold={32} />);
    expect(screen.getByText("Not enough history in this range yet.")).toBeInTheDocument();
  });

  it("describes the data, draws the alert line and a y axis that includes it", () => {
    render(<TemperatureChart points={[point(30, 20), point(0, 24)]} rangeMinutes={60} to={TO} label="Intake" threshold={32} />);
    expect(screen.getByRole("img", { name: "Intake temperature: 20.0°C to 24.0°C, latest 24.0°C" })).toBeInTheDocument();
    expect(screen.getByText("Alert 32°C")).toBeInTheDocument();
    expect(screen.getByTestId("alert-line")).toBeInTheDocument();
    expect(screen.getByText("35°")).toBeInTheDocument();
  });

  it("draws the line at the device's own limit, or none without one", () => {
    const pts = [point(30, 20), point(0, 24)];
    const own = render(<TemperatureChart points={pts} rangeMinutes={60} to={TO} label="Intake" threshold={26.5} />);
    expect(screen.getByText("Alert 26.5°C")).toBeInTheDocument();
    own.unmount();
    render(<TemperatureChart points={pts} rangeMinutes={60} to={TO} label="Intake" threshold={null} />);
    expect(screen.queryByTestId("alert-line")).not.toBeInTheDocument();
  });

  it("breaks the line at a missing reading instead of drawing across it", () => {
    const { container } = render(
      <TemperatureChart points={[point(40, 20), point(30, 21), point(20, null), point(10, 22), point(0, 23)]}
        rangeMinutes={60} to={TO} label="Intake" threshold={32} />);
    expect(container.querySelectorAll("path[stroke-width='2']")).toHaveLength(2);
  });

  it("shades the min-max band only for downsampled points", () => {
    const flat = render(<TemperatureChart points={[point(30, 20), point(0, 24)]} rangeMinutes={60} to={TO} label="x" threshold={32} />);
    expect(flat.queryByTestId("band")).not.toBeInTheDocument();
    flat.unmount();
    render(<TemperatureChart points={[point(60, 22, 20, 25), point(0, 23, 21, 27)]} rangeMinutes={1440} to={TO} label="x" threshold={32} />);
    expect(screen.getByTestId("band")).toBeInTheDocument();
  });

  it("shows a tooltip for the reading nearest the pointer and hides it on leave", () => {
    render(<TemperatureChart points={[point(60, 20), point(0, 30, 28, 31)]} rangeMinutes={60} to={TO} label="Intake" threshold={32} />);
    const chart = screen.getByRole("img");
    chart.getBoundingClientRect = () => ({ left: 0, width: 720, top: 0, height: 280, right: 720, bottom: 280, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.mouseMove(chart, { clientX: 700 });
    expect(screen.getByRole("status")).toHaveTextContent("30.0°C (28.0°C – 31.0°C)");
    fireEvent.mouseMove(chart, { clientX: 50 });
    expect(screen.getByRole("status")).toHaveTextContent("20.0°C");
    fireEvent.mouseLeave(chart);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
