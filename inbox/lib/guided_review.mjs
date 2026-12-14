// Guided Review artifact parser and real-diff coverage verifier. Node 24 built-ins only.
// Schema: guided-review/v1 (see inbox/CONTRACT.md).

export const GUIDED_REVIEW_SCHEMA = 'guided-review/v1';

/** Normalize a diff/review file path by stripping leading a/, b/, or ./. */
export function normalizeReviewPath(p) {
  if (typeof p !== 'string') return '';
  let s = p.trim();
  if (!s || s === '/dev/null') return '';
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    s = s.slice(1, -1);
  }
  s = s.replace(/^[ab]\//, '').replace(/^\.\//, '');
  return s;
}

/**
 * Parse unified diff text into per-file sections and hunks.
 * Supports `diff --git a/... b/...` headers as well as plain `---`/`+++` unified diffs.
 * Returns { files: [{ path, old_path, status, header_lines, hunks: [{ header, lines }], raw }], files_by_path }.
 */
export function parseUnifiedDiff(diffText) {
  const text = typeof diffText === 'string' ? diffText.replace(/\r\n/g, '\n') : '';
  const lines = text.split('\n');
  const files = [];
  let cur = null;
  let curHunk = null;

  function flushFile() {
    if (!cur) return;
    if (!cur.path && cur.old_path) cur.path = cur.old_path;
    if (cur.path) {
      cur.raw = [...cur.header_lines, ...cur.hunks.flatMap((h) => [h.header, ...h.lines])].join('\n');
      files.push(cur);
    }
    cur = null;
    curHunk = null;
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const gitM = /^diff --git\s+("?a\/[^"]+"?|a\/\S+)\s+("?b\/[^"]+"?|b\/\S+)/.exec(line);
    if (gitM) {
      flushFile();
      const oldP = normalizeReviewPath(gitM[1]);
      const newP = normalizeReviewPath(gitM[2]);
      cur = {
        path: newP || oldP,
        old_path: oldP || null,
        status: 'modified',
        header_lines: [line],
        hunks: [],
        raw: '',
      };
      continue;
    }

    // Plain unified diff without `diff --git` header
    if (!cur && line.startsWith('--- ') && i + 1 < lines.length && lines[i + 1].startsWith('+++ ')) {
      const oldRaw = line.slice(4).split('\t')[0].trim();
      const newRaw = lines[i + 1].slice(4).split('\t')[0].trim();
      const oldP = normalizeReviewPath(oldRaw);
      const newP = normalizeReviewPath(newRaw);
      cur = {
        path: newP || oldP,
        old_path: oldP || null,
        status: oldRaw === '/dev/null' ? 'added' : newRaw === '/dev/null' ? 'deleted' : 'modified',
        header_lines: [line, lines[i + 1]],
        hunks: [],
        raw: '',
      };
      i++; // consumed +++ line
      continue;
    }

    if (!cur) continue;

    if (line.startsWith('@@ ')) {
      curHunk = { header: line, lines: [] };
      cur.hunks.push(curHunk);
      continue;
    }

    if (curHunk) {
      // Check if a new plain unified diff file starts here
      if (line.startsWith('--- ') && i + 1 < lines.length && lines[i + 1].startsWith('+++ ')) {
        flushFile();
        i--; // reprocess on next iteration
        continue;
      }
      curHunk.lines.push(line);
      continue;
    }

    // File header metadata before first hunk
    cur.header_lines.push(line);
    if (line.startsWith('new file mode')) cur.status = 'added';
    else if (line.startsWith('deleted file mode')) cur.status = 'deleted';
    else if (line.startsWith('rename from ')) {
      cur.status = 'renamed';
      cur.old_path = normalizeReviewPath(line.slice('rename from '.length));
    } else if (line.startsWith('rename to ')) {
      cur.status = 'renamed';
      cur.path = normalizeReviewPath(line.slice('rename to '.length));
    } else if (line.startsWith('--- ')) {
      const oldRaw = line.slice(4).split('\t')[0].trim();
      if (oldRaw === '/dev/null') cur.status = 'added';
      else {
        const oldP = normalizeReviewPath(oldRaw);
        if (oldP) cur.old_path = oldP;
      }
    } else if (line.startsWith('+++ ')) {
      const newRaw = line.slice(4).split('\t')[0].trim();
      if (newRaw === '/dev/null') cur.status = 'deleted';
      else {
        const newP = normalizeReviewPath(newRaw);
        if (newP) cur.path = newP;
      }
    }
  }
  flushFile();

  // Deduplicate by normalized path (merge hunks if a file appears twice)
  const files_by_path = {};
  const merged = [];
  for (const f of files) {
    if (!files_by_path[f.path]) {
      files_by_path[f.path] = f;
      merged.push(f);
    } else {
      files_by_path[f.path].hunks.push(...f.hunks);
      files_by_path[f.path].raw += '\n' + f.raw;
    }
  }
  return { files: merged, files_by_path };
}

/**
 * Parse and validate a guided_review.json payload (string or object).
 * Returns { ok: true, review } or { ok: false, error }.
 */
export function parseGuidedReview(raw) {
  let obj = raw;
  if (typeof raw === 'string') {
    try {
      obj = JSON.parse(raw);
    } catch {
      return { ok: false, error: 'guided_review is not valid JSON' };
    }
  }
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
    return { ok: false, error: 'guided_review must be a JSON object' };
  }
  if (obj.schema !== GUIDED_REVIEW_SCHEMA) {
    return { ok: false, error: `unsupported schema: expected ${GUIDED_REVIEW_SCHEMA}` };
  }
  if (!Array.isArray(obj.sections)) {
    return { ok: false, error: 'guided_review.sections must be an array' };
  }

  const sections = [];
  for (let i = 0; i < obj.sections.length; i++) {
    const s = obj.sections[i];
    if (!s || typeof s !== 'object') {
      return { ok: false, error: `sections[${i}] must be an object` };
    }
    const id = typeof s.id === 'string' && s.id.trim() ? s.id.trim() : `section-${i + 1}`;
    const title = typeof s.title === 'string' && s.title.trim() ? s.title.trim() : `Section ${i + 1}`;
    const summary = typeof s.summary === 'string' ? s.summary.trim() : '';
    const rawFiles = Array.isArray(s.files) ? s.files : [];
    const files = [];
    for (let j = 0; j < rawFiles.length; j++) {
      const f = rawFiles[j];
      if (typeof f === 'string') {
        const np = normalizeReviewPath(f);
        if (np) files.push({ path: np, hunks: null, note: null });
      } else if (f && typeof f === 'object' && typeof f.path === 'string') {
        const np = normalizeReviewPath(f.path);
        if (!np) continue;
        const hunks = Array.isArray(f.hunks) ? f.hunks.map((x) => String(x)).filter(Boolean) : null;
        const note = typeof f.note === 'string' && f.note.trim() ? f.note.trim() : null;
        files.push({ path: np, hunks: hunks && hunks.length ? hunks : null, note });
      }
    }
    sections.push({ id, title, summary, files });
  }

  return {
    ok: true,
    review: {
      schema: GUIDED_REVIEW_SCHEMA,
      title: typeof obj.title === 'string' && obj.title.trim() ? obj.title.trim() : null,
      summary: typeof obj.summary === 'string' && obj.summary.trim() ? obj.summary.trim() : null,
      diff_path: typeof obj.diff_path === 'string' && obj.diff_path.trim() ? obj.diff_path.trim() : null,
      sections,
    },
  };
}

function filterHunks(diffFile, requestedHunks) {
  if (!diffFile) return [];
  if (!Array.isArray(requestedHunks) || requestedHunks.length === 0) return diffFile.hunks;
  const matched = diffFile.hunks.filter((h) =>
    requestedHunks.some((req) => h.header.includes(req) || req.includes(h.header)),
  );
  return matched.length ? matched : diffFile.hunks;
}

/**
 * Cross-check a parsed guided review against real unified diff text.
 * Returns coverage stats + enriched sections with scoped diff hunks.
 */
export function verifyGuidedReviewCoverage(review, diffText) {
  const parsed = parseUnifiedDiff(diffText || '');
  const diffPaths = parsed.files.map((f) => f.path);
  const diffSet = new Set(diffPaths);

  const mentioned = new Set();
  const coveredSet = new Set();
  const unknownSet = new Set();

  const sections = (review?.sections || []).map((sec) => ({
    ...sec,
    files: (sec.files || []).map((f) => {
      const p = normalizeReviewPath(f.path);
      mentioned.add(p);
      const diffFile = parsed.files_by_path[p] || null;
      if (diffFile) coveredSet.add(p);
      else if (p) unknownSet.add(p);
      return {
        ...f,
        path: p,
        in_diff: Boolean(diffFile),
        status: diffFile?.status || null,
        hunks_data: filterHunks(diffFile, f.hunks),
      };
    }),
  }));

  const covered_files = diffPaths.filter((p) => coveredSet.has(p));
  const uncovered_files = diffPaths.filter((p) => !coveredSet.has(p));
  const unknown_files = [...unknownSet];
  const uncovered_diffs = uncovered_files.map((p) => parsed.files_by_path[p]);

  return {
    total_diff_files: diffPaths.length,
    covered_files,
    uncovered_files,
    unknown_files,
    verified: uncovered_files.length === 0 && unknown_files.length === 0,
    sections,
    uncovered_diffs,
  };
}
