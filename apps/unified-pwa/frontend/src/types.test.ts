import { describe, expect, it } from "vitest";
import { splitTitle } from "./types";

describe("splitTitle", () => {
  it("splits a paragraph title into headline and detail", () => {
    expect(splitTitle("家の照明の入れ替え：残りは処理券の購入と貼付")).toEqual({
      head: "家の照明の入れ替え",
      detail: "残りは処理券の購入と貼付",
    });
  });
  it("keeps a short title as-is", () => {
    expect(splitTitle("図書館の本を返す")).toEqual({
      head: "図書館の本を返す",
      detail: "",
    });
  });
});
