import { parseRoute, routeHref, type Route } from "./route";

describe("route", () => {
  it.each<[string, Route]>([
    ["", { page: "dashboard" }],
    ["#/", { page: "dashboard" }],
    ["#/config", { page: "config" }],
    ["#/servers/SN1", { page: "server", id: "SN1" }],
    ["#/sensors/S%2F1", { page: "sensor", id: "S/1" }],
    ["#/servers/", { page: "dashboard" }],
    ["#/servers/%E0%A4%A", { page: "dashboard" }],
    ["#/nonsense/1", { page: "dashboard" }],
  ])("parses %j", (hash, route) => {
    expect(parseRoute(hash)).toEqual(route);
  });

  it("round-trips ids with special characters", () => {
    for (const route of [{ page: "server", id: "a b/c?#" }, { page: "sensor", id: "ä" }] as const) {
      expect(parseRoute(routeHref(route))).toEqual(route);
    }
  });
});
