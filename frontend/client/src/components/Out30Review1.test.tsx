// @vitest-environment jsdom
/**
 * OUT-30 Codex code review 1 (audits/OUT-30-CODEX-CODE-REVIEW-1.md), frontend findings. Written before the fix.
 *
 *  6. A reply approval card (reply_outreach) rendered through ApprovalCard shows no ISO timestamp and no raw
 *     version counter outside "Technical details" (B3), with a populated knowledge fact.
 *  7. Coming up: tapping a row reveals THAT recipient's name and email (A4/D3 "names on tap"); two people at the
 *     same step open different details; the collapsed list still shows no names. The row asks the server for the
 *     enrolment's detail (backend/tests/test_out30_review1.py: GET /v1/outreach/setup/today/coming-up/{id}); the
 *     mock below answers any path naming the enrolment id, so the exact path is the builder's choice.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const ISO = /\d{4}-\d\d-\d\dT/;

const DETAILS: Record<string, Record<string, unknown>> = {
  'enrol-aaaa-1111': { enrolment_id: 'enrol-aaaa-1111', name: 'Alex First', email: 'alex@highdown.example', company: 'Highdown Ltd',
    role: 'Director', step: 1, details_withheld: false },
  'enrol-bbbb-2222': { enrolment_id: 'enrol-bbbb-2222', name: 'Bea Second', email: 'bea@brook.example', company: 'Brook & Co',
    role: 'Director', step: 1, details_withheld: false },
};
const EMAILS = { id: 'camp', name: 'Property managers', status: 'ready', emails: [
  { ordinal: 0, delay_business_days: 0, subject: 'Hello there', body: 'Hi', placeholder: null, approved: true, results: [] }] };

function pick(path: string): unknown {
  const id = Object.keys(DETAILS).find(k => path.includes(k));
  if (id) return DETAILS[id];
  if (/^campaigns\/[^/]+\/emails$/.test(path)) return EMAILS;
  return undefined;
}

vi.mock('@/lib/supabase', () => ({ supabase: {} }));
vi.mock('@/hooks/useMe', () => ({ useMe: () => ({ data: { id: 'owner-1' } }) }));
vi.mock('@/hooks/useAssistantName', () => ({ useAssistantName: () => 'Aria' }));
vi.mock('@/lib/queryClient', () => ({ apiRequest: vi.fn(async () => ({})) }));
vi.mock('@/hooks/useOutreachData', () => ({
  OUTREACH_REFRESH_MS: 300000,
  useOutreachData: (_b: string, path: string) => ({ data: pick(path), isLoading: false, isError: false, refetch: () => undefined }),
  useOutreachOwner: () => ({ data: true }),
  useRefreshOutreach: () => () => undefined,
  outreachError: () => 'error',
  serverReason: () => 'error',
}));

import ApprovalCard, { Proposal } from '@/components/ApprovalCard';
import { ComingUp } from '@/components/OutreachHomeParts';

afterEach(cleanup);

describe('Codex review 1, finding 6: a reply approval card has no developer fields', () => {
  const reply: Proposal = {
    id: 'r1', action_type: 'reply_outreach', status: 'proposed', version: 'v7',
    expires_at: new Date(Date.now() + 86_400_000).toISOString(),
    preview: {
      to: 'sam@highdown.example', from_email: 'ops@msccompany.co.uk', subject: 'Re: Proposal to work together',
      body: 'Thanks Sam, yes we cover plumbing.', sign_off: 'Mike', footer: 'Reply STOP to opt out.',
      knowledge: [{ id: 'k1', topic: 'What trades do we cover?', version: 3, review_due_at: '2027-11-09T00:00:00+00:00',
        answer: 'Plumbing, electrics and joinery.', source_reference: 'Price list 2026' }],
    },
    kind: 'owner', can_approve: true,
  } as Proposal;

  it('shows the fact and its review date in words, with no ISO timestamp or version counter', () => {
    const { container } = render(<ApprovalCard proposal={reply} />);
    expect(screen.getByText(/What trades do we cover\?/)).toBeTruthy();
    const shown = container.textContent || '';
    expect(shown).not.toMatch(ISO);
    expect(shown).not.toMatch(/\bversion\s*\d/i);
    expect(shown).toMatch(/9 Nov/);
  });
});

describe('Codex review 1, finding 7: Coming up names on tap', () => {
  const today = {
    autosend: { on: true, valid: true, offer: false, needed: 0, earned: 9, campaign_grants: 0 }, waiting_for_you: 0,
    coming_up: { items: [
      { enrolment_id: 'enrol-aaaa-1111', campaign_id: 'camp', company: 'Highdown Ltd', role: 'Director', step: 1, when: 'today', reason: null },
      { enrolment_id: 'enrol-bbbb-2222', campaign_id: 'camp', company: 'Brook & Co', role: 'Director', step: 1, when: 'today', reason: null }],
    more_today: 0, waiting: 0 },
  };
  const rows = () => screen.getAllByRole('button', { name: /see|open|show|details/i });
  const rowOf = (company: string) => screen.getByText(company).closest('.MuiPaper-root') as HTMLElement;

  it('the collapsed list shows companies but no names or addresses', () => {
    const { container } = render(<ComingUp businessId="biz" today={today as never} />);
    const shown = container.textContent || '';
    expect(shown).toMatch(/Highdown Ltd/);
    expect(shown).not.toMatch(/Alex First|Bea Second|alex@highdown\.example|bea@brook\.example/);
  });

  it('tapping a row shows that person, and the other row shows the other person', () => {
    render(<ComingUp businessId="biz" today={today as never} />);
    expect(rows().length).toBe(2);
    fireEvent.click(within(rowOf('Highdown Ltd')).getByRole('button', { name: /see|open|show|details/i }));
    const first = rowOf('Highdown Ltd').textContent || '';
    expect(first).toMatch(/Alex First/);
    expect(first).toMatch(/alex@highdown\.example/);
    expect(first).not.toMatch(/Bea Second/);
    fireEvent.click(within(rowOf('Brook & Co')).getByRole('button', { name: /see|open|show|details/i }));
    const second = rowOf('Brook & Co').textContent || '';
    expect(second).toMatch(/Bea Second/);
    expect(second).toMatch(/bea@brook\.example/);
    expect(second).not.toMatch(/Alex First/);
  });

  it('a withheld person shows no name or address on tap, and says so', () => {
    DETAILS['enrol-aaaa-1111'] = { ...DETAILS['enrol-aaaa-1111'], name: null, email: null, company: null, role: null,
      details_withheld: true };
    try {
      render(<ComingUp businessId="biz" today={today as never} />);
      fireEvent.click(within(rowOf('Highdown Ltd')).getByRole('button', { name: /see|open|show|details/i }));
      const shown = rowOf('Highdown Ltd').textContent || '';
      expect(shown).not.toMatch(/Alex First|alex@highdown\.example/);
      expect(shown).toMatch(/withheld|no longer|details aren't|not available/i);
    } finally {
      DETAILS['enrol-aaaa-1111'] = { ...DETAILS['enrol-aaaa-1111'], name: 'Alex First', email: 'alex@highdown.example',
        company: 'Highdown Ltd', role: 'Director', details_withheld: false };
    }
  });
});
