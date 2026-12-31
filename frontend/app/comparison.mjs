function sentences(items) {
  return new Set(items.flatMap(({ text }) => text.split(/(?<=[.!?])\s+|\n+/u))
    .map((line) => line.trim()).filter(Boolean));
}

export function comparePassages([first, second]) {
  const a = sentences(first);
  const b = sentences(second);
  if (!a.size || !b.size) return "Для сравнения нужны фрагменты из обоих документов.";
  const shared = [...a].filter((line) => b.has(line));
  const left = [...a].filter((line) => !b.has(line));
  const right = [...b].filter((line) => !a.has(line));
  if (!left.length && !right.length) return "Все найденные формулировки совпадают.";
  const summary = [
    "Совпадающих предложений в найденных фрагментах: " + shared.length + ".",
    "Только в первом: " + left.length + ". Только во втором: " + right.length + ".",
  ];
  const numbers = (lines) => [...new Set(lines.flatMap((line) => line.match(/\d+(?:[.,]\d+)?/g) || []))];
  const aNumbers = numbers([...a]);
  const bNumbers = numbers([...b]);
  const uniqueA = aNumbers.filter((n) => !bNumbers.includes(n));
  const uniqueB = bNumbers.filter((n) => !aNumbers.includes(n));
  if (uniqueA.length || uniqueB.length) {
    summary.push("Отличающиеся числа в первом: " + (uniqueA.slice(0, 8).join(", ") || "нет") +
      ". Во втором: " + (uniqueB.slice(0, 8).join(", ") || "нет") + ".");
  }
  return summary.join(" ");
}
