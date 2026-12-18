import assert from "node:assert/strict";
import test from "node:test";
import { excerpt } from "../app/excerpt.mjs";

test("short fragments are shown unchanged", () => {
  assert.equal(excerpt("  Точный текст.\n", "текст"), "  Точный текст.\n");
});

test("select one original passage around a Russian query", () => {
  const definition = "Вектор — это направленный отрезок.";
  const text = "Титульный лист. ".repeat(25) + definition + " Другой абзац. ".repeat(25);
  const shown = excerpt(text, "Что такое ВЕКТОР?", 76);
  assert.ok(shown.includes(definition));
  assert.ok(!shown.includes("Титульный"));
  assert.ok(text.includes(shown.slice(1, -1)));
  assert.ok(shown.startsWith("…") && shown.endsWith("…"));
});

test("a semantic match without exact terms still shows text from the fragment", () => {
  const text = "Первое предложение. " + "Продолжение ".repeat(40);
  const shown = excerpt(text, "сходство");
  assert.ok(shown.startsWith("Первое предложение."));
  assert.ok(text.startsWith(shown.slice(0, -1)));
  assert.ok(shown.length <= 341);
});
