import { onUnauthorized } from "../api";
import { jsonResponse } from "../test/fixtures";
import { deleteTemplate, listJobs, generatePassword, submitJobs, updateTemplate } from "./configApi";

describe("configApi", () => {
  it("sends JSON bodies with the right method and url", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ id: 3, name: "t", groups: [] }));
    vi.stubGlobal("fetch", fetchMock);
    await updateTemplate(3, { name: "t", groups: [] });
    expect(fetchMock).toHaveBeenCalledWith("/api/ad-templates/3", expect.objectContaining({
      method: "PUT", body: JSON.stringify({ name: "t", groups: [] }),
    }));
  });

  it("deletes without parsing a body and surfaces errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse({ detail: "in use" }, 409)));
    await expect(deleteTemplate(1)).resolves.toBeUndefined();
    await expect(deleteTemplate(2)).rejects.toThrow("in use");
  });

  it("posts job requests and password generation", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse({ jobs: [], password: "pw" })));
    vi.stubGlobal("fetch", fetchMock);
    const req = { server_serials: ["A"], credential: { credential_id: 1 } };
    await submitJobs(req);
    expect(fetchMock).toHaveBeenCalledWith("/api/config-jobs", expect.objectContaining({ method: "POST", body: JSON.stringify(req) }));
    expect((await generatePassword(20)).password).toBe("pw");
    expect(fetchMock).toHaveBeenLastCalledWith("/api/credentials/generate-password",
      expect.objectContaining({ body: JSON.stringify({ length: 20 }) }));
  });
});

it("asks for a bounded job list", async () => {
  const fetchMock = vi.fn(() => Promise.resolve(jsonResponse([])));
  vi.stubGlobal("fetch", fetchMock);
  await listJobs();
  expect(fetchMock).toHaveBeenCalledWith("/api/config-jobs?limit=50", undefined);
});

it("sends the user back to login when a delete is answered 401", async () => {
  const listener = vi.fn();
  const off = onUnauthorized(listener);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "no session" }, 401)));
  await expect(deleteTemplate(1)).rejects.toThrow("no session");
  expect(listener).toHaveBeenCalledTimes(1);
  off();
});
