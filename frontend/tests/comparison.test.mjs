import assert from "node:assert/strict";
import test from "node:test";
import { comparePassages } from "../app/comparison.mjs";

test("comparison separates shared statements and changed numbers", () => {
  const a = [{ text: "Общее. Цвет бирюзовый, число 47." }];
  const b = [{ text: "Общее. Цвет янтарный, число 83." }];
  assert.match(comparePassages([a,b]), /фрагментах: 1.*47.*83/);
  assert.match(comparePassages([a,a]), /совпадают/);
  assert.match(comparePassages([a,[]]), /обоих/);
});
