import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "../test/fixtures";
import { TemplateManager } from "./TemplateManager";

const tpl = { id: 5, name: "Ops", groups: [{ name: "dc-ops", role: "Operator" as const }] };

it("creates a template", async () => {
  const fetchMock = vi.fn().mockResolvedValue(jsonResponse(tpl));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<TemplateManager templates={[]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "New template" }));
  await userEvent.type(screen.getByLabelText("Template name"), " Ops ");
  await userEvent.type(screen.getByLabelText("AD group 1"), "dc-ops");
  await userEvent.selectOptions(screen.getByLabelText("Role 1"), "Operator");
  await userEvent.click(screen.getByRole("button", { name: "Save template" }));
  expect(fetchMock).toHaveBeenCalledWith("/api/ad-templates", expect.objectContaining({
    method: "POST", body: JSON.stringify({ name: "Ops", groups: [{ name: "dc-ops", role: "Operator" }] }),
  }));
  expect(onChanged).toHaveBeenCalled();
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

it("edits and deletes an existing template", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse(tpl)).mockResolvedValueOnce(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<TemplateManager templates={[tpl]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit Ops" }));
  expect(screen.getByLabelText("AD group 1")).toHaveValue("dc-ops");
  await userEvent.click(screen.getByRole("button", { name: "Save template" }));
  expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/ad-templates/5", expect.objectContaining({ method: "PUT" }));
  await userEvent.click(screen.getByRole("button", { name: "Delete Ops" }));
  expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/ad-templates/5", { method: "DELETE" });
  expect(onChanged).toHaveBeenCalledTimes(2);
});

it("shows API errors", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "name taken" }, 409)));
  render(<TemplateManager templates={[tpl]} onChanged={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Delete Ops" }));
  expect(await screen.findByText("name taken")).toBeInTheDocument();
});
