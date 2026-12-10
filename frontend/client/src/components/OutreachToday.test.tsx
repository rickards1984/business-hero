import { describe, expect, it, vi } from 'vitest';

// The pages import the Supabase client, which refuses to start without keys; none is used here.
vi.mock('@/lib/supabase', () => ({ supabase: {} }));
import { firstLine } from '@/components/ApprovalCard';
import { inboxLine } from '@/components/OutreachToday';
import { validCap, warmupLine } from '@/pages/OutreachPage';

// OUT-29 B1–B3: the one-line summaries and the limit fields.
describe('outreach summaries', () => {
  it('summarises an email by its first line, cut at 140 characters', () => {
    expect(firstLine('\n\n  Hi Sam,\nMore text')).toBe('Hi Sam,');
    expect(firstLine('x'.repeat(200))).toHaveLength(138);
    expect(firstLine(undefined)).toBe('');
  });

  it("says what each inbox sent today and what's next", () => {
    const base = { address: 'ops@example.com', sent_today: 7, limit: 10, binding: 'warm-up', stepped_today: [], holding: [] };
    expect(inboxLine({ ...base, next: { stage: 20, sending_days_to_go: 2 } }))
      .toBe('ops@example.com: 7 of 10 sent today · 20 a day after 2 more sending days');
    expect(inboxLine({ ...base, limit: 20, stepped_today: [20] })).toContain('now sends 20 a day');
    expect(inboxLine({ ...base, limit: 5, binding: 'your limit' })).toContain('held at 5 by your own limit');
    expect(inboxLine({ ...base, next: { stage: 20, sending_days_to_go: 0 }, holding: ['Bounces must stay under 2%'] }))
      .toContain('staying at 10 for now: Bounces must stay under 2%');
  });

  it('explains the warm-up in settings', () => {
    expect(warmupLine({ limit: 10, binding: 'warm-up', stage: 10, sending_days: 7, next: { stage: 20, sending_days_to_go: 3 }, unmet: [] }))
      .toBe("Today's limit: 10 (warm-up stage 10) · 7 sending days · 20 a day after 3 more sending days");
    expect(warmupLine({ limit: 5, binding: 'your limit', stage: 10, sending_days: 9, next: null, unmet: [] }))
      .toContain('your own limit for this inbox');
  });

  it('accepts only whole limits from 1 to 20 (the 422 in the logs was an empty field)', () => {
    expect([1, 5, 20].every(validCap)).toBe(true);
    expect([0, 21, 2.5, NaN, null, undefined].some(validCap)).toBe(false);
  });
});
