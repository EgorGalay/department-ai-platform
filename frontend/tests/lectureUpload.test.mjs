import assert from "node:assert/strict";
import test from "node:test";
import { isLecture, lectureSubject, uploadWithRetry } from "../app/lectureUpload.mjs";

test("manual subject and one or several lecture folders", () => {
  assert.equal(lectureSubject({}, "  ИЭ  "), "ИЭ");
  assert.equal(lectureSubject({ webkitRelativePath: "АГ/АГ11.doc" }, ""), "АГ");
  assert.equal(lectureSubject({ webkitRelativePath: "row/ИЭ/Гл.6.doc" }, "АГ"), "ИЭ");
  assert.equal(lectureSubject({ webkitRelativePath: "row/АГ/курс/АГ11.doc" }, ""), "АГ");
});

const busy = () => new Response(null, { status: 429, headers: { "Retry-After": "5" } });

test("retry a busy upload after the server delay", async () => {
  const queue = [busy(), new Response(null, { status: 201 })];
  const waits = [];
  const response = await uploadWithRetry(() => queue.shift(), (s) => assert.equal(s, 5),
    (ms) => waits.push(ms));
  assert.equal(response.status, 201);
  assert.deepEqual(waits, [5000]);
});

test("stop after two retries", async () => {
  let calls = 0;
  const response = await uploadWithRetry(() => { calls++; return busy(); }, () => {}, () => {});
  assert.equal(response.status, 429);
  assert.equal(calls, 3);
});

test("do not duplicate uploads after ambiguous failures", async () => {
  for (const status of [401, 429, 500, 503]) {
    const result = await uploadWithRetry(() => new Response(null, { status }), assert.fail);
    assert.equal(result.status, status);
  }
  await assert.rejects(uploadWithRetry(() => Promise.reject(new Error("offline")), assert.fail), /offline/);
});

test("bulk lecture selection excludes diploma folders and Word temporary files", () => {
  assert.ok(isLecture({ name: "Глава.PDF" }));
  assert.ok(isLecture({ name: "АГ11.doc" }));
  assert.ok(isLecture({ name: "Материалы.docx" }));
  assert.ok(!isLecture({ name: "Пример.docx", webkitRelativePath: "row/diploms/Пример.docx" }));
  assert.ok(!isLecture({ name: "~$АГ11.doc" }));
  assert.ok(!isLecture({ name: "lecture.pdf.zip" }));
});
