import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "../test/fixtures";
import { CredentialStore } from "./CredentialStore";

const cred = { id: 9, name: "ops-bmc", username: "root", created_at: "t" };

it("generates a password and saves the credential, then clears the form", async () => {
  const fetchMock = vi.fn((url: string) => Promise.resolve(
    url.endsWith("generate-password") ? jsonResponse({ password: "Gen#rated-Pw-123" }) : jsonResponse(cred, 201)));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<CredentialStore credentials={[]} onChanged={onChanged} />);
  await userEvent.type(screen.getByLabelText("Credential name"), " ops-bmc ");
  await userEvent.type(screen.getByLabelText("BMC username to store"), "root");
  await userEvent.click(screen.getByRole("button", { name: "Generate strong password" }));
  expect(await screen.findByLabelText("BMC password to store")).toHaveValue("Gen#rated-Pw-123");
  expect(screen.getByLabelText("BMC password to store")).toHaveAttribute("type", "text");
  await userEvent.click(screen.getByRole("button", { name: "Save credential" }));
  expect(fetchMock).toHaveBeenLastCalledWith("/api/credentials", expect.objectContaining({
    method: "POST", body: JSON.stringify({ name: "ops-bmc", username: "root", password: "Gen#rated-Pw-123" }),
  }));
  expect(onChanged).toHaveBeenCalled();
  expect(screen.getByLabelText("BMC password to store")).toHaveValue("");
  expect(screen.getByLabelText("Credential name")).toHaveValue("");
});

it("requires all fields", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  render(<CredentialStore credentials={[]} onChanged={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Save credential" }));
  expect(screen.getByText("Name, username and password are required.")).toBeInTheDocument();
  expect(fetchMock).not.toHaveBeenCalled();
});

it("shows a duplicate-name error and keeps the form", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "name exists" }, 409)));
  render(<CredentialStore credentials={[]} onChanged={vi.fn()} />);
  await userEvent.type(screen.getByLabelText("Credential name"), "a");
  await userEvent.type(screen.getByLabelText("BMC username to store"), "u");
  await userEvent.type(screen.getByLabelText("BMC password to store"), "p");
  await userEvent.click(screen.getByRole("button", { name: "Save credential" }));
  expect(await screen.findByText("name exists")).toBeInTheDocument();
  expect(screen.getByLabelText("Credential name")).toHaveValue("a");
});

it("deletes a stored credential only after confirmation", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  const onChanged = vi.fn();
  render(<CredentialStore credentials={[cred]} onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "Delete ops-bmc" }));
  expect(fetchMock).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Confirm delete ops-bmc" }));
  expect(fetchMock).toHaveBeenCalledWith("/api/credentials/9", { method: "DELETE" });
  expect(onChanged).toHaveBeenCalledTimes(1);
});
