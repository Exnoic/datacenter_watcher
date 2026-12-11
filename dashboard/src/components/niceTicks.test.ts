import { niceTicks } from "./niceTicks";

describe("niceTicks", () => {
  it("lands on round numbers that cover the span", () => {
    expect(niceTicks(18, 40)).toEqual([15, 20, 25, 30, 35, 40]);
    expect(niceTicks(20.3, 21.1)).toEqual([20.2, 20.4, 20.6, 20.8, 21, 21.2]);
  });
});
