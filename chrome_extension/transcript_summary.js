(() => {
  function makeDescription(transcript) {
    const callerSentences = transcript
      .split(/\r?\n/)
      .map((line) => line.match(/^\[\d{2}:\d{2}:\d{2}\]\s*CALLER:\s*(.+)$/i)?.[1]?.trim())
      .filter(Boolean)
      .flatMap((line) => line.split(/(?<=[.!?।॥])\s+/u))
      .map((sentence) => sentence.replace(/\s+/g, " ").trim())
      .filter(Boolean);

    return callerSentences.sort((a, b) => b.length - a.length)[0] || "";
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { makeDescription };
  } else {
    globalThis.makeDescription = makeDescription;
  }
})();
