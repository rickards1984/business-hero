// @vitest-environment jsdom
/**
 * OUT-30 Part B (docs/OUT-30-TICKET.md B1-B7, Tests "Part B, vitest"). Written before the code.
 *
 * Contract:
 *  - ApprovalCard shows Approve only when the server says `can_approve`; other kinds show their own line.
 *  - '@/lib/ownerFields': ownerEntries(record) -> [label, text][] with no ids, no ISO timestamps, no booleans
 *    as true/false, no "Unknown / unavailable"; the raw record lives only behind "Technical details".
 *  - OutreachPage exports headerLine(autosendOn, assistantName); OutreachToday exports stateWords(state);
 *    '@/components/OutreachLimits' exports campaignLimitSentence(...).
 *  - The home line counts outreach from summary.outreach (the shared count), not automatic actions.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/supabase', () => ({ supabase: {} }));
vi.mock('@/hooks/useMe', () => ({ useMe: () => ({ data: { id: 'owner-1' } }) }));
vi.mock('@/hooks/useAssistantName', () => ({ useAssistantName: () => 'Aria' }));
vi.mock('@/hooks/useOutreachData', async (orig) => ({ ...(await orig() as object), useOutreachOwner: () => ({ data: true }) }));
vi.mock('@/lib/queryClient', () => ({ apiRequest: vi.fn(async () => ({})) }));

import ApprovalCard, { Proposal } from '@/components/ApprovalCard';

// Modules this ticket creates are loaded per test, so each test fails on its own until they exist.
const load = (path: string): Promise<any> => import(/* @vite-ignore */ path);

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-/i;
const ISO = /\d{4}-\d\d-\d\dT/;

afterEach(cleanup);

function card(kind: string, can_approve: boolean): Proposal {
  return {
    id: 'c1', action_type: 'send_outreach', status: 'proposed', version: 'v1',
    expires_at: new Date(Date.now() + 86_400_000).toISOString(),
    preview: { subject: 'Proposal to work together', body: 'Hi Sam,\nMore', company: 'Synthetic Ltd' },
    kind, can_approve,
  } as Proposal & { kind: string; can_approve: boolean };
}

describe('OUT-30 A1 on screen: Approve only where it can work', () => {
  it('shows Approve on an owner card', () => {
    render(<ApprovalCard proposal={card('owner', true)} />);
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeNull();
  });

  it.each([
    ['automatic', /sending this automatically/i],
    ['automatic_stopped', /automatic sending stopped/i],
    ['invalid', /can't be sent/i],
  ])('shows no Approve on a %s card, and says why', (kind, words) => {
    render(<ApprovalCard proposal={card(kind as string, false)} />);
    expect(screen.queryByRole('button', { name: /approve/i })).toBeNull();
    expect(screen.getByText(words as RegExp)).toBeTruthy();
  });
});

describe('OUT-30 B3: no developer fields on owner screens', () => {
  const records: Record<string, Record<string, unknown>> = {
    prospect: { id: '19d33640-20bc-4fb3-8328-487a5642997', company: 'Highdown Ltd', role: 'Director', stage: 'ready',
      evidence_checked_at: '2026-12-10T06:57:51.476104+00:00', withhold_at: '2027-01-07T06:57:51+00:00', confidence: 85 },
    reply: { id: 'a1b2c3d4-0000-4000-8000-000000000000', category: 'unknown', confidence: 0, resolution: 'resolved',
      received_at: '2026-11-18T15:59:58+00:00', mailbox_id: '6495ea3c-c059-4cf9-a9e7-f542763b51df',
      assigned_owner: '38fda835-2b58-4bb3-b162-4214485a56e6' },
    settings: { id: '62b1e967-d88c-4f25-a870-fafcf0fbe763', pause_all: false, timezone: 'Europe/London',
      business_daily_cap: 20, owner_cc_default: false, owner_cc_address: null, retention_policy_version: 1 },
    knowledge: { id: '343e0918-9b58-4989-b935-899a24b98966', brand_id: '2be8c86b-40d9-4d3e-b790-ed8d648a7ded',
      topic: 'What trades do we cover?', status: 'approved', approved_at: '2026-11-09T15:55:12.636968+00:00',
      retired_at: null },
    campaign: { id: '3456c34a-0a15-46be-9ea1-d684e7065716', mailbox_id: '6495ea3c-c059-4cf9-a9e7-f542763b51df',
      name: 'Property managers', sequence_version: 2, version: 2, status: 'ready', daily_cap: 5 },
  };

  it.each(Object.keys(records))('a %s record shows words, not ids, ISO dates, booleans or "Unknown"', async (name) => {
    const { ownerEntries } = await load('@/lib/ownerFields');
    const shown = ownerEntries(records[name]).map(([label, text]: [string, string]) => `${label}: ${text}`).join('\n');
    expect(shown).not.toMatch(UUID);
    expect(shown).not.toMatch(ISO);
    expect(shown).not.toMatch(/\b(true|false)\b/);
    expect(shown).not.toMatch(/Unknown \/ unavailable/);
    expect(shown).not.toMatch(/retention policy version|sequence version/i);
  });

  it('writes dates the way people do', async () => {
    const { ownerEntries } = await load('@/lib/ownerFields');
    const shown = ownerEntries({ received_at: '2026-11-18T15:59:58+00:00' }).map(([, t]: [string, string]) => t).join();
    expect(shown).toMatch(/18 Nov/);
  });

  it('calls an unsorted reply "Not sorted yet" and hides a zero confidence', async () => {
    const { ownerEntries } = await load('@/lib/ownerFields');
    const shown = ownerEntries(records.reply).map(([l, t]: [string, string]) => `${l}: ${t}`).join('\n');
    expect(shown).toMatch(/Not sorted yet/);
    expect(shown).not.toMatch(/confidence/i);
  });

  it('the raw-record renderer is used only behind "Technical details"', async () => {
    const fs = await import('node:fs');
    const page = fs.readFileSync(`${process.cwd()}/src/pages/OutreachPage.tsx`, 'utf8');
    const uses = page.split('<RecordText').length - 1;
    const behind = page.split('<TechnicalDetails').length - 1;
    expect(uses).toBeLessThanOrEqual(behind);
  });
});

describe('OUT-30 B2 and B1: words that follow what is really happening', () => {
  it('the header follows automatic sending', async () => {
    const { headerLine } = await load('@/pages/OutreachPage');
    expect(headerLine(true, 'Aria')).toMatch(/sends your approved campaigns by herself/);
    expect(headerLine(true, 'Aria')).not.toMatch(/individual approval/);
    expect(headerLine(false, 'Aria')).toMatch(/approval/);
  });

  it.each([
    ['sending', /sending/i],
    ['done_for_today', /done for today/i],
    ['paused', /paused/i],
    ['check_not_run', /check/i],
    ['check_failed', /check/i],
    ['outside_hours', /9am|9:00|sending hours/i],
    ['weekend', /monday|weekday/i],
    ['not_registered', /set up/i],
  ])('the Today strip says what %s means', async (state, words) => {
    const { stateWords } = await load('@/components/OutreachToday');
    expect(stateWords(state as string)).toMatch(words as RegExp);
  });

  it('never says "done for today" for an inbox that is paused or unchecked', async () => {
    const { stateWords } = await load('@/components/OutreachToday');
    for (const s of ['paused', 'check_not_run', 'check_failed', 'not_registered']) {
      expect(stateWords(s)).not.toMatch(/done for today/i);
    }
  });
});

describe('OUT-30 D1: the campaign limit in plain English (Mike, 11 Dec 2026)', () => {
  it('names the button and gives one sentence with the live numbers', async () => {
    const { campaignLimitSentence, REMOVE_LIMIT } = await load('@/components/OutreachLimits');
    expect(REMOVE_LIMIT).toBe("Remove this campaign's limit");
    expect(campaignLimitSentence({ campaignLimit: 5, inbox: 'ops@msccompany.co.uk', inboxHeadroom: 10, warmingUp: true }))
      .toBe('This campaign is limited to 5 emails a day. Remove the limit and it sends as many as ops@msccompany.co.uk allows today (10 now, rising as the inbox warms up).');
    expect(campaignLimitSentence({ campaignLimit: 5, inbox: 'ops@msccompany.co.uk', inboxHeadroom: 20, warmingUp: false }))
      .not.toMatch(/warms up/);
  });

  it('shows the button only when the campaign limit is the one holding sends back, and the ⓘ opens on tap', async () => {
    const { CampaignLimitRow } = await load('@/components/OutreachLimits');
    const onRemove = vi.fn();
    const base = { campaignLimit: 5, inbox: 'ops@msccompany.co.uk', inboxHeadroom: 10, warmingUp: true, onRemove };
    const { rerender } = render(<CampaignLimitRow {...base} binding="warmup" />);
    expect(screen.queryByRole('button', { name: "Remove this campaign's limit" })).toBeNull();
    rerender(<CampaignLimitRow {...base} binding="campaign" />);
    expect(screen.getByRole('button', { name: "Remove this campaign's limit" })).toBeTruthy();
    expect(screen.getByText(/limited to 5 emails a day/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: "Remove this campaign's limit" }));
    expect(onRemove).toHaveBeenCalledWith(20);          // "let the inbox decide" stores 20 (ticket A2)
    expect(screen.queryByText(/warm-up/i)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /what does this mean/i }));
    expect(screen.getByText(/warm-up/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /what does this mean/i }));
    expect(screen.queryByText(/warm-up/i)).toBeNull();
  });
});

describe('OUT-30 A1 on the home: the approval count', () => {
  it('counts only cards a person can approve; automatic ones are counted as being sent', async () => {
    const { briefingLines } = await load('@/hooks/useDashboardData');
    const d: any = { summary: { data: { automated: [] } }, calls: { data: null }, tasks: { data: [] },
      actions: { data: [{ id: 'a', can_approve: true, kind: 'owner' }, { id: 'b', can_approve: false, kind: 'automatic' },
        { id: 'c', can_approve: false, kind: 'automatic' }, { id: 'd', can_approve: false, kind: 'invalid' }] } };
    const lines = briefingLines(d).join('\n');
    expect(lines).toMatch(/1 draft is waiting for your approval/);
    expect(lines).toMatch(/2 .*being sent automatically/);
    expect(lines).not.toMatch(/4 drafts/);
  });
});

describe('OUT-30 A3 on the home: one count of sent', () => {
  it('says how many outreach emails went in the last 7 days, and how many automatically, from the shared count', async () => {
    const { briefingLines } = await load('@/hooks/useDashboardData');
    const d: any = { summary: { data: { automated: [{ kind: 'outreach_autopilot' }],
      outreach: { emails_sent: 8, automatic: 5, people_contacted: 8, replies_you_sent: 1 } } }, actions: { data: [] }, calls: { data: null }, tasks: { data: [] } };
    const lines = briefingLines(d).join('\n');
    expect(lines).toMatch(/8 outreach emails/);
    expect(lines).toMatch(/5 of them automatically/);
    expect(lines).not.toMatch(/1 outreach email\b/);
  });
});
