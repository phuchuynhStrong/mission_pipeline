// Editable Markdown doc helpers: allowlist, atomic writes, revision history,
// unified diff generation, and GFM checklist parsing/toggling. Node built-ins only.
import crypto from 'node:crypto';
import fsp from 'node:fs/promises';
import path from 'node:path';

const EDITABLE_MD_EXT = new Set(['.md', '.markdown', '.mdx']);
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const MAX_DIFF_LINES = 6000;

/**
 * Returns true only for human/shared Markdown artifacts (.md, .markdown, .mdx).
 * Never allows raw code files, diffs (.diff/.patch), HTML, JSON, or binary files.
 */
export function isEditableMarkdownPath(filePath) {
  if (typeof filePath !== 'string' || !filePath.trim()) return false;
  const base = path.basename(filePath);
  if (!base || base.startsWith('.git')) return false;
  const ext = path.extname(base).toLowerCase();
  return EDITABLE_MD_EXT.has(ext);
}

/**
 * Atomically write UTF-8 text to filePath via a sibling temp file + rename.
 */
export async function writeFileAtomicUtf8(filePath, content) {
  const dir = path.dirname(filePath);
  await fsp.mkdir(dir, { recursive: true });
  const tmp = filePath + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, String(content), { encoding: 'utf8', flag: 'wx' });
    await fsp.rename(tmp, filePath);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

/**
 * Save a numbered revision copy under <home>/escalations/<itemId>.rev-<n>.md.
 */
export async function saveRevisionCopy(home, itemId, content) {
  if (typeof itemId !== 'string' || !ID_RE.test(itemId) || itemId.includes('..')) {
    throw new Error('bad item id for revision');
  }
  const escDir = path.join(home, 'escalations');
  await fsp.mkdir(escDir, { recursive: true });
  let existing = [];
  try {
    existing = await fsp.readdir(escDir);
  } catch {
    existing = [];
  }
  const prefix = itemId + '.rev-';
  let maxRev = 0;
  for (const name of existing) {
    if (!name.startsWith(prefix) || !name.endsWith('.md')) continue;
    const numStr = name.slice(prefix.length, -3);
    if (/^\d+$/.test(numStr)) {
      const n = Number(numStr);
      if (n > maxRev) maxRev = n;
    }
  }
  // Retry loop in case of concurrent revision creation
  for (let attempt = 0; attempt < 20; attempt++) {
    const rev = maxRev + 1 + attempt;
    const file = `${itemId}.rev-${rev}.md`;
    const fullPath = path.join(escDir, file);
    try {
      await fsp.writeFile(fullPath, String(content), { encoding: 'utf8', flag: 'wx' });
      return { rev, file, path: fullPath };
    } catch (err) {
      if (err.code === 'EEXIST') continue;
      throw err;
    }
  }
  throw new Error('could not allocate revision file');
}

function splitLines(text) {
  if (!text) return [];
  const norm = String(text).replace(/\r\n/g, '\n');
  const lines = norm.split('\n');
  if (lines.length && lines[lines.length - 1] === '') lines.pop();
  return lines;
}

/**
 * Compute LCS edit operations between oldLines and newLines.
 * Uses prefix/suffix trimming + Myers-style DP for reasonable file sizes,
 * falling back to a single-hunk replacement for huge files.
 */
function diffLineOps(oldLines, newLines) {
  let start = 0;
  const minLen = Math.min(oldLines.length, newLines.length);
  while (start < minLen && oldLines[start] === newLines[start]) start++;

  let endOld = oldLines.length;
  let endNew = newLines.length;
  while (endOld > start && endNew > start && oldLines[endOld - 1] === newLines[endNew - 1]) {
    endOld--;
    endNew--;
  }

  const ops = [];
  for (let i = 0; i < start; i++) ops.push({ type: 'eq', line: oldLines[i] });

  const midOld = oldLines.slice(start, endOld);
  const midNew = newLines.slice(start, endNew);

  if (midOld.length === 0 && midNew.length === 0) {
    // identical
  } else if (midOld.length * midNew.length > MAX_DIFF_LINES * 400) {
    // Fallback for huge files to guarantee bounded memory/CPU
    for (const l of midOld) ops.push({ type: 'del', line: l });
    for (const l of midNew) ops.push({ type: 'add', line: l });
  } else {
    const n = midOld.length;
    const m = midNew.length;
    const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) {
      const row = dp[i];
      const next = dp[i + 1];
      const oi = midOld[i];
      for (let j = m - 1; j >= 0; j--) {
        if (oi === midNew[j]) row[j] = next[j + 1] + 1;
        else row[j] = next[j] >= row[j + 1] ? next[j] : row[j + 1];
      }
    }
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (midOld[i] === midNew[j]) {
        ops.push({ type: 'eq', line: midOld[i] });
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        ops.push({ type: 'del', line: midOld[i] });
        i++;
      } else {
        ops.push({ type: 'add', line: midNew[j] });
        j++;
      }
    }
    while (i < n) ops.push({ type: 'del', line: midOld[i++] });
    while (j < m) ops.push({ type: 'add', line: midNew[j++] });
  }

  for (let i = endOld; i < oldLines.length; i++) ops.push({ type: 'eq', line: oldLines[i] });
  return ops;
}

/**
 * Generate a standard unified diff between oldText and newText.
 * Returns '' when there are no differences.
 */
export function computeUnifiedDiff(oldText, newText, { fromLabel = 'a/doc.md', toLabel = 'b/doc.md', contextLines = 3 } = {}) {
  const oldLines = splitLines(oldText);
  const newLines = splitLines(newText);
  if (oldLines.length === newLines.length && oldLines.every((l, idx) => l === newLines[idx])) {
    return '';
  }

  const ops = diffLineOps(oldLines, newLines);
  // Assign 1-based old/new line numbers to each op
  let oldLine = 1;
  let newLine = 1;
  const annotated = ops.map((op) => {
    const entry = { ...op, oldLine, newLine };
    if (op.type === 'eq') {
      oldLine++;
      newLine++;
    } else if (op.type === 'del') {
      oldLine++;
    } else {
      newLine++;
    }
    return entry;
  });

  // Collect change ranges expanded by contextLines
  const changeIndices = [];
  for (let i = 0; i < annotated.length; i++) {
    if (annotated[i].type !== 'eq') changeIndices.push(i);
  }
  if (changeIndices.length === 0) return '';

  const hunks = [];
  let hunkStart = Math.max(0, changeIndices[0] - contextLines);
  let hunkEnd = Math.min(annotated.length - 1, changeIndices[0] + contextLines);
  for (let k = 1; k < changeIndices.length; k++) {
    const idx = changeIndices[k];
    const s = Math.max(0, idx - contextLines);
    const e = Math.min(annotated.length - 1, idx + contextLines);
    if (s <= hunkEnd + 1) {
      hunkEnd = Math.max(hunkEnd, e);
    } else {
      hunks.push([hunkStart, hunkEnd]);
      hunkStart = s;
      hunkEnd = e;
    }
  }
  hunks.push([hunkStart, hunkEnd]);

  const out = [`--- ${fromLabel}`, `+++ ${toLabel}`];
  for (const [s, e] of hunks) {
    const slice = annotated.slice(s, e + 1);
    let oldCount = 0;
    let newCount = 0;
    for (const op of slice) {
      if (op.type !== 'add') oldCount++;
      if (op.type !== 'del') newCount++;
    }
    const oStart = oldCount === 0 ? Math.max(0, slice[0].oldLine - 1) : slice[0].oldLine;
    const nStart = newCount === 0 ? Math.max(0, slice[0].newLine - 1) : slice[0].newLine;
    out.push(`@@ -${oStart},${oldCount} +${nStart},${newCount} @@`);
    for (const op of slice) {
      const prefix = op.type === 'eq' ? ' ' : op.type === 'del' ? '-' : '+';
      out.push(prefix + op.line);
    }
  }
  return out.join('\n') + '\n';
}

const CHECKBOX_RE = /^(\s*(?:[-*+]|\d+\.)\s+)\[([ xX])\](\s+.*|\s*)$/;
const FENCE_RE = /^\s*(```|~~~)/;

/**
 * Parse GFM task list items from Markdown text, ignoring fenced code blocks.
 * Returns { done, total, items: [{ line_index, checked, text, indent }] }.
 */
export function parseChecklist(markdownText) {
  if (typeof markdownText !== 'string' || !markdownText) {
    return { done: 0, total: 0, items: [] };
  }
  const lines = markdownText.split('\n');
  const items = [];
  let inFence = false;
  let fenceChar = '';
  let done = 0;

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i].replace(/\r$/, '');
    const fence = FENCE_RE.exec(rawLine);
    if (fence) {
      if (!inFence) {
        inFence = true;
        fenceChar = fence[1][0];
      } else if (fence[1][0] === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      continue;
    }
    if (inFence) continue;
    const m = CHECKBOX_RE.exec(rawLine);
    if (!m) continue;
    const checked = m[2].toLowerCase() === 'x';
    if (checked) done++;
    const indent = (m[1].match(/^\s*/) || [''])[0].length;
    items.push({
      line_index: i,
      checked,
      text: m[3].trim(),
      indent,
    });
  }
  return { done, total: items.length, items };
}

/**
 * Atomically toggle a single GFM checkbox at 0-based `lineIndex` without
 * reformatting any other line or changing line endings.
 */
export function toggleChecklistLine(markdownText, lineIndex, checked) {
  if (typeof markdownText !== 'string') {
    return { ok: false, error: 'invalid_content' };
  }
  if (!Number.isInteger(lineIndex) || lineIndex < 0) {
    return { ok: false, error: 'bad_line_index' };
  }
  if (typeof checked !== 'boolean') {
    return { ok: false, error: 'bad_checked' };
  }
  const parsed = parseChecklist(markdownText);
  const match = parsed.items.find((it) => it.line_index === lineIndex);
  if (!match) {
    return { ok: false, error: 'not_a_checkbox_line' };
  }
  const lines = markdownText.split('\n');
  const raw = lines[lineIndex];
  const hasCr = raw.endsWith('\r');
  const clean = hasCr ? raw.slice(0, -1) : raw;
  const m = CHECKBOX_RE.exec(clean);
  if (!m) return { ok: false, error: 'not_a_checkbox_line' };
  const mark = checked ? 'x' : ' ';
  const updatedLine = `${m[1]}[${mark}]${m[3]}${hasCr ? '\r' : ''}`;
  const changed = updatedLine !== raw;
  lines[lineIndex] = updatedLine;
  const content = lines.join('\n');
  const nextChecklist = parseChecklist(content);
  return { ok: true, content, changed, checklist: nextChecklist };
}

/**
 * Best-effort extraction of owner page metadata fields (e.g., risk: Low|Medium|High)
 * from YAML frontmatter or top-level bold/key lines.
 */
export function parseOwnerMetadata(markdownText) {
  if (typeof markdownText !== 'string' || !markdownText) return null;
  const out = {};
  const lines = markdownText.replace(/\r\n/g, '\n').split('\n');
  const limit = Math.min(lines.length, 60);
  for (let i = 0; i < limit; i++) {
    const l = lines[i].trim();
    const riskM = /^(?:\*\*)?risk(?:\*\*)?\s*:\s*(?:\*\*)?(Low|Medium|High)(?:\*\*)?\b/i.exec(l);
    if (riskM && !out.risk) {
      const v = riskM[1].toLowerCase();
      out.risk = v[0].toUpperCase() + v.slice(1);
    }
    const verdictM = /^(?:\*\*)?verdict(?:\*\*)?\s*:\s*(?:\*\*)?(clear|paused)(?:\*\*)?\b/i.exec(l);
    if (verdictM && !out.verdict) {
      out.verdict = verdictM[1].toLowerCase();
    }
  }
  return Object.keys(out).length ? out : null;
}
