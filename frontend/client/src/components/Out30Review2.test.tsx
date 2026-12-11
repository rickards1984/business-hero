// @vitest-environment jsdom
/**
 * OUT-30 Codex code review 2 (audits/OUT-30-CODEX-CODE-REVIEW-2.md), the approval-blocking P2. Written before the fix.
 *
 * A Coming up row opened just before its person's first-email deadline must stop showing their name and email,
 * and the row's own company and role, once the deadline passes by the browser's clock, even when every refresh
 * fails. The detail response and the row both carry `withhold_at` (backend/tests/test_out30_review2.py).
 *
 * Unlike Out30Review1.test.tsx, the real data hook (useOutreachData, its clock-based select) runs here; only the
 * network (apiRequest) is faked, and the clock is faked so time alone crosses the deadline.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ fail: false, calls: [] as string[] }));
const START = Date.parse('2026-12-11T11:00:00Z');
const DEADLINE = new Date(START + 60_000).toISOString();          // one minute after the row is opened

vi.mock('@/lib/supabase', () => ({ supabase: {} }));
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => ({ user: { id: 'owner-1' } }) }));
vi.mock('@/hooks/useAssistantName', () => ({ useAssistantName: () => 'Aria' }));
vi.mock('@/lib/queryClient', () => ({
  apiRequest: vi.fn(async (_method: string, url: string) => {
    api.calls.push(url);
    if (api.fail) throw new Error('503: Service unavailable');
    if (url.includes('enrol-aaaa-1111')) {
      return { json: async () => ({ enrolment_id: 'enrol-aaaa-1111', campaign_id: 'camp', step: 1, company: 'Highdown Ltd',
        role: 'Director', name: 'Alex First', email: 'alex@highdown.example', details_withheld: false, withhold_at: DEADLINE }) };
    }
    if (/campaigns\/[^/]+\/emails$/.test(url)) {
      return { json: async () => ({ id: 'camp', emails: [{ ordinal: 0, subject: 'Hello there', body: 'Hi', approved: true }] }) };
    }
    throw new Error('404: Not found');
  }),
}));

import { ComingUp } from '@/components/OutreachHomeParts';

const today = {
  autosend: { on: true, valid: true, offer: false, needed: 0, earned: 9, campaign_grants: 0 }, waiting_for_you: 0,
  coming_up: { items: [
    { enrolment_id: 'enrol-aaaa-1111', campaign_id: 'camp', company: 'Highdown Ltd', role: 'Director', step: 1, when: 'today',
      reason: null, withhold_at: DEADLINE }],
  more_today: 0, waiting: 0 },
};

beforeEach(() => {
  api.fail = false;
  api.calls = [];
  vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
  vi.setSystemTime(START);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><ComingUp businessId="biz" today={today as never} /></QueryClientProvider>);
}

describe('Codex review 2: an opened Coming up row is withheld by the clock at its deadline', () => {
  it('shows the person before the deadline, and nothing personal after it, with refreshes failing', async () => {
    const { container } = mount();
    const row = screen.getByText('Highdown Ltd').closest('.MuiPaper-root') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: /see|open|show|details/i }));
    await waitFor(() => expect(row.textContent).toMatch(/Alex First/));
    expect(row.textContent).toMatch(/alex@highdown\.example/);

    api.fail = true;                                                    // every refresh from now on fails
    await act(async () => {
      vi.setSystemTime(Date.parse(DEADLINE) + 1_000);
      vi.advanceTimersByTime(31_000);                                   // past the hook's clock tick
    });
    const shown = container.textContent || '';
    expect(shown).not.toMatch(/Alex First/);
    expect(shown).not.toMatch(/alex@highdown\.example/);
    expect(shown).not.toMatch(/Highdown Ltd/);
    expect(shown).not.toMatch(/Director/);
  });

  it('a row not yet opened loses its company and role at the deadline too', async () => {
    const { container } = mount();
    expect(container.textContent).toMatch(/Highdown Ltd/);
    await act(async () => {
      vi.setSystemTime(Date.parse(DEADLINE) + 1_000);
      vi.advanceTimersByTime(31_000);
    });
    expect(container.textContent).not.toMatch(/Highdown Ltd/);
    expect(container.textContent).not.toMatch(/Director/);
  });
});
