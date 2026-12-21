const test = require("node:test");
const assert = require("node:assert/strict");
const { orderChronologically, paginate } = require("../app/static/js/history-pagination.js");

const readings = Array.from({ length: 21 }, (_, index) => ({
  id: String(index + 1).padStart(3, "0"),
  measured_at: new Date(Date.UTC(2026, 0, 1, 0, index)).toISOString()
}));

test("orders readings newest first with deterministic ordering for tied timestamps", () => {
  const tied = [
    { id: "b", measured_at: "2026-01-01T00:00:00Z" },
    { id: "a", measured_at: "2026-01-01T00:00:00Z" },
    { id: "c", measured_at: "2026-01-01T00:01:00Z" }
  ];
  assert.deepEqual(orderChronologically(tied).map(item => item.id), ["c", "a", "b"]);
});

test("returns no more than 10 rows and the correct final partial page", () => {
  const first = paginate(readings, 0);
  const third = paginate(readings, 2);
  assert.equal(first.entries.length, 10);
  assert.equal(first.totalPages, 3);
  assert.equal(third.entries.length, 1);
  assert.equal(third.entries[0].id, "021");
  assert.equal(third.page, 2);
});

test("handles empty results and clamps an out-of-range page after filters change", () => {
  assert.deepEqual(paginate([], 9), { page: 0, totalPages: 1, entries: [] });
  const result = paginate(readings.slice(0, 3), 8);
  assert.equal(result.page, 0);
  assert.equal(result.totalPages, 1);
  assert.equal(result.entries.length, 3);
});
