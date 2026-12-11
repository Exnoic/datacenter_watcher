import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "../test/fixtures";
import { TemplateManager } from "./TemplateManager";

const tpl = { id: 5, name: "Ops", groups: [{ name: "dc-ops", role: "Operator" as const }] };

it("creates a template, dropping blank groups", async () => {
  const fetchMock = vi.fn().mockResolvedValue(jsonResponse(tpl));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<TemplateManager templates={[]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "New template" }));
  await userEvent.type(screen.getByLabelText("Template name"), " Ops ");
  await userEvent.type(screen.getByLabelText("AD group 1"), "dc-ops");
  await userEvent.selectOptions(screen.getByLabelText("Role 1"), "Operator");
  await userEvent.click(screen.getByRole("button", { name: "Add group" }));
  expect(screen.getByLabelText("AD group 2")).toHaveValue("");
  await userEvent.click(screen.getByRole("button", { name: "Save template" }));
  expect(fetchMock).toHaveBeenCalledWith("/api/ad-templates", expect.objectContaining({
    method: "POST", body: JSON.stringify({ name: "Ops", groups: [{ name: "dc-ops", role: "Operator" }] }),
  }));
  expect(onChanged).toHaveBeenCalled();
});

it("removes a group from the form", async () => {
  render(<TemplateManager templates={[tpl]} onChanged={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit Ops" }));
  await userEvent.click(screen.getByRole("button", { name: "Add group" }));
  await userEvent.type(screen.getByLabelText("AD group 2"), "second");
  await userEvent.click(screen.getByRole("button", { name: "Remove group 1" }));
  expect(screen.queryByLabelText("AD group 2")).not.toBeInTheDocument();
  expect(screen.getByLabelText("AD group 1")).toHaveValue("second");
});

it("rejects an empty template without calling the API", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  render(<TemplateManager templates={[]} onChanged={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "New template" }));
  await userEvent.click(screen.getByRole("button", { name: "Save template" }));
  expect(screen.getByText("A template needs a name and at least one group.")).toBeInTheDocument();
  expect(fetchMock).not.toHaveBeenCalled();
});

it("edits a template", async () => {
  const fetchMock = vi.fn().mockResolvedValue(jsonResponse(tpl));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<TemplateManager templates={[tpl]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit Ops" }));
  expect(screen.getByLabelText("AD group 1")).toHaveValue("dc-ops");
  await userEvent.click(screen.getByRole("button", { name: "Save template" }));
  expect(fetchMock).toHaveBeenCalledWith("/api/ad-templates/5", expect.objectContaining({ method: "PUT" }));
  expect(onChanged).toHaveBeenCalledTimes(1);
});

it("asks for confirmation before deleting, and can back out", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<TemplateManager templates={[tpl]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "Delete Ops" }));
  expect(fetchMock).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Keep Ops" }));
  expect(screen.getByRole("button", { name: "Delete Ops" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Delete Ops" }));
  await userEvent.click(screen.getByRole("button", { name: "Confirm delete Ops" }));
  expect(fetchMock).toHaveBeenCalledWith("/api/ad-templates/5", { method: "DELETE" });
  expect(onChanged).toHaveBeenCalledTimes(1);
});

it("shows API errors on failed delete", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "name taken" }, 409)));
  render(<TemplateManager templates={[tpl]} onChanged={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Delete Ops" }));
  await userEvent.click(screen.getByRole("button", { name: "Confirm delete Ops" }));
  expect(await screen.findByText("name taken")).toBeInTheDocument();
});
