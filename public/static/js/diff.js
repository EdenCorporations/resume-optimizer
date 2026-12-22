// Word-level comparison of one resume line with its new version (longest common subsequence).
// Returns the words of both sides. A kept word has the same `key` on each, which is what
// lets it travel from its old place to its new one.

const split = (text) => text.split(/\s+/).filter(Boolean);

export function compareWords(before, after) {
  const a = split(before);
  const b = split(after);
  const width = b.length + 1;
  const table = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i * width + j] = a[i] === b[j] ? table[(i + 1) * width + j + 1] + 1 : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
    }
  }
  const old = [];
  const fresh = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      const key = `k${i}`;
      old.push({ word: a[i++], kept: true, key });
      fresh.push({ word: b[j++], kept: true, key });
    } else if (j >= b.length || (i < a.length && table[(i + 1) * width + j] >= table[i * width + j + 1])) {
      old.push({ word: a[i], kept: false, key: `a${i++}` });
    } else {
      fresh.push({ word: b[j], kept: false, key: `b${j++}` });
    }
  }
  return { old, fresh };
}
