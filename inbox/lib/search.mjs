// Workspace search & Inkdrop-style qualifier parser for Factory Inbox.
// Node built-ins only. Never exposes file paths outside allowedMissionRoots.
import fsp from 'node:fs/promises';
import path from 'node:path';
import { isEditableMarkdownPath } from './doc_edit.mjs';

const MAX_ARTIFACT_SCAN_BYTES = 256 * 1024;
const SAFE_SEG = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;

function isInside(child, parent) {
  const rel = path.relative(parent, child);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

async function realOrNull(p) {
  try {
    return await fsp.realpath(p);
  } catch {
    return null;
  }
}

/**
 * Parse Inkdrop-style search query with qualifiers:
 *   station:<name>  repo:<slug>  status:<open|active|on_hold|answered|closed|delivery_failed>
 * Remaining tokens are returned in `terms` for free-text matching.
 */
export function parseSearchQuery(rawQuery) {
  const raw = typeof rawQuery === 'string' ? rawQuery.trim() : '';
  const stations = [];
  const repos = [];
  const statuses = [];
  const terms = [];

  if (!raw) return { raw: '', stations, repos, statuses, terms };

  // Tokenize supporting optional double-quoted phrases
  const tokens = [];
  let cur = '';
  let inQuote = false;
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (ch === '"') {
      inQuote = !inQuote;
      continue;
    }
    if (!inQuote && /\s/.test(ch)) {
      if (cur) {
        tokens.push(cur);
        cur = '';
      }
      continue;
    }
    cur += ch;
  }
  if (cur) tokens.push(cur);

  for (const tok of tokens) {
    const m = /^(station|repo|status):(.+)$/i.exec(tok);
    if (m) {
      const key = m[1].toLowerCase();
      const val = m[2].trim().toLowerCase();
      if (!val) continue;
      if (key === 'station') stations.push(val);
      else if (key === 'repo') repos.push(val);
      else if (key === 'status') statuses.push(val);
    } else {
      terms.push(tok.toLowerCase());
    }
  }
  return { raw, stations, repos, statuses, terms };
}

function extractMarkdownHeadings(text) {
  const headings = [];
  if (typeof text !== 'string' || !text) return headings;
  for (const line of text.split('\n')) {
    const m = /^#{1,4}\s+(.+)$/.exec(line.trim());
    if (m) headings.push(m[1].trim());
    if (headings.length >= 40) break;
  }
  return headings;
}

function matchesAllTerms(haystack, terms) {
  if (!terms.length) return true;
  const lower = haystack.toLowerCase();
  return terms.every((t) => lower.includes(t));
}

function scoreMatch(haystack, terms) {
  if (!terms.length) return 1;
  const lower = haystack.toLowerCase();
  let score = 0;
  for (const t of terms) {
    const idx = lower.indexOf(t);
    if (idx === -1) return 0;
    score += idx === 0 ? 10 : idx < 24 ? 6 : 3;
  }
  return score;
}

function itemMatchesStatus(item, statuses) {
  if (!statuses.length) return true;
  const st = String(item.status || 'open').toLowerCase();
  const triage = item.triage_status === 'on_hold' ? 'on_hold' : 'active';
  return statuses.some((want) => {
    if (want === 'on_hold') return triage === 'on_hold' && (st === 'open' || st === 'delivery_failed');
    if (want === 'active') return triage === 'active' && (st === 'open' || st === 'delivery_failed');
    return st === want;
  });
}

function itemMatchesStation(item, stations) {
  if (!stations.length) return true;
  const st = String(item.station || '').toLowerCase();
  const detailBase = typeof item.detail_path === 'string' ? path.basename(item.detail_path).toLowerCase() : '';
  return stations.some((want) => {
    if (st === want || st.includes(want)) return true;
    // Allow "station:owner_page" to match items whose detail_path is an owner_page or qa_confirm/review station
    if (want === 'owner_page' && (detailBase.includes('owner') || st === 'qa_confirm')) return true;
    if (want === 'advisor' && (st === 'escalation' || st === 'question')) return true;
    return false;
  });
}

/**
 * Search across inbox items, missions, and safe mission Markdown artifacts.
 */
export async function searchWorkspace({
  query = '',
  overviewData = {},
  home,
  allowedMissionRootsFn,
  limit = 40,
} = {}) {
  const parsed = parseSearchQuery(query);
  const results = [];
  const items = Array.isArray(overviewData.items) ? overviewData.items : [];
  const missions = Array.isArray(overviewData.missions) ? overviewData.missions : [];

  // Cache allowed roots per mission to avoid redundant stat/realpath calls
  const rootsCache = new Map();
  async function getRoots(slug, mid) {
    const key = `${slug || ''}/${mid || ''}`;
    if (rootsCache.has(key)) return rootsCache.get(key);
    const roots = allowedMissionRootsFn ? await allowedMissionRootsFn(home, slug, mid) : [];
    rootsCache.set(key, roots);
    return roots;
  }

  async function safeReadHeadings(filePath, slug, mid) {
    if (!isEditableMarkdownPath(filePath)) return [];
    const real = await realOrNull(filePath);
    if (!real) return [];
    const roots = await getRoots(slug, mid);
    if (!roots.some((r) => isInside(real, r))) return [];
    try {
      const st = await fsp.stat(real);
      if (!st.isFile() || st.size > MAX_ARTIFACT_SCAN_BYTES) return [];
      const text = await fsp.readFile(real, 'utf8');
      return extractMarkdownHeadings(text);
    } catch {
      return [];
    }
  }

  // 1. Search Inbox items
  for (const it of items) {
    if (!it || !it.id) continue;
    const repo = String(it.mission?.repo_slug || '').toLowerCase();
    if (parsed.repos.length && !parsed.repos.some((r) => repo === r || repo.includes(r))) continue;
    if (!itemMatchesStation(it, parsed.stations)) continue;
    if (!itemMatchesStatus(it, parsed.statuses)) continue;

    const detailName = typeof it.detail_path === 'string' && it.detail_path ? path.basename(it.detail_path) : '';
    let headings = [];
    if (parsed.terms.length && it.detail_path) {
      headings = await safeReadHeadings(it.detail_path, it.mission?.repo_slug, it.mission?.id);
    }
    const primary = `${it.mission?.ticket || ''} ${it.mission?.id || ''} ${it.mission?.title || ''} ${it.station || ''}`;
    const secondary = `${it.question || ''} ${detailName} ${headings.join(' ')}`;
    const full = `${primary} ${secondary}`;
    if (!matchesAllTerms(full, parsed.terms)) continue;

    const matchedHeading = parsed.terms.length
      ? headings.find((h) => parsed.terms.some((t) => h.toLowerCase().includes(t))) || null
      : null;

    const isOpen = it.status === 'open' || it.status === 'delivery_failed';
    const baseScore = (isOpen ? 50 : 10) + (it.pinned ? 20 : 0) + scoreMatch(primary, parsed.terms) * 2 + scoreMatch(secondary, parsed.terms);
    results.push({
      kind: 'item',
      id: it.id,
      title: it.mission?.ticket || it.mission?.id || it.id,
      subtitle: it.mission?.title || it.question || '',
      station: it.station || null,
      repo_slug: it.mission?.repo_slug || null,
      status: it.status || 'open',
      triage_status: it.triage_status === 'on_hold' ? 'on_hold' : 'active',
      pinned: it.pinned === true,
      checklist: it.checklist || null,
      snippet: matchedHeading ? `# ${matchedHeading}` : String(it.question || '').slice(0, 140),
      ref: { item_id: it.id, repo_slug: it.mission?.repo_slug || null, mission_id: it.mission?.id || null },
      _score: baseScore,
    });
  }

  // 2. Search Missions
  for (const m of missions) {
    if (!m || !m.id) continue;
    const repo = String(m.repo_slug || '').toLowerCase();
    if (parsed.repos.length && !parsed.repos.some((r) => repo === r || repo.includes(r))) continue;
    if (parsed.stations.length) {
      const stage = String(m.stage || '').toLowerCase();
      if (!parsed.stations.some((s) => stage === s || stage.includes(s))) continue;
    }
    if (parsed.statuses.length) {
      const mStatus = m.terminal ? 'closed' : 'open';
      if (!parsed.statuses.some((s) => s === mStatus || (s === 'active' && !m.terminal))) continue;
    }
    const primary = `${m.ticket || ''} ${m.id || ''} ${m.title || ''} ${m.repo_slug || ''}`;
    const secondary = `${m.stage || ''} ${m.note || ''}`;
    if (!matchesAllTerms(`${primary} ${secondary}`, parsed.terms)) continue;

    const baseScore = (!m.terminal ? 35 : 5) + scoreMatch(primary, parsed.terms) * 2 + scoreMatch(secondary, parsed.terms);
    results.push({
      kind: 'mission',
      id: `${m.repo_slug}/${m.id}`,
      title: m.ticket || m.id,
      subtitle: m.title || m.id,
      station: m.stage || null,
      repo_slug: m.repo_slug || null,
      status: m.terminal ? 'closed' : 'open',
      triage_status: null,
      pinned: false,
      snippet: m.note ? String(m.note).slice(0, 140) : `Stage: ${m.stage || 'unknown'}`,
      ref: { repo_slug: m.repo_slug, mission_id: m.id },
      _score: baseScore,
    });
  }

  // 3. Search safe Markdown artifacts under <home>/files/<repo_slug>/<mission_id>
  if (home && !parsed.statuses.includes('on_hold')) {
    const filesRoot = await realOrNull(path.join(home, 'files'));
    if (filesRoot) {
      for (const m of missions) {
        if (!m || !SAFE_SEG.test(String(m.repo_slug || '')) || !SAFE_SEG.test(String(m.id || ''))) continue;
        const repo = String(m.repo_slug).toLowerCase();
        if (parsed.repos.length && !parsed.repos.some((r) => repo === r || repo.includes(r))) continue;
        const mDir = await realOrNull(path.join(filesRoot, m.repo_slug, m.id));
        if (!mDir || !isInside(mDir, filesRoot)) continue;
        let entries;
        try {
          entries = await fsp.readdir(mDir, { withFileTypes: true });
        } catch {
          continue;
        }
        const roots = await getRoots(m.repo_slug, m.id);
        for (const ent of entries) {
          if (!ent.isFile() || !isEditableMarkdownPath(ent.name)) continue;
          if (parsed.stations.length) {
            const lowerName = ent.name.toLowerCase();
            const lowerStage = String(m.stage || '').toLowerCase();
            if (!parsed.stations.some((s) => lowerName.includes(s) || lowerStage === s || lowerStage.includes(s))) continue;
          }
          const fullPath = await realOrNull(path.join(mDir, ent.name));
          if (!fullPath || !roots.some((r) => isInside(fullPath, r))) continue;
          let headings = [];
          try {
            const st = await fsp.stat(fullPath);
            if (st.isFile() && st.size <= MAX_ARTIFACT_SCAN_BYTES) {
              headings = extractMarkdownHeadings(await fsp.readFile(fullPath, 'utf8'));
            }
          } catch {
            continue;
          }
          const hay = `${ent.name} ${m.ticket || ''} ${m.id} ${m.title || ''} ${headings.join(' ')}`;
          if (!matchesAllTerms(hay, parsed.terms)) continue;
          const matchedHeading = parsed.terms.length
            ? headings.find((h) => parsed.terms.some((t) => h.toLowerCase().includes(t))) || headings[0] || ''
            : headings[0] || '';
          results.push({
            kind: 'artifact',
            id: `${m.repo_slug}/${m.id}/${ent.name}`,
            title: ent.name,
            subtitle: `${m.ticket || m.id} · ${m.repo_slug}`,
            station: null,
            repo_slug: m.repo_slug,
            status: m.terminal ? 'closed' : 'open',
            triage_status: null,
            pinned: false,
            snippet: matchedHeading ? `# ${matchedHeading}` : '',
            ref: { repo_slug: m.repo_slug, mission_id: m.id, filename: ent.name },
            _score: (!m.terminal ? 25 : 5) + scoreMatch(`${ent.name} ${headings.join(' ')}`, parsed.terms) * 2,
          });
        }
      }
    }
  }

  results.sort((a, b) => b._score - a._score);
  const trimmed = results.slice(0, limit).map(({ _score, ...rest }) => rest);
  return { query: parsed.raw, parsed, results: trimmed };
}
