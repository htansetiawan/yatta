import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {chipColor, fmtSeconds, store, timeAgo} from './ui';

describe('fmtSeconds', () => {
  it('is empty for a missing duration', () => {
    expect(fmtSeconds(undefined)).toBe('');
    expect(fmtSeconds(null)).toBe('');
  });

  it('shows whole seconds under a minute', () => {
    expect(fmtSeconds(0)).toBe('0s');
    expect(fmtSeconds(42.4)).toBe('42s');
  });

  it('shows minutes and padded seconds from a minute on', () => {
    expect(fmtSeconds(59.5)).toBe('1:00');
    expect(fmtSeconds(187)).toBe('3:07');
    expect(fmtSeconds(3600)).toBe('60:00');
  });
});

describe('timeAgo', () => {
  const now = new Date('2026-03-14T12:00:00Z');
  const before = (seconds: number) =>
    new Date(now.getTime() - seconds * 1000).toISOString();

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(now);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('says "just now" for the last minute', () => {
    expect(timeAgo(before(0))).toBe('just now');
    expect(timeAgo(before(59))).toBe('just now');
  });

  it('counts minutes, then hours', () => {
    expect(timeAgo(before(60))).toBe('1 min ago');
    expect(timeAgo(before(59 * 60 + 59))).toBe('59 min ago');
    expect(timeAgo(before(3600))).toBe('1 h ago');
    expect(timeAgo(before(23 * 3600))).toBe('23 h ago');
  });

  it('shows the date once a day has passed', () => {
    const iso = before(2 * 86400);
    expect(timeAgo(iso)).toBe(
      new Date(iso).toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
      }),
    );
  });
});

describe('chipColor', () => {
  it('gives the same id the same colour', () => {
    expect(chipColor('am_michael')).toBe(chipColor('am_michael'));
  });

  it('picks from the palette by the sum of character codes', () => {
    // 'a' is 97; 97 % 6 = 1.
    expect(chipColor('a')).toBe('#5E5A52');
    expect(chipColor('')).toBe('#1B1A17');
  });
});

describe('store', () => {
  let items: Map<string, string>;

  beforeEach(() => {
    items = new Map();
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => items.set(key, value),
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('round-trips JSON under the yatta: prefix', () => {
    store.set('create', {voice: 'af_heart', mode: 'text'});
    expect(items.get('yatta:create')).toBe(
      '{"voice":"af_heart","mode":"text"}',
    );
    expect(store.get('create', {})).toEqual({voice: 'af_heart', mode: 'text'});
  });

  it('returns the fallback for a missing or unreadable value', () => {
    expect(store.get('missing', 'fallback')).toBe('fallback');
    items.set('yatta:broken', '{not json');
    expect(store.get('broken', 7)).toBe(7);
  });

  it('carries on when storage is unavailable', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new Error('SecurityError');
      },
      setItem: () => {
        throw new Error('QuotaExceededError');
      },
    });
    expect(() => store.set('create', {})).not.toThrow();
    expect(store.get('create', 'fallback')).toBe('fallback');
  });
});
