import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Notifications } from "./Notifications";
import { jsonResponse, makeNotification } from "../test/fixtures";

describe("Notifications", () => {
  it("shows an all-clear when there are no alerts", () => {
    render(<Notifications notifications={[]} onResolved={() => undefined} />);
    expect(screen.getByText(/all clear/i)).toBeInTheDocument();
  });

  it("groups by kind with counts and lists critical groups first", () => {
    render(
      <Notifications
        onResolved={() => undefined}
        notifications={[
          makeNotification({ id: 1, kind: "fan", severity: "warning", message: "fan slow" }),
          makeNotification({ id: 2, kind: "psu", severity: "critical", message: "psu dead" }),
          makeNotification({ id: 3, kind: "psu", severity: "warning", message: "psu hot" }),
        ]}
      />,
    );
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(["Power supply (2)", "Fans (1)"]);
  });

  it("falls back to the raw kind for unknown kinds and offers Resolve", () => {
    render(<Notifications onResolved={() => undefined} notifications={[makeNotification({ kind: "custom" })]} />);
    expect(screen.getByRole("heading", { name: "custom (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resolve" })).toBeInTheDocument();
  });

  it("has no Resolve button for poller-managed kinds", () => {
    render(<Notifications onResolved={() => undefined} notifications={[makeNotification({ kind: "airflow" })]} />);
    expect(screen.queryByRole("button", { name: "Resolve" })).not.toBeInTheDocument();
    expect(screen.getByText(/clears itself/i)).toBeInTheDocument();
  });

  it("resolves with an encoded key and notifies the parent", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);
    const onResolved = vi.fn();
    render(<Notifications onResolved={onResolved} notifications={[makeNotification({ kind: "custom", key: "a/b c" })]} />);
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    await waitFor(() => { expect(onResolved).toHaveBeenCalledOnce(); });
    expect(fetchMock).toHaveBeenCalledWith("/api/notification/a%2Fb%20c/resolve", expect.objectContaining({ method: "PUT" }));
  });

  it("shows the error and does not refresh when resolving fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "not found" }, 404)));
    const onResolved = vi.fn();
    render(<Notifications onResolved={onResolved} notifications={[makeNotification({ kind: "custom" })]} />);
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not found");
    expect(onResolved).not.toHaveBeenCalled();
  });
});
