import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Tab, Tabs,
  ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material';
import { apiRequest } from '@/lib/queryClient';
import { pastWithholdAt, useClockTick } from '@/lib/outreachWithhold';
import { OUTREACH_REFRESH_MS, OutreachRecord, useOutreachData } from '@/hooks/useOutreachData';
import { CardSkeleton, Collapsible } from '@/lib/ownerFields';
import { toneColour, type Tone } from '@/lib/outreachTheme';
import { TodayStrip } from '@/components/OutreachToday';
import { AriaTimeline, ComingUp, HomeSection } from '@/components/OutreachHomeParts';
import { useAssistantName } from '@/hooks/useAssistantName';

// OUT-14 (Mike, 30 Oct 2026): the approved dashboard. Brand switcher, Aria's
// summary, Needs you, the pipeline, results for a period and (owner only)
// spend. Every number comes from GET /v1/outreach/dashboard, the same
// function Aria's get_outreach_dashboard tool reads.

type Period = 'today' | 'week' | 'month' | 'all';
const STAGES: [string, string][] = [['found', 'Found'], ['ready', 'Ready'], ['contacted', 'Contacted'], ['replied', 'Replied'],
  ['interested', 'Interested'], ['meeting', 'Meeting'], ['won', 'Won'], ['closed', 'Closed']];
const PERIODS: [Period, string][] = [['today', 'Today'], ['week', 'Last 7 days'], ['month', 'This month'], ['all', 'All time']];

interface Dashboard {
  brand_id: string | null; period: Period; as_of: string; summary: string;
  brands: { id: string; name: string }[];
  pipeline: Record<string, number>;
  results: { contacted: number; emails_sent: number; automatic?: number; replies_you_sent?: number; replied: number; positive: number; reply_rate: number | null;
    positive_rate: number | null; objections: number; bounces: number; meetings: number; wins: number };
  needs_you: { replies_waiting: number; approvals: number; queued_automatically?: number; failures: { emails: number; paused_inboxes: number; awaiting_payment: number };
    erasure_held?: Record<string, { count: number; oldest_days: number }> };
  definitions: Record<string, string>;
  spend?: { period: string; brands: { brand_id: string; name: string; allowance_pence: number; spent_pence: number; topups_pence: number; billing: string; live: boolean }[];
    budget: { budget_pence: number | null; committed_pence: number } };
}
// OUT-13 core (T6): why a contact past their deadline isn't erased yet.
const HELD: Record<string, string> = {
  may_have_sent: 'an email may have been sent, so Business Hero is waiting for confirmation',
  cross_reference: "another contact's record refers to it; it's repaired automatically where safe",
  orphaned_card: "an email card is in an unusual state; it's checked again daily",
  error: "erasure didn't finish; it's retried daily",
};

interface StagePage { stage: string; total: number; items: { id: string; company?: string | null; name?: string | null; role?: string | null; details_withheld?: boolean; withhold_at?: string | null; last_activity_at?: string }[] }

const pounds = (p: number) => `£${(p / 100).toFixed(2)}`;
const rate = (r: number | null) => (r === null ? 'unavailable' : `${(r * 100).toFixed(1)}%`);

export default function OutreachDashboard({ businessId, owner }: { businessId: string; owner: boolean }) {
  const assistantName = useAssistantName();
  const navigate = useNavigate();
  const [brand, setBrand] = useState('all');
  const [period, setPeriod] = useState<Period>('week');
  const [stage, setStage] = useState('');
  const query = brand === 'all' ? `period=${period}` : `period=${period}&brand_id=${brand}`;
  const q = useQuery<Dashboard>({ queryKey: ['outreach-dashboard', businessId, brand, period], retry: false, staleTime: 30000,
    refetchInterval: OUTREACH_REFRESH_MS,
    queryFn: async () => (await apiRequest('GET', `/v1/outreach/dashboard?${query}`)).json() });
  const todayQ = useOutreachData(businessId, 'setup/today');
  const today = todayQ.data as OutreachRecord | undefined;
  if (q.isError) return <Alert severity="warning">The dashboard couldn't load just now. Please try again.</Alert>;
  const d = q.data;
  if (!d) return <Stack spacing={2} aria-label="Loading the dashboard"><CardSkeleton rows={3} label="Loading the dashboard" /><CardSkeleton rows={4} /><CardSkeleton rows={2} /></Stack>;
  const brandName = brand === 'all' ? '' : d.brands.find(b => b.id === brand)?.name || '';
  const r = d.results, n = d.needs_you;
  const failures = n.failures.emails + n.failures.paused_inboxes + n.failures.awaiting_payment;
  const askAria = () => navigate(`/app/assistant/chat?prompt=${encodeURIComponent(
    `How is outreach going${brandName ? ` for ${brandName}` : ''}? Use the outreach dashboard numbers for ${PERIODS.find(p => p[0] === period)?.[1].toLowerCase()}.`)}`);
  return (
    <Stack spacing={2} sx={{ minWidth: 0, overflowWrap: 'anywhere' }} data-testid="outreach-home">
      {d.brands.length > 1 && <Tabs value={brand} onChange={(_, v) => setBrand(v)} variant="scrollable" scrollButtons="auto" aria-label="Brands">
        <Tab value="all" label="All brands" />
        {d.brands.map(b => <Tab key={b.id} value={b.id} label={b.name} />)}
      </Tabs>}

      <HomeSection title="Today" tone="good">
        {todayQ.isLoading ? <CardSkeleton rows={3} label="Loading today" />
          : today && Array.isArray(today.inboxes) && today.inboxes.length > 0 ? <TodayStrip today={today} />
            : <Typography variant="body2" color="text.secondary">Nothing is set up to send yet.</Typography>}
      </HomeSection>

      {today && <ComingUp businessId={businessId} today={today} />}

      <HomeSection title="Needs you" tone={n.replies_waiting || n.approvals || failures ? 'wait' : 'good'}>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
          <Button component={Link} to="/app/outreach/replies" variant={n.replies_waiting ? 'contained' : 'outlined'} sx={{ minHeight: 44 }}>
            {n.replies_waiting} {n.replies_waiting === 1 ? 'reply' : 'replies'} waiting</Button>
          <Button component={Link} to="/app" variant={n.approvals ? 'contained' : 'outlined'} sx={{ minHeight: 44 }}>
            {n.approvals} {n.approvals === 1 ? 'email to approve' : 'emails to approve'}</Button>
          <Chip color={failures ? 'warning' : 'default'} sx={{ alignSelf: 'center' }}
            label={`${failures} ${failures === 1 ? 'problem' : 'problems'}`} />
        </Stack>
        {(n.queued_automatically || 0) > 0 && <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {n.queued_automatically} queued to send automatically. Nothing for you to do.</Typography>}
        {failures > 0 && <Typography variant="body2" sx={{ mt: 1 }}>
          {[n.failures.emails && `${n.failures.emails} email${n.failures.emails === 1 ? '' : 's'} not confirmed in the last 7 days`,
            n.failures.paused_inboxes && `${n.failures.paused_inboxes} inbox${n.failures.paused_inboxes === 1 ? '' : 'es'} paused`,
            n.failures.awaiting_payment && `${n.failures.awaiting_payment} brand${n.failures.awaiting_payment === 1 ? '' : 's'} waiting for payment`]
            .filter(Boolean).join(' · ')}.</Typography>}
        {Object.entries(n.erasure_held || {}).map(([reason, h]) => (
          <Typography key={reason} variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            {`${h.count} contact${h.count === 1 ? '' : 's'} past the 28-day deadline kept for now: ${HELD[reason] || 'being checked'}`}
            {h.oldest_days > 0 ? ` (oldest ${h.oldest_days} day${h.oldest_days === 1 ? '' : 's'}).` : '.'}
          </Typography>))}
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} alignItems={{ sm: 'center' }} justifyContent="space-between" sx={{ mt: 1.5 }}>
          <Typography variant="body2"><strong>{assistantName}:</strong> {d.summary}</Typography>
          <Button variant="outlined" sx={{ minHeight: 44, flexShrink: 0 }} onClick={askAria}>Ask {assistantName}</Button>
        </Stack>
      </HomeSection>

      {today && <AriaTimeline today={today} name={assistantName} />}

      <HomeSection title="Results">
        <ToggleButtonGroup exclusive size="small" value={period} onChange={(_, v) => v && setPeriod(v)} aria-label="Period" sx={{ mb: 1.5, flexWrap: 'wrap' }}>
          {PERIODS.map(([key, label]) => <ToggleButton key={key} value={key} sx={{ minHeight: 44, px: 2 }}>{label}</ToggleButton>)}
        </ToggleButtonGroup>
        <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', sm: 'repeat(3, minmax(0, 1fr))', md: 'repeat(6, minmax(0, 1fr))' } }}>
          <Metric label="Emails sent" value={r.emails_sent} tone="info"
            hint={r.automatic ? `${r.automatic} automatically` : undefined} />
          <Metric label="People contacted" value={r.contacted} tone="info" />
          <Metric label="Replied" value={r.replied} tone="good" hint={`${rate(r.reply_rate)} of those contacted`} />
          <Metric label="Interested" value={r.positive} tone="good" />
          <Metric label="Meetings booked" value={r.meetings} tone="good" />
          <Metric label="Won" value={r.wins} tone="good" />
        </Box>
        {(r.replies_you_sent || 0) > 0 && <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          Replies you sent to people are counted apart: {r.replies_you_sent}.</Typography>}
        <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>
          Emails sent are the ones the email provider accepted (accepted, not necessarily delivered). Meetings and wins are the ones you marked.</Typography>
      </HomeSection>

      <Collapsible title="Pipeline" summary={`${d.pipeline.contacted ?? 0} contacted · ${d.pipeline.replied ?? 0} replied · ${d.pipeline.interested ?? 0} interested`}>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>Each person is counted once, at the furthest stage they've reached. Choose a stage to see who's there.</Typography>
        <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', sm: 'repeat(4, minmax(0, 1fr))', md: 'repeat(8, minmax(0, 1fr))' } }}>
          {STAGES.map(([key, label]) => <Button key={key} variant="outlined" onClick={() => setStage(key)}
            sx={{ flexDirection: 'column', alignItems: 'flex-start', minHeight: 64, textTransform: 'none' }}>
            <Typography variant="h6" component="span">{d.pipeline[key] ?? 0}</Typography>
            <Typography variant="caption" component="span">{label}</Typography>
          </Button>)}
        </Box>
        <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>
          Interest is never counted as a win.</Typography>
      </Collapsible>

      {d.spend && <Collapsible title="Spend this month" summary={`Outreach budget: ${pounds(d.spend.budget.committed_pence)} committed${d.spend.budget.budget_pence !== null ? ` of ${pounds(d.spend.budget.budget_pence)}` : ''}. Only you see this.`}>
        <Stack spacing={1}>
          {d.spend.brands.map(b => <Paper key={b.brand_id} variant="outlined" sx={{ p: 1.5 }}>
            <Typography fontWeight={600}>{b.name} · {b.billing}</Typography>
            <Typography variant="body2">AI research and drafting: {pounds(b.spent_pence)} of its {pounds(b.allowance_pence)} allowance.</Typography>
            {b.topups_pence > 0 && <Typography variant="body2">Top-ups paid this month: {pounds(b.topups_pence)} (each adds a third of its price to the allowance).</Typography>}
          </Paper>)}
          <Typography variant="body2">Outreach budget: {pounds(d.spend.budget.committed_pence)} committed
            {d.spend.budget.budget_pence !== null ? ` of ${pounds(d.spend.budget.budget_pence)}` : ' (no budget set)'} this month.</Typography>
        </Stack>
      </Collapsible>}

      <StageDialog businessId={businessId} brand={brand} stage={stage} owner={owner} close={() => setStage('')} />
    </Stack>
  );
}

function Metric({ label, value, hint, tone = 'info' }: { label: string; value: number | string; hint?: string; tone?: Tone }) {
  return <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 2.5, borderTop: `3px solid ${toneColour(tone)}` }}>
    <Typography sx={{ fontSize: 28, fontWeight: 800, lineHeight: 1.1 }}>{value}</Typography>
    <Typography variant="caption" component="p">{label}</Typography>
    {hint && <Typography variant="caption" color="text.secondary" component="p">{hint}</Typography>}
  </Paper>;
}

function StageDialog({ businessId, brand, stage, owner, close }: { businessId: string; brand: string; stage: string; owner: boolean; close: () => void }) {
  const client = useQueryClient();
  const tick = useClockTick();   // OUT-13 core: hide at the deadline even with no refresh
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState('');   // the person being saved: one click, one change
  const brandParam = brand === 'all' ? '' : `&brand_id=${brand}`;
  const q = useQuery<StagePage>({ queryKey: ['outreach-dashboard-stage', businessId, brand, stage, offset], enabled: !!stage, retry: false,
    refetchInterval: OUTREACH_REFRESH_MS,
    // (loading and error are shown below: an empty dialog never stands for "nobody")
    queryFn: async () => (await apiRequest('GET', `/v1/outreach/dashboard/stage/${stage}?limit=20&offset=${offset}${brandParam}`)).json() });
  async function mark(id: string, outcome: string | null) {
    if (saving) return;
    setError(''); setSaving(id);
    try {
      // `expected` is the mark on screen: if it already changed, the server refuses.
      await apiRequest('POST', `/v1/outreach/dashboard/prospects/${id}/outcome`,
        { outcome, expected: ['meeting', 'won', 'closed'].includes(stage) ? stage : 'none' });
      await Promise.all([
        client.invalidateQueries({ queryKey: ['outreach-dashboard', businessId] }),
        client.invalidateQueries({ queryKey: ['outreach-dashboard-stage', businessId] })]);
    } catch { setError("That couldn't be saved. Please refresh and try again."); }
    finally { setSaving(''); }
  }
  const label = STAGES.find(s => s[0] === stage)?.[1] || '';
  const marked = ['meeting', 'won', 'closed'].includes(stage);
  return <Dialog open={!!stage} onClose={() => { setOffset(0); close(); }} fullWidth maxWidth="sm">
    <DialogTitle>{label}: {q.data?.total ?? '…'} {q.data?.total === 1 ? 'person' : 'people'}</DialogTitle>
    <DialogContent>
      <Stack spacing={1} sx={{ pt: 1 }}>
        {error && <Alert severity="error">{error}</Alert>}
        {q.isLoading && <CardSkeleton rows={3} label="Loading the list" />}
        {q.isError && <Alert severity="warning">This list couldn't load just now. Please try again.</Alert>}
        {q.data?.items.length === 0 && <Typography variant="body2">Nobody is at this stage.</Typography>}
        {q.data?.items.map(p => <Paper key={p.id} variant="outlined" sx={{ p: 1.5 }}>
          <Typography fontWeight={600}>{p.details_withheld || pastWithholdAt(p, tick) ? 'Details withheld' : `${p.name || 'Unnamed'}${p.role ? `, ${p.role}` : ''}`}</Typography>
          <Typography variant="body2">{p.details_withheld || pastWithholdAt(p, tick) ? '' : p.company || ''}{p.last_activity_at ? ` · last activity ${new Date(p.last_activity_at).toLocaleDateString('en-GB')}` : ''}</Typography>
          {owner && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mt: 1 }}>
            {!marked && <Button size="small" variant="outlined" disabled={!!saving} onClick={() => mark(p.id, 'meeting')}>Meeting booked</Button>}
            {stage !== 'won' && <Button size="small" variant="outlined" disabled={!!saving} onClick={() => mark(p.id, 'won')}>Won</Button>}
            {stage !== 'closed' && <Button size="small" disabled={!!saving} onClick={() => mark(p.id, 'closed')}>Closed</Button>}
            {marked && <Button size="small" disabled={!!saving} onClick={() => mark(p.id, null)}>Undo {label.toLowerCase()}</Button>}
          </Stack>}
        </Paper>)}
      </Stack>
    </DialogContent>
    <DialogActions>
      <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</Button>
      <Button disabled={!q.data || offset + 20 >= q.data.total} onClick={() => setOffset(offset + 20)}>Next</Button>
      <Button onClick={() => { setOffset(0); close(); }}>Close</Button>
    </DialogActions>
  </Dialog>;
}
