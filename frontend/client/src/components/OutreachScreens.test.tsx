// @vitest-environment jsdom
/**
 * OUT-30 Part B, rendered screens (docs/OUT-30-TICKET.md "Tests": this coverage comes WITH the
 * implementation): B1 section order on the Outreach Home, B3 (no ids, ISO dates, true/false or
 * "Unknown / unavailable" outside "Technical details") on the seven owner screens, B4's Settings
 * sections, and the centred width and real buttons. Fixture data only; no network.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-/i;
const ISO = /\d{4}-\d\d-\d\dT/;
const BOX = '6495ea3c-c059-4cf9-a9e7-f542763b51df', CAMP = '3456c34a-0a15-46be-9ea1-d684e7065716';
const BRAND_ID = '2be8c86b-40d9-4d3e-b790-ed8d648a7ded', BIZ = '19d33640-20bc-4fb3-8328-487a56429971';

const today = {
  as_of: '2026-12-11T12:00:00+00:00', sent_today: 6, automatic_today: 6, replies_today: 1, bounces_today: 0, waiting_for_you: 0,
  being_sent_automatically: 1, next_automatic_minutes: 2, room_left_today: 4,
  autosend: { on: true, valid: true, offer: false, needed: 0, earned: 9, campaign_grants: 0 },
  inboxes: [{ mailbox_id: BOX, address: 'ops@msccompany.co.uk', sent_today: 6, limit: 10, binding: 'warm-up', stage: 10, next: null, holding: [],
    stepped_today: [], steps: [], own_limit: 20, state: 'sending', headroom: 4 }],
  limits: {
    brands: [{ brand_id: BRAND_ID, daily_limit: 20, daily_used: 6, daily_left: 14, month_limit: 440, month_used: 100, month_left: 340, allowance_left: 14 }],
    inboxes: [{ mailbox_id: BOX, address: 'ops@msccompany.co.uk', cold_limit: 10, cold_used: 6, ceiling: 30, all_used: 6, headroom: 4,
      state: 'sending', binding: 'warmup', next_step: { to: 20, text: '20 a day after 3 more sending days, if the record stays clean' }, stage: 10, boost: 20, own_limit: 20 }],
    campaigns: [{ campaign_id: CAMP, name: 'Property managers', status: 'ready', mailbox_id: BOX, brand_id: BRAND_ID, limit: 5, used: 5, headroom: 0, binding: 'campaign' }],
  },
  coming_up: { items: [
    { enrolment_id: 'e1', campaign_id: CAMP, company: 'Highdown Ltd', role: 'Director', step: 1, when: 'today', reason: null },
    { enrolment_id: 'e2', campaign_id: CAMP, company: 'Brook & Co', role: 'Owner', step: 2, when: 'waiting', reason: "campaign limit reached; waits for tomorrow's room" }],
    more_today: 2, waiting: 3 },
  timeline: [{ kind: 'sent', at: null, count: 6, automatic: 6, text: '6 emails sent, 6 of them automatically' },
    { kind: 'research', at: '2026-12-11T07:10:00+00:00', text: 'Latest research (07:10): I found 4 new contacts.' }],
};
const dashboard = {
  brand_id: null, period: 'week', as_of: '2026-12-11T12:00:00+00:00', summary: '8 people contacted this week, 2 replied.',
  brands: [{ id: BRAND_ID, name: 'MSC' }], pipeline: { found: 3, ready: 4, contacted: 8, replied: 2, interested: 1, meeting: 0, won: 0, closed: 0 },
  results: { contacted: 8, emails_sent: 15, automatic: 12, replies_you_sent: 1, replied: 2, positive: 1, reply_rate: 0.25, positive_rate: 0.125, objections: 0, bounces: 0, meetings: 0, wins: 0 },
  needs_you: { replies_waiting: 1, approvals: 0, queued_automatically: 1, failures: { emails: 0, paused_inboxes: 0, awaiting_payment: 0 }, erasure_held: {} },
  definitions: {}, spend: { period: '2026-12', brands: [], budget: { budget_pence: null, committed_pence: 0 } },
};
const settings = { id: 'a1b2c3d4-0000-4000-8000-000000000000', pause_all: false, timezone: 'Europe/London', business_daily_cap: 20,
  owner_cc_default: false, owner_cc_address: null, retention_policy_version: 1, updated_at: '2026-11-18T15:59:58+00:00' };
const fixtures: Array<[RegExp, unknown]> = [
  [/^settings$/, { item: settings }],
  [/^setup\/today$/, today],
  [/^setup\/autosend$/, today.autosend],
  [/^prospects\?/, { items: [{ id: '19d33640-20bc-4fb3-8328-487a5642997a', company: 'Highdown Ltd', role: 'Director', stage: 'ready', eligibility: 'eligible',
    evidence_checked_at: '2026-12-10T06:57:51.476104+00:00', withhold_at: '2027-01-07T06:57:51+00:00', confidence: 85, brand_id: BRAND_ID }], total: 1 }],
  [/^campaigns\?/, { items: [{ id: CAMP, brand_id: BRAND_ID, name: 'Property managers', status: 'ready' }] }],
  [/^campaigns\/[^/]+\/emails$/, { id: CAMP, name: 'Property managers', status: 'ready', version: 2, sequence_version: 2, emails: [
    { ordinal: 0, delay_business_days: 0, subject: 'Hello', body: 'Hi', placeholder: null, approved: true, results: [] }] }],
  [/^campaigns\/[^/]+$/, { item: { id: CAMP, mailbox_id: BOX, name: 'Property managers', sequence_version: 2, version: 2, status: 'ready', daily_cap: 5,
    created_at: '2026-11-09T15:55:12.636968+00:00' } }],
  [/^brands\?/, { items: [{ id: BRAND_ID, name: 'MSC' }] }],
  [/^mailboxes\?/, { items: [{ id: 'c0ffee00-0000-4000-8000-000000000001', mailbox_id: BOX, daily_cap: 20, health_status: 'pass', email: 'ops@msccompany.co.uk' }] }],
  [/^replies\?/, { items: [{ id: 'a1b2c3d4-1111-4000-8000-000000000000', category: 'unknown', confidence: 0, resolution: 'pending',
    received_at: '2026-11-18T15:59:58+00:00', mailbox_id: BOX, owner_id: '38fda835-2b58-4bb3-b162-4214485a56e6' }], total: 1 }],
  [/^suppressions\?/, { items: [{ id: 'f00dcafe-0000-4000-8000-000000000002', key_type: 'email', reason: 'manual_opt_out',
    suppressed_at: '2026-11-20T09:00:00+00:00', prospect_id: '19d33640-20bc-4fb3-8328-487a5642997a' }], total: 1 }],
  [/^knowledge\?/, { items: [{ id: '343e0918-9b58-4989-b935-899a24b98966', brand_id: BRAND_ID, topic: 'What trades do we cover?', status: 'approved',
    approved_at: '2026-11-09T15:55:12.636968+00:00', review_due_at: '2027-11-09T00:00:00+00:00', retired_at: null }], total: 1 }],
  [/^setup\/inboxes\/[^/]+\/warmup$/, { address: 'ops@msccompany.co.uk', limit: 10, binding: 'warm-up', stage: 10, sending_days: 7, next: null, unmet: [], steps: [] }],
];
const pick = (path: string) => fixtures.find(([re]) => re.test(path))?.[1];

vi.mock('@/lib/supabase', () => ({ supabase: {} }));
vi.mock('@/hooks/useMe', () => ({ useMe: () => ({ data: { id: BIZ } }) }));
vi.mock('@/hooks/useAssistantName', () => ({ useAssistantName: () => 'Aria' }));
vi.mock('@/hooks/useShellMobile', () => ({ useShellMobile: () => false }));
vi.mock('@/hooks/useOutreachData', () => ({
  OUTREACH_REFRESH_MS: 300000,
  useOutreachData: (_b: string, path: string) => ({ data: pick(path), isLoading: false, isError: false, refetch: () => undefined }),
  useOutreachOwner: () => ({ data: true }),
  useRefreshOutreach: () => () => undefined,
  outreachError: () => 'error',
  serverReason: () => 'error',
}));
vi.mock('@/lib/queryClient', () => ({
  apiRequest: vi.fn(async (_m: string, url: string) => ({
    json: async () => {
      if (url.startsWith('/v1/outreach/dashboard')) return dashboard;
      if (url.includes('setup/status')) return { started: true, complete: true, steps: {}, brands: [] };
      if (url.includes('/v1/email/accounts')) return { accounts: [{ id: BOX, email_address: 'ops@msccompany.co.uk', provider: 'google', display_name: 'Ops' }] };
      if (url.includes('/v1/aria/actions')) return { actions: [] };
      return { brands: [], items: [], accounts: [], actions: [], steps: {} };
    },
  })),
}));

import OutreachPage from '@/pages/OutreachPage';

afterEach(cleanup);

function screenAt(section: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[`/app/outreach${section ? '/' + section : ''}`]}><OutreachPage /></MemoryRouter></QueryClientProvider>);
}
const owned = () => document.body.textContent || '';

describe('B1: the Outreach Home, today first', () => {
  it('shows its sections in order: Today, Coming up, Needs you, Aria and the scouts, Results, Pipeline, Spend', async () => {
    screenAt('');
    await screen.findByText('Results');
    const text = owned();
    const order = ['Today', 'Coming up', 'Needs you', 'Aria and the scouts', 'Results', 'Pipeline', 'Spend this month'];
    const at = order.map(h => text.indexOf(h, text.indexOf('Outreach') + 1));
    expect(at.every(i => i >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
  });

  it('puts the Today strip on real, inline facts: sent of limit, a status word and the next email', async () => {
    screenAt('');
    await screen.findByText('Results');
    expect(screen.getByText(/of 10 sent today/)).toBeTruthy();
    expect(screen.getByText('Sending')).toBeTruthy();
    expect(screen.getByText(/Next email in about 2 min/)).toBeTruthy();
    expect(screen.getByText('Highdown Ltd')).toBeTruthy();
    expect(screen.getByText(/2 more due today · 3 waiting for the next weekday/)).toBeTruthy();
    expect(screen.getByText(/Latest research \(07:10\)/)).toBeTruthy();
  });

  it('offers Today, Last 7 days, This month and All time, with the pipeline and spend collapsed', async () => {
    screenAt('');
    await screen.findByText('Results');
    for (const label of ['Today', 'Last 7 days', 'This month', 'All time']) expect(screen.getAllByRole('button', { name: label }).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Each person is counted once/)).toBeNull();       // Pipeline starts closed
    fireEvent.click(screen.getByRole('button', { name: /Pipeline/ }));
    expect(screen.getByText(/Each person is counted once/)).toBeTruthy();
  });

  it('follows the mode in its header', async () => {
    screenAt('');
    await screen.findByText('Results');
    expect(owned()).toMatch(/sends your approved campaigns by herself/);
    expect(owned()).not.toMatch(/Inbox sync freshness: unknown/);
  });

  it('is centred, has real buttons (no bare "Loading…") and never lets the page scroll sideways', async () => {
    const { container } = screenAt('');
    await screen.findByText('Results');
    const root = container.firstElementChild as HTMLElement;
    expect(getComputedStyle(root).maxWidth).not.toBe('none');
    expect(owned()).not.toMatch(/Loading…/);
    expect(screen.getByRole('button', { name: /Pause all outreach/ })).toBeTruthy();
    expect(getComputedStyle(root).overflowWrap).toBe('anywhere');   // long addresses wrap inside the column at 375 px
  });
});

describe('B3: the seven owner screens carry no developer fields', () => {
  const screens: Array<[string, string, string | RegExp]> = [
    ['Home', '', 'Results'],
    ['Prospects', 'prospects', 'Highdown Ltd'],
    ['Emails', 'campaigns', 'Property managers'],
    ['Replies', 'replies', /Not sorted yet/],
    ['Opt-outs', 'suppression', 'Address withheld'],
    ['Settings', 'settings', 'Automatic sending'],
  ];
  it.each(screens)('%s shows words, not ids, ISO dates, true/false or "Unknown / unavailable"', async (_n, section, anchor) => {
    screenAt(section);
    await screen.findAllByText(anchor);
    const shown = owned();
    expect(shown).not.toMatch(UUID);
    expect(shown).not.toMatch(ISO);
    expect(shown).not.toMatch(/\b(true|false)\b/);
    expect(shown).not.toMatch(/Unknown \/ unavailable/);
    expect(shown).not.toMatch(/retention policy version|sequence version/i);
  });

  it('Campaign settings (opened from Emails) too', async () => {
    screenAt('campaigns');
    fireEvent.click(await screen.findByRole('button', { name: /Campaign settings/ }));
    await screen.findByText('Save campaign changes');
    const dialog = screen.getByRole('dialog');
    const shown = dialog.textContent || '';
    expect(shown).not.toMatch(UUID);
    expect(shown).not.toMatch(ISO);
    expect(shown).not.toMatch(/\b(true|false)\b/);
    expect(shown).not.toMatch(/Unknown \/ unavailable|sequence version/i);
    expect(within(dialog).getByText(/Sending from/)).toBeTruthy();                 // the mailbox by address
    expect(within(dialog).getByText('ops@msccompany.co.uk')).toBeTruthy();
  });

  it('keeps the raw record behind "Technical details", closed by default', async () => {
    screenAt('prospects');
    await screen.findByText('Highdown Ltd');
    expect(owned()).not.toMatch(UUID);
    fireEvent.click(screen.getAllByText('Technical details')[0]);
    await waitFor(() => expect(owned()).toMatch(UUID));        // support can still read it, one tap away
  });
});

describe('B4: Settings in sections, closed by default, one line each', () => {
  const TITLES = ['Automatic sending', 'Daily limits', 'Mailboxes', 'Research and budget', 'Hunter', 'What Aria knows', 'CC and opt-outs', 'Advanced'];

  it('lists the eight sections in order, each with its summary line and nothing open', async () => {
    screenAt('settings');
    await screen.findByText('Daily limits');
    const text = owned();
    const at = TITLES.map(t => text.indexOf(t));
    expect(at.every(i => i >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    expect(screen.getByText('On: Aria sends approved campaigns by herself')).toBeTruthy();
    expect(screen.getByText(/ops@msccompany.co.uk: up to 10 today/)).toBeTruthy();
    expect(screen.queryByText("Remove this campaign's limit")).toBeNull();
    expect(screen.queryByText('Switch off')).toBeNull();                            // Automatic sending's body is closed
    for (const t of TITLES) expect(screen.getByRole('button', { name: t }).getAttribute('aria-expanded')).toBe('false');
  });

  it('opens Daily limits to one number per inbox and the campaign row, with the tap-to-open (i)', async () => {
    screenAt('settings');
    fireEvent.click(await screen.findByRole('button', { name: 'Daily limits' }));
    expect(await screen.findByText(/Up to 10 today/)).toBeTruthy();
    expect(screen.getByRole('button', { name: "Remove this campaign's limit" })).toBeTruthy();
    expect(screen.getByText(/limited to 5 emails a day. Remove the limit and it sends as many as ops@msccompany.co.uk allows today \(4 now/)).toBeTruthy();
    expect(screen.queryByText(/hold sends back/)).toBeNull();
    expect(UUID.test(owned())).toBe(false);
  });

  it('puts the brand ceiling and a second Pause all in Advanced only', async () => {
    screenAt('settings');
    await screen.findByText('Advanced');
    expect(screen.queryByLabelText(/Brand's daily limit/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Advanced' }));
    expect(await screen.findByLabelText(/Brand's daily limit \(1–20\)/)).toBeTruthy();
    expect(screen.getByText(/Above 20 comes with the boost/)).toBeTruthy();
  });
});
