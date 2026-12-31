const common = new Set(["что", "такое", "как", "где", "для", "чем", "это", "или", "какие", "такой", "объясни", "расскажи", "про", "мне"]);

// Return a contiguous passage of the original, including the matching sentence when possible.
export function excerpt(text, question, limit = 340) {
  if (text.length <= limit) return text;
  const terms = new Set((question.toLowerCase().match(/[\p{L}\p{N}]{2,}/gu) || [])
    .filter((term) => !common.has(term)).slice(0, 16));
  const cnn = /св[её]рточн|(?:^|\s)cnn(?:\s|[?!.]|$)/iu.test(question);
  const words = [...text.matchAll(/[\p{L}\p{N}]+/gu)];
  const match = (cnn && words.find(([word]) => /^(cnn$|св[её]рточн)/iu.test(word))) ||
    words.find(([word]) => terms.has(word.toLowerCase()));
  const anchor = match?.index ?? 0;
  const prefix = text.slice(0, anchor);
  const boundary = Math.max(...[". ", "! ", "? ", "\n"].map((mark) => prefix.lastIndexOf(mark)));
  let start = boundary < 0 ? 0 : boundary + 1;
  if (anchor - start > limit / 3 || /^\s*ВВЕДЕНИЕ\s+$/u.test(prefix.slice(start))) start = anchor;
  // Legacy chunks can begin in the middle of a word.
  if (!start && /^[а-яёa-z]/u.test(text) && match && anchor > 0) start = anchor;
  const window = text.slice(start, start + limit);
  const sentence = [...window.matchAll(/[.!?](?=\s|$)/gu)].at(-1);
  const end = sentence ? sentence.index + 1 : 0;
  const cut = end > anchor - start ? end : window.lastIndexOf(" ");
  const length = start + limit >= text.length ? window.length : cut > anchor - start ? cut : window.length;
  return (start ? "…" : "") + window.slice(0, length).trim() + (start + length < text.length ? "…" : "");
}
