const test = require("node:test");
const assert = require("node:assert/strict");
const { makeDescription } = require("./transcript_summary.js");

test("chooses the longest caller sentence and ignores operator lines", () => {
  const transcript = [
    "==================================================",
    "Date/Time : 2026-12-10 10:00:00",
    "==================================================",
    "[10:00:01] OPERATOR: Namaste.",
    "[10:00:02] CALLER: Help.",
    "[10:00:03] CALLER: There was a road accident near the bridge. Two people need medical help.",
  ].join("\n");

  assert.equal(makeDescription(transcript), "There was a road accident near the bridge.");
});

test("returns the caller's full sentence in Devanagari", () => {
  const transcript = "[10:00:03] CALLER: पुल नजिक दुर्घटना भएको छ।";
  assert.equal(makeDescription(transcript), "पुल नजिक दुर्घटना भएको छ।");
});

test("returns an empty draft when there is no caller speech", () => {
  assert.equal(makeDescription("[10:00:03] OPERATOR: Are you safe?"), "");
});
