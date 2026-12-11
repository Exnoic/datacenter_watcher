import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "./test/fixtures";
import App from "./App";

vi.mock("./components/Dashboard", () => ({ Dashboard: () => <p>dashboard stub</p> }));

it("switches between the dashboard and the configuration page", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse([]))));
  render(<App />);
  expect(screen.getByText("dashboard stub")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Server configuration" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Server configuration" }));
  expect(screen.getByRole("heading", { name: "Server configuration" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Server configuration" })).toHaveAttribute("aria-current", "page");
});
