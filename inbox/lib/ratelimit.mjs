// In-memory sliding-window per-IP rate limiter. Zero external dependencies.

export const DEFAULT_WINDOW_MS = 5 * 60 * 1000;
export const DEFAULT_MAX_ATTEMPTS = 10;
const MAX_TRACKED_KEYS = 5000;

/**
 * Resolve client IP from an incoming HTTP request.
 * Only trusts `X-Forwarded-For` when `trustProxy` is explicitly enabled (`TRUST_PROXY=1`).
 */
export function getClientIp(req, { trustProxy = process.env.TRUST_PROXY === '1' } = {}) {
  if (trustProxy) {
    const xff = req?.headers?.['x-forwarded-for'];
    if (typeof xff === 'string' && xff.trim()) {
      const first = xff.split(',')[0].trim();
      if (first) return first;
    }
  }
  return req?.socket?.remoteAddress || req?.connection?.remoteAddress || 'unknown';
}

/**
 * Create a sliding-window rate limiter.
 */
export function createRateLimiter({
  windowMs = DEFAULT_WINDOW_MS,
  maxAttempts = DEFAULT_MAX_ATTEMPTS,
  now = Date.now,
  trustProxy = process.env.TRUST_PROXY === '1',
} = {}) {
  const buckets = new Map();

  function pruneKey(key, nowMs) {
    const list = buckets.get(key);
    if (!list) return [];
    const cutoff = nowMs - windowMs;
    let i = 0;
    while (i < list.length && list[i] <= cutoff) i++;
    if (i > 0) list.splice(0, i);
    if (list.length === 0) buckets.delete(key);
    return list;
  }

  function evictIfNeeded(nowMs) {
    if (buckets.size <= MAX_TRACKED_KEYS) return;
    for (const key of buckets.keys()) {
      pruneKey(key, nowMs);
      if (buckets.size <= MAX_TRACKED_KEYS) break;
    }
  }

  function statusFor(key, nowMs) {
    const list = pruneKey(key, nowMs);
    const count = list.length;
    const limited = count >= maxAttempts;
    const retryAfterSec = limited && list.length > 0
      ? Math.max(1, Math.ceil((list[0] + windowMs - nowMs) / 1000))
      : 0;
    return {
      allowed: !limited,
      limited,
      count,
      remaining: Math.max(0, maxAttempts - count),
      retryAfterSec,
    };
  }

  return {
    getKey(req) {
      return getClientIp(req, { trustProxy });
    },

    /** Check current limit without recording a hit. */
    check(key) {
      return statusFor(key, now());
    },

    /** Record a hit only if allowed; returns `{ allowed, limited, count, remaining, retryAfterSec }`. */
    consume(key) {
      const nowMs = now();
      const st = statusFor(key, nowMs);
      if (st.limited) return st;
      evictIfNeeded(nowMs);
      let list = buckets.get(key);
      if (!list) {
        list = [];
        buckets.set(key, list);
      }
      list.push(nowMs);
      return {
        allowed: true,
        limited: false,
        count: list.length,
        remaining: Math.max(0, maxAttempts - list.length),
        retryAfterSec: 0,
      };
    },

    /** Record an attempt unconditionally (e.g. failed auth attempts). */
    record(key) {
      const nowMs = now();
      evictIfNeeded(nowMs);
      const list = pruneKey(key, nowMs);
      if (!buckets.has(key)) buckets.set(key, list);
      list.push(nowMs);
      return statusFor(key, nowMs);
    },

    reset(key) {
      buckets.delete(key);
    },

    clear() {
      buckets.clear();
    },
  };
}
