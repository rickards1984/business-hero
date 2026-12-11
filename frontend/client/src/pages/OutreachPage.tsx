import OutreachDashboard from '@/components/OutreachDashboard';
import OutreachEmails from '@/components/OutreachEmails';
import { useState, type ReactNode } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Stack, Tab, Tabs, TextField, Typography } from '@mui/material';
import { useMe } from '@/hooks/useMe';
import { useShellMobile } from '@/hooks/useShellMobile';
import { apiRequest } from '@/lib/queryClient';
import { OutreachRecord, outreachError, useOutreachData, useOutreachOwner, useRefreshOutreach } from '@/hooks/useOutreachData';
import ApprovalCard, { Proposal } from '@/components/ApprovalCard';
import OutreachReplyCard from '@/components/OutreachReplyCard';
import ReplyCeilingBanner from '@/components/ReplyCeilingBanner';
import OutreachSetupWizard, { BoostInbox, HunterPanel, LaunchPanel, ChangeSendingMailbox, CopyCampaign, OutreachMailboxes, ResearchPanel, ResearchSummary, useSetupStatus } from '@/components/OutreachSetupWizard';
import { useAssistantName } from '@/hooks/useAssistantName';
import { CardSkeleton, Collapsible, OwnerFields, type NameLookup } from '@/lib/ownerFields';
import { BRAND, CENTRED } from '@/lib/outreachTheme';
import { CampaignLimitRow, InfoTip, Pill, bindingWords } from '@/components/OutreachLimits';
import { stateTone, stateWords } from '@/components/OutreachToday';
const sections = ['overview', 'prospects', 'campaigns', 'replies', 'suppression', 'settings'];
// OUT-28a: plain names; the paths stay as they were so existing links still work.
const LABELS: Record<string, string> = { overview: 'Home', prospects: 'Prospects', campaigns: 'Emails', replies: 'Replies', suppression: 'Opt-outs', settings: 'Settings' };
const href = (section: string) => `/app/outreach${section === 'overview' ? '' : '/' + section}`;
/** What the header says: it follows the mode (OUT-30 B2). */
export function headerLine(autosendOn: boolean, assistantName: string): string {
  return autosendOn
    ? `${assistantName} sends your approved campaigns by herself within each inbox's daily limit. Replies always wait for you.`
    : `${assistantName} prepares; you decide. Every email needs your individual approval.`;
}
const primary = { background: BRAND.gradient, color: '#fff', '&:hover': { background: BRAND.gradient, filter: 'brightness(1.08)' }, '&.Mui-disabled': { background: 'action.disabledBackground' } };
function QueryState({ query }: { query: ReturnType<typeof useOutreachData> }) {
  return query.isLoading ? <CardSkeleton rows={3} /> : query.isError ? <Alert severity="warning">{outreachError(query.error)} <Button onClick={() => query.refetch()}>Reload</Button></Alert> : query.data?.data_quality === 'stale' ? <Alert severity="warning">Some records are stale or expired. Expired knowledge cannot support a reply.</Alert> : query.data?.data_quality === 'none' ? <Typography>None recorded.</Typography> : null;
}
export default function OutreachPage() { const { data: me } = useMe(); return me?.id ? <OutreachDepartment key={me.id} businessId={me.id} /> : <Box sx={CENTRED}><CardSkeleton rows={4} label="Loading Outreach" /></Box>; }
function OutreachDepartment({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const location = useLocation(), [params, setParams] = useSearchParams();
  const section = location.pathname.split('/')[3] || 'overview';
  const offset = Math.max(0, Number(params.get('offset')) || 0), mailbox = params.get('mailbox') || '';
  const owner = useOutreachOwner(businessId), refresh = useRefreshOutreach(businessId);
  const settings = useOutreachData(businessId, 'settings');
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  async function write(method: string, path: string, body: unknown) {
    setBusy(true); setError(''); setNotice('');
    try { const result = await (await apiRequest(method, '/v1/outreach/' + path, body)).json(); refresh(); setNotice('Saved. No email was sent.'); return result; }
    catch (e) { setError(outreachError(e)); refresh(); return null; } finally { setBusy(false); }
  }
  const controls = { businessId, owner: !!owner.data, busy, write };
  const setup = useSetupStatus(businessId);
  // OUT-15: the owner sees the wizard until outreach is STARTED (not merely complete).
  // Only the main Outreach page shows the wizard, so its links to settings open them.
  const autosend = useOutreachData(businessId, 'setup/autosend').data as OutreachRecord | undefined;
  // OUT-30 B2: the header follows the mode; only a valid, switched-on permission says "by herself".
  const autosendOn = !!autosend?.on && autosend?.valid !== false;
  if (setup.data && !setup.data.started && owner.data && section === 'overview') return <Stack spacing={2} sx={{ ...CENTRED, '& .MuiButton-root': { minHeight: 44 }, overflowWrap: 'anywhere' }}>
    <Typography variant="h4">Outreach</Typography>
    <OutreachSetupWizard businessId={businessId} />
  </Stack>;
  return <Stack spacing={2} sx={{ ...CENTRED, '& .MuiButton-root': { minHeight: 44 }, overflowWrap: 'anywhere' }}>
    <Box sx={{ borderRadius: 3, p: { xs: 2, sm: 3 }, color: '#fff', background: BRAND.gradient }}>
      <Typography variant="h4" component="h1" sx={{ fontWeight: 800 }}>Outreach</Typography>
      <Typography sx={{ mt: 0.5, opacity: 0.95 }}>{headerLine(autosendOn, assistantName)}</Typography>
    </Box>
    <Button variant="outlined" color={settings.data?.item?.pause_all ? 'warning' : 'inherit'} sx={{ alignSelf: 'flex-start' }}
      disabled={!owner.data || busy || !settings.data?.item || !!settings.data?.item?.pause_all} onClick={() => write('PATCH', 'settings', { pause_all: true })}>
      {settings.data?.item?.pause_all ? 'All outreach is paused' : 'Pause all outreach'}</Button>
    {!owner.data && <Alert severity="info">You can look but not change anything here. Only the business owner can make changes.</Alert>}
    {error && <Alert severity="error">{error}</Alert>}{notice && <Alert severity="success">{notice}</Alert>}
    <Tabs value={sections.includes(section) ? section : 'overview'} variant="scrollable" scrollButtons="auto" aria-label="Outreach sections"
      TabIndicatorProps={{ style: { background: BRAND.indigo, height: 3 } }}>{sections.map(s => <Tab key={s} value={s} label={LABELS[s]} component={Link} to={href(s)} sx={{ minHeight: 48 }} />)}</Tabs>
    {section === 'overview' && <>{owner.data && <LaunchPanel businessId={businessId} />}<OutreachDashboard businessId={businessId} owner={!!owner.data} /><ResearchSummary businessId={businessId} />{owner.data && <BrandsPanel businessId={businessId} />}</>}
    {section === 'prospects' && <Prospects {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'campaigns' && <Campaigns {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'replies' && <Replies businessId={businessId} offset={offset} mailbox={mailbox} setParams={setParams} />}
    {section === 'suppression' && <Suppressions {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'settings' && <Settings {...controls} />}
  </Stack>;
}
type Controls = { businessId: string; owner: boolean; busy: boolean; write: (method: string, path: string, body: unknown) => Promise<any> };
type Paging = { offset: number; setOffset: (n: number) => void };
function Pages({ offset, setOffset, total }: Paging & { total?: number }) { return <Stack direction="row" spacing={2}><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</Button><Typography sx={{ alignSelf: 'center' }}>{total == null ? '' : `${total} in all`}</Typography><Button disabled={total == null || offset + 20 >= total} onClick={() => setOffset(offset + 20)}>Next</Button></Stack>; }
// OUT-18: each brand, product or service at a glance, and setting up another
// (or finishing one) by repeating the steps, any time after outreach starts.
function BrandsPanel({ businessId }: { businessId: string }) {
  const setup = useSetupStatus(businessId);
  const [mode, setMode] = useState<'' | 'add' | 'continue'>('');
  const brands = setup.data?.brands || [];
  if (mode) return <OutreachSetupWizard businessId={businessId} adding={mode === 'add'} onClose={() => setMode('')} />;
  return <Paper variant="outlined" sx={{ p: 2 }}><Stack spacing={1.5}>
    <Typography variant="h6">Your brands, products and services</Typography>
    {brands.map(b => <Stack key={b.id} direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 600 }}>{b.name}</Typography>
      <Chip size="small" color={b.ready ? 'success' : 'default'} label={b.ready ? 'Ready' : 'Setup not finished'} />
      {b.mailbox_address && <Typography variant="body2" color="text.secondary">{b.mailbox_address}</Typography>}
      <Typography variant="body2" color="text.secondary">{b.audiences.filter(a => a.approved).length} audience(s)</Typography>
    </Stack>)}
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
      <Button variant="outlined" onClick={() => setMode('add')}>+ Set up another business, service or product</Button>
      {brands.some(b => !b.ready) && <Button onClick={() => setMode('continue')}>Continue setup</Button>}
    </Stack>
  </Stack></Paper>;
}
function RecordDialog({ title, open, close, children }: { title: string; open: boolean; close: () => void; children: ReactNode }) { const mobile = useShellMobile(); return <Dialog open={open} onClose={close} fullScreen={mobile} fullWidth maxWidth="md"><DialogTitle>{title}</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1, overflowWrap: 'anywhere' }}>{children}</Stack></DialogContent><DialogActions><Button onClick={close}>Close</Button></DialogActions></Dialog>; }
function Prospects(c: Controls & Paging) {
  const q = useOutreachData(c.businessId, `prospects?limit=20&offset=${c.offset}`), [selected, setSelected] = useState('');
  const [evidenceOffset, setEvidenceOffset] = useState(0), [timelineOffset, setTimelineOffset] = useState(0);
  const evidence = useOutreachData(c.businessId, `prospects/${selected}/evidence?limit=20&offset=${evidenceOffset}`, !!selected), timeline = useOutreachData(c.businessId, `prospects/${selected}/timeline?limit=20&offset=${timelineOffset}`, !!selected);
  return <><Typography>Only people marked as able to be emailed can be enrolled. A high score is not permission.</Typography><QueryState query={q} />{q.data?.items?.map(p => <Paper key={p.id} variant="outlined" sx={{ p: 2, borderRadius: 3 }}><OwnerFields item={p} /><Button onClick={() => { setSelected(p.id); setEvidenceOffset(0); setTimelineOffset(0); }}>Evidence and timeline</Button></Paper>)}<Pages {...c} total={q.data?.total} /><Button component={Link} to={href('suppression')}>Manual opt-out</Button><RecordDialog title="Prospect evidence and history" open={!!selected} close={() => setSelected('')}><QueryState query={evidence} />{evidence.data?.items?.map(p => <Paper key={p.id} variant="outlined" sx={{ p: 1.5 }}><OwnerFields item={p} /></Paper>)}<Pages offset={evidenceOffset} setOffset={setEvidenceOffset} total={evidence.data?.total} /><Typography variant="h6">What has happened with them, imported and live</Typography><QueryState query={timeline} />{timeline.data?.items?.map(p => <Paper key={p.id} variant="outlined" sx={{ p: 1.5 }}><OwnerFields item={p} /></Paper>)}<Pages offset={timelineOffset} setOffset={setTimelineOffset} total={timeline.data?.total} /></RecordDialog></>;
}
function useAccounts(businessId: string) { return useQuery<OutreachRecord[]>({ queryKey: ['outreach', businessId, 'email-accounts'], queryFn: async () => { const d = await (await apiRequest('GET', '/v1/email/accounts')).json(); return d.accounts || d; }, retry: false }); }
function MailboxChooser({ value, onChange, accounts, operational }: { value: string; onChange: (s: string) => void; accounts: OutreachRecord[]; operational: OutreachRecord[] }) {
  return <TextField select label="Explicit sender mailbox" value={value} onChange={e => onChange(e.target.value)} fullWidth><MenuItem value="">Choose a mailbox</MenuItem>{accounts.map(a => { const m = operational.find(m => m.mailbox_id === a.id); return <MenuItem key={a.id} value={a.id} disabled={a.is_connected === false || a.status === 'disconnected' || !['google', 'microsoft', 'gmail', 'outlook'].includes(a.provider)} sx={{ whiteSpace: 'normal' }}>{a.email_address} · {a.display_name || a.label || 'No label'} · {a.provider} · {m?.health_status || 'unverified'} / {m?.enabled ? 'enabled' : 'blocked'}</MenuItem>; })}</TextField>;
}
function Campaigns(c: Controls & Paging) {
  const brands = useOutreachData(c.businessId, 'brands?limit=50'), mailboxes = useOutreachData(c.businessId, 'mailboxes?limit=50'), accounts = useAccounts(c.businessId);
  const [selected, setSelected] = useState(''), [creating, setCreating] = useState(false), [name, setName] = useState(''), [brand, setBrand] = useState(''), [mailbox, setMailbox] = useState(''), [cap, setCap] = useState(20);
  return <><OutreachEmails businessId={c.businessId} owner={c.owner} onSettings={setSelected} /><Stack direction="row"><Button disabled={!c.owner} onClick={() => setCreating(true)}>+ New campaign</Button></Stack>
    <RecordDialog title="New draft campaign" open={creating} close={() => setCreating(false)}><TextField label="Name" value={name} onChange={e => setName(e.target.value)} /><TextField select label="Brand" value={brand} onChange={e => setBrand(e.target.value)}>{brands.data?.items?.map(b => <MenuItem key={b.id} value={b.id}>{b.name}</MenuItem>)}</TextField><MailboxChooser value={mailbox} onChange={setMailbox} accounts={accounts.data || []} operational={mailboxes.data?.items || []} />{accounts.isError && <Alert severity="warning">Mailbox identities unavailable. Email connection access is separately required.</Alert>}<Typography>Unverified mailboxes remain blocked. Your general email default never changes this sender.</Typography><TextField type="number" label="This campaign's daily limit (1–20)" value={Number.isNaN(cap) ? '' : cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap)} helperText={validCap(cap) ? '20 leaves it to the warm-up and the brand limit' : 'Enter a whole number from 1 to 20'} /><Button disabled={!c.owner || c.busy || !name || !brand || !mailbox} onClick={async () => { if (await c.write('POST', 'campaigns', { name, brand_id: brand, mailbox_id: mailbox, daily_cap: cap })) { setCreating(false); setName(''); setMailbox(''); } }}>Save draft</Button></RecordDialog>
    <RecordDialog title="Campaign settings" open={!!selected} close={() => setSelected('')}>{selected && <CampaignDetail key={selected} {...c} id={selected} accounts={accounts.data || []} mailboxes={mailboxes.data?.items || []} />}</RecordDialog></>;
}
/** Names for the ids a record carries, so a screen shows addresses and never ids. */
function lookupOf(accounts: OutreachRecord[]): NameLookup {
  return { mailbox_id: Object.fromEntries(accounts.map(a => [String(a.id), String(a.email_address)])) };
}
function CampaignDetail(c: Controls & { id: string; accounts: OutreachRecord[]; mailboxes: OutreachRecord[] }) {
  const assistantName = useAssistantName();
  const q = useOutreachData(c.businessId, `campaigns/${c.id}`);
  const [prospectOffset, setProspectOffset] = useState(0);
  const prospects = useOutreachData(c.businessId, `prospects?limit=20&offset=${prospectOffset}`);
  const refresh = useRefreshOutreach(c.businessId);
  const [ids, setIds] = useState<string[]>([]), [result, setResult] = useState<OutreachRecord | null>(null);
  const [name, setName] = useState<string | null>(null), [mailbox, setMailbox] = useState<string | null>(null), [cap, setCap] = useState<number | null>(null);
  const actions = useQuery<Proposal[]>({ queryKey: ['aria-actions', c.businessId], refetchInterval: 5 * 60 * 1000, queryFn: async () => (await (await apiRequest('GET', '/v1/aria/actions')).json()).actions || [] });
  const campaign = q.data?.item;
  return <><QueryState query={q} />{campaign && <><Typography variant="body2" color="text.secondary">Automatic sending is one switch for the whole business, in Settings.</Typography>{c.owner && <CopyCampaign businessId={c.businessId} campaignId={c.id} />}<OwnerFields item={campaign} lookup={lookupOf(c.accounts)} /><TextField label="Campaign name" value={name ?? campaign.name} onChange={e => setName(e.target.value)} /><MailboxChooser value={mailbox ?? campaign.mailbox_id} onChange={setMailbox} accounts={c.accounts} operational={c.mailboxes} /><Typography>After any dispatch history, use a new campaign to change sender.</Typography><TextField type="number" label="This campaign's daily limit (1–20)" value={cap ?? campaign.daily_cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap ?? campaign.daily_cap)} helperText={validCap(cap ?? campaign.daily_cap) ? '20 leaves it to the warm-up and the brand limit' : 'Enter a whole number from 1 to 20'} /><Button disabled={!c.owner || c.busy || !validCap(cap ?? campaign.daily_cap)} onClick={() => c.write('PATCH', `campaigns/${c.id}`, { version: campaign.version, name: name ?? campaign.name, mailbox_id: mailbox ?? campaign.mailbox_id, daily_cap: cap ?? campaign.daily_cap })}>Save campaign changes</Button>
    <Alert severity="info">Edit the three emails on the Emails tab: open the campaign there and press Edit.</Alert>
    <Typography variant="h6">Enrol eligible prospects — maximum five active</Typography><QueryState query={prospects} />{prospects.data?.items?.map(p => <FormControlLabel key={p.id} control={<Checkbox disabled={!c.owner || p.eligibility !== 'eligible' || (!ids.includes(p.id) && ids.length >= 5)} checked={ids.includes(p.id)} onChange={(_, checked) => setIds(checked ? [...ids, p.id] : ids.filter(id => id !== p.id))} />} label={`${p.company || p.name || 'A prospect'} · ${p.eligibility === 'eligible' ? 'can be emailed' : 'not yet able to be emailed'}`} />)}<Pages offset={prospectOffset} setOffset={setProspectOffset} total={prospects.data?.total} /><Typography>The server rechecks brand, audience, suppression and other active sequences. Selection alone is not permission.</Typography><Button disabled={!c.owner || c.busy || !ids.length} onClick={async () => { const r = await c.write('POST', `campaigns/${c.id}/enrolments`, { prospect_ids: ids }); if (r) { setResult(r); setIds([]); } }}>Enrol selected prospects</Button><Button disabled={!c.owner || c.busy} onClick={async () => setResult(await c.write('POST', `campaigns/${c.id}/prepare`, {}))}>Prepare next emails</Button><Typography>Preparation only raises due cards. Each card still needs your tap to send.</Typography>{result && <OwnerFields item={result} />}{actions.isError && <Alert severity="warning">Approval cards unavailable. The existing {assistantName} action API also requires {assistantName} access.</Alert>}{actions.data?.filter(a => a.preview?.campaign_id === c.id).map(a => <ApprovalCard key={`${c.businessId}:${a.id}:${a.version}`} proposal={a} onChanged={refresh} />)}</>}</>;
}
function Replies({ businessId, offset, mailbox, setParams }: { businessId: string; offset: number; mailbox: string; setParams: (p: Record<string, string>) => void }) {
  const accounts = useAccounts(businessId), q = useOutreachData(businessId, `replies?limit=20&offset=${offset}${mailbox ? '&mailbox_id=' + mailbox : ''}`);
  return <><ReplyCeilingBanner businessId={businessId} /><TextField select label="Mailbox filter" value={mailbox} onChange={e => setParams({ mailbox: e.target.value, offset: '0' })}><MenuItem value="">All mailboxes</MenuItem>{accounts.data?.map(a => <MenuItem key={a.id} value={a.id}>{a.email_address} · {a.display_name || a.provider}</MenuItem>)}</TextField><QueryState query={q} />{q.data?.items?.map(r => <OutreachReplyCard key={r.id} businessId={businessId} reply={r} />)}<Pages offset={offset} setOffset={n => setParams({ mailbox, offset: String(n) })} total={q.data?.total} /></>;
}
function Suppressions(c: Controls & Paging) {
  const q = useOutreachData(c.businessId, `suppressions?limit=20&offset=${c.offset}`), [email, setEmail] = useState(''), [confirm, setConfirm] = useState(false);
  return <><Typography>Opt-out applies across this business's campaigns and mailboxes. Already dispatched mail cannot be recalled. No acknowledgement is sent.</Typography><TextField label="Exact email address" type="email" value={email} onChange={e => { setEmail(e.target.value); setConfirm(false); }} /><FormControlLabel control={<Checkbox checked={confirm} onChange={(_, v) => setConfirm(v)} />} label="Confirm opt-out across this business" /><Button disabled={!c.owner || c.busy || !confirm || !email} onClick={async () => { if (await c.write('POST', 'suppressions', { email, reason: 'manual_opt_out' })) { setEmail(''); setConfirm(false); } }}>Record opt-out</Button><QueryState query={q} />{q.data?.items?.map(r => <Paper key={r.id} variant="outlined" sx={{ p: 2 }}><Typography>Address withheld</Typography><OwnerFields item={r} />{r.prospect_id && <Button component={Link} to={href('prospects')}>View retained prospect records</Button>}</Paper>)}<Pages {...c} total={q.data?.total} /></>;
}
function Settings(c: Controls) {
  const q = useOutreachData(c.businessId, 'settings'), mailboxes = useOutreachData(c.businessId, 'mailboxes?limit=50'), brands = useOutreachData(c.businessId, 'brands?limit=50');
  const todayQ = useOutreachData(c.businessId, 'setup/today'), autoQ = useOutreachData(c.businessId, 'setup/autosend');
  const [brand, setBrand] = useState(''), [topic, setTopic] = useState(''), [answer, setAnswer] = useState(''), [source, setSource] = useState(''), [date, setDate] = useState('');
  const [knowledgeOffset, setKnowledgeOffset] = useState(0);
  const knowledge = useOutreachData(c.businessId, `knowledge?limit=20&offset=${knowledgeOffset}${brand ? '&brand_id=' + brand : ''}`);
  const [cap, setCap] = useState<number | null>(null), [cc, setCc] = useState<string | null>(null);
  const assistantName = useAssistantName();
  const today = todayQ.data as OutreachRecord | undefined, auto = autoQ.data as OutreachRecord | undefined;
  const boxes = (today?.limits?.inboxes || []) as OutreachRecord[];
  const item = q.data?.item;
  // B4: each section is one line until opened. Nothing here is a guess: each line is read from the same rows the screen below it shows.
  const autoSummary = !auto ? 'Checking' : auto.on ? (auto.valid ? `On: ${assistantName} sends approved campaigns by herself` : 'On, but paused') : auto.campaign_grants > 0 ? 'On for some campaigns' : 'Off: you approve each email';
  const limitsSummary = boxes.filter(i => i.state !== 'not_registered').map(i => `${i.address || 'An inbox'}: up to ${i.cold_limit} today`).join(' · ') || 'No inbox is set up yet';
  const mailboxSummary = boxes.length ? `${boxes.length} ${boxes.length === 1 ? 'inbox' : 'inboxes'}: ${boxes.map(i => i.address).filter(Boolean).join(', ')}` : 'No inbox yet';
  return <Stack spacing={1.5} data-testid="settings-sections"><QueryState query={q} />
    <Collapsible title="Automatic sending" summary={autoSummary}><AutosendSwitch {...c} /></Collapsible>
    <Collapsible title="Daily limits" summary={limitsSummary}><DailyLimits {...c} today={today} mailboxes={mailboxes.data?.items || []} loading={todayQ.isLoading} /></Collapsible>
    <Collapsible title="Mailboxes" summary={mailboxSummary}><Stack spacing={1.5}>
      <Button component={Link} to="/app/settings/email" variant="outlined" sx={{ alignSelf: 'flex-start' }}>Manage connected mailboxes</Button>
      {c.owner && <OutreachMailboxes businessId={c.businessId} />}</Stack></Collapsible>
    {c.owner && <Collapsible title="Research and budget" summary="What the scouts look for each weekday, and what it costs"><ResearchPanel businessId={c.businessId} withHunter={false} /></Collapsible>}
    {c.owner && <Collapsible title="Hunter" summary="An optional add-on that finds named decision-makers"><HunterPanel businessId={c.businessId} /></Collapsible>}
    <Collapsible title={`What ${assistantName} knows`} summary="The approved facts she may use when she suggests a reply"><Stack spacing={1.5}>
      <Typography variant="body2" color="text.secondary">Replies only ever use facts you approved, and only until their review date.</Typography>
      <TextField select label="Brand" value={brand} onChange={e => { setBrand(e.target.value); setKnowledgeOffset(0); }}><MenuItem value="">Choose brand for a new fact</MenuItem>{brands.data?.items?.map(b => <MenuItem key={b.id} value={b.id}>{b.name}</MenuItem>)}</TextField><QueryState query={knowledge} />{knowledge.data?.items?.map(k => <Paper key={k.id} variant="outlined" sx={{ p: 2 }}><Typography sx={{ fontWeight: 700 }}>{brands.data?.items?.find(b => b.id === k.brand_id)?.name || ''}</Typography><OwnerFields item={k} />{(k.status !== 'approved' || Date.parse(k.review_due_at) <= Date.now()) && <Alert severity="warning">Unavailable for replies: retired, unapproved or expired.</Alert>}</Paper>)}<Pages offset={knowledgeOffset} setOffset={setKnowledgeOffset} total={knowledge.data?.total} /><TextField label="Topic" value={topic} onChange={e => setTopic(e.target.value)} /><TextField label="Approved answer" multiline minRows={3} value={answer} onChange={e => setAnswer(e.target.value)} /><TextField label="Source reference" value={source} onChange={e => setSource(e.target.value)} /><TextField label="Explicit review date" type="date" InputLabelProps={{ shrink: true }} value={date} onChange={e => setDate(e.target.value)} /><Button disabled={!c.owner || c.busy || !brand || !topic || !answer || !source || !date} onClick={async () => { if (await c.write('POST', 'knowledge', { brand_id: brand, topic, answer, source_reference: source, review_due_at: new Date(date + 'T23:59:59Z').toISOString() })) { setTopic(''); setAnswer(''); setSource(''); setDate(''); } }}>Approve and save knowledge version</Button></Stack></Collapsible>
    <Collapsible title="CC and opt-outs" summary={item ? (item.owner_cc_default ? `Copying ${item.owner_cc_address || 'you'} on every email` : 'Not copying you on emails') : 'Checking'}>
      {item && <Stack spacing={1.5}>
        <TextField label="Owner CC address" type="email" value={cc ?? item.owner_cc_address ?? ''} onChange={e => setCc(e.target.value)} />
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
          <Button variant="contained" sx={primary} disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { owner_cc_default: true, owner_cc_address: cc ?? item.owner_cc_address })}>Copy me on future emails</Button>
          <Button variant="outlined" disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { owner_cc_default: false })}>Stop copying me</Button>
        </Stack>
        <Typography variant="body2">The copy is fixed on each email when it is prepared. People who opt out are never emailed again by any campaign or inbox.</Typography>
        <Button component={Link} to={href('suppression')} variant="outlined" sx={{ alignSelf: 'flex-start' }}>Opt-outs</Button>
      </Stack>}
    </Collapsible>
    <Collapsible title="Advanced" summary="The brand's daily limit, the sending inbox, and pause all">
      {item && <Stack spacing={1.5}>
        <TextField label="Brand's daily limit (1–20)" type="number" value={cap ?? item.business_daily_cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))}
          error={!validCap(cap ?? item.business_daily_cap)} helperText={validCap(cap ?? item.business_daily_cap) ? "The most new emails a brand sends in a day, across all its inboxes. 1–20. Above 20 comes with the boost, when " + assistantName + " offers it." : 'Enter a whole number from 1 to 20'} />
        <Button variant="contained" sx={{ ...primary, alignSelf: 'flex-start' }} disabled={!c.owner || c.busy || !validCap(cap ?? item.business_daily_cap)} onClick={() => c.write('PATCH', 'settings', { business_daily_cap: cap ?? item.business_daily_cap })}>Save the brand's limit</Button>
        <Button variant="outlined" sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { pause_all: !item.pause_all })}>{item.pause_all ? 'Start outreach again' : 'Pause all outreach'}</Button>
        <Typography variant="body2">Starting again does not restart stopped people, grant permission or send anything by itself.</Typography>
        <OwnerFields item={item} />
      </Stack>}
      {c.owner && <ChangeSendingMailbox businessId={c.businessId} />}
    </Collapsible>
  </Stack>;
}
/** The one daily limit per inbox (OUT-30 D1): a number, a sentence, and each campaign's own limit only when it is the one binding. */
function DailyLimits(c: Controls & { today?: OutreachRecord; mailboxes: OutreachRecord[]; loading: boolean }) {
  const limits = c.today?.limits as OutreachRecord | undefined;
  const [own, setOwn] = useState<Record<string, number>>({});
  if (c.loading) return <CardSkeleton rows={4} label="Loading the limits" />;
  if (!limits) return <Typography variant="body2" color="text.secondary">The limits aren't available just now.</Typography>;
  const boxes = (limits.inboxes as OutreachRecord[]).filter(i => i.state !== 'not_registered');
  if (!boxes.length) return <Typography variant="body2" color="text.secondary">No inbox is set up for outreach yet.</Typography>;
  const step = (i: OutreachRecord) => i.stage === 20 ? (i.boost > 20 ? `boosted to ${i.boost}` : 'fully warmed up') : `warm-up step ${i.stage === 5 ? 1 : 2} of 3`;
  return <Stack spacing={2}>
    <Typography variant="body2" color="text.secondary">One number for each inbox. The lowest of its warm-up, your own limit, the brand's limit and its safety ceiling is the one that applies.</Typography>
    {boxes.map(i => {
      const mine = (limits.campaigns as OutreachRecord[]).filter(k => k.mailbox_id === i.mailbox_id);
      const record = c.mailboxes.find(m => String(m.mailbox_id) === String(i.mailbox_id));
      return <Paper key={i.mailbox_id} variant="outlined" sx={{ p: 2, borderRadius: 3 }}><Stack spacing={1.5}>
        <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
          <Typography sx={{ fontWeight: 700, overflowWrap: 'anywhere' }}>{i.address}</Typography>
          <Pill tone={stateTone(i.state)}>{stateWords(i.state)}</Pill>
        </Stack>
        <Typography sx={{ fontSize: 22, fontWeight: 800 }}>Up to {i.cold_limit} today <Box component="span" sx={{ fontSize: 14, fontWeight: 500, color: 'text.secondary' }}>({step(i)}; {i.cold_used} sent so far)</Box></Typography>
        <Stack direction="row" alignItems="center" flexWrap="wrap" columnGap={0.5}>
          <Typography variant="body2" sx={{ flex: '1 1 240px' }}>Held back today by {bindingWords(i.binding)}.{i.next_step?.text ? ` Next: ${i.next_step.text}.` : ''}</Typography>
          <InfoTip>A new inbox starts at 5 emails a day, then 10, then 20, moving up by itself while its record stays clean. You can ask for less with your own limit, never more than the warm-up allows.</InfoTip>
        </Stack>
        {record && <MailboxCap {...c} item={record} />}
        {mine.map(k => <Box key={k.campaign_id}><Typography variant="body2" sx={{ fontWeight: 700, mb: 0.5 }}>{k.name || 'A campaign'}</Typography>
          <CampaignLimitRow campaignLimit={k.limit} inbox={i.address} inboxHeadroom={i.headroom} warmingUp={i.stage !== 20} binding={k.binding}
            disabled={!c.owner || c.busy} onRemove={n => c.write('PUT', `campaigns/${k.campaign_id}/daily-cap`, { daily_cap: n })} />
          <Stack direction="row" spacing={1} alignItems="flex-start" sx={{ mt: 1 }}>
            <TextField size="small" type="number" label="This campaign's limit (1–20)" value={own[k.campaign_id] ?? k.limit} onChange={e => setOwn({ ...own, [k.campaign_id]: e.target.value === '' ? NaN : Number(e.target.value) })}
              error={!validCap(own[k.campaign_id] ?? k.limit)} sx={{ flex: '1 1 160px' }} />
            <Button variant="outlined" disabled={!c.owner || c.busy || !validCap(own[k.campaign_id] ?? k.limit) || (own[k.campaign_id] ?? k.limit) === k.limit}
              onClick={() => c.write('PUT', `campaigns/${k.campaign_id}/daily-cap`, { daily_cap: own[k.campaign_id] })}>Save limit</Button>
          </Stack></Box>)}
      </Stack></Paper>;
    })}
  </Stack>;
}
export function validCap(n: unknown): boolean { return Number.isInteger(n) && (n as number) >= 1 && (n as number) <= 20; }
// OUT-29 B3: one switch for the whole business (Mike, 10 Dec 2026, decision A).
function AutosendSwitch(c: Controls) {
  const q = useOutreachData(c.businessId, 'setup/autosend');
  const st = q.data as OutreachRecord | undefined;
  if (!st) return null;
  return <Paper variant="outlined" sx={{ p: 2 }}><Stack spacing={1}>
    <Typography variant="h6">Automatic sending</Typography>
    {st.on ? <>
      <Typography>{st.valid ? 'On: approved campaigns send by themselves within each inbox\'s limit, 90–120 seconds apart. Replies always wait for you.' : `On, but paused: ${st.reason}`}</Typography>
      <Button sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy} onClick={() => c.write('DELETE', 'setup/autosend', {})}>Switch off</Button>
    </> : st.campaign_grants > 0 ? <>
      <Typography>{st.campaign_grants} campaign{st.campaign_grants === 1 ? '' : 's'} still send{st.campaign_grants === 1 ? 's' : ''} automatically under the older per-campaign setting.</Typography>
      <Button sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy} onClick={() => c.write('DELETE', 'setup/autosend', {})}>Switch off</Button>
    </> : st.needed > 0 ? <Typography>Off. Approve {st.needed} more email{st.needed === 1 ? '' : 's'} yourself and you can switch it on.</Typography> : <>
      <Typography>Off. You've approved {st.earned} emails yourself, so you can let approved campaigns send by themselves.</Typography>
      <Button variant="contained" sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy} onClick={() => c.write('POST', 'setup/autosend', {})}>Switch on</Button>
    </>}
  </Stack></Paper>;
}
export function warmupLine(w: OutreachRecord): string {
  const parts = [`Today's limit: ${w.limit} (${w.binding === 'your limit' ? 'your own limit for this inbox' : w.binding === 'provider' ? "the email provider's limit" : `warm-up stage ${w.stage}`})`, `${w.sending_days} sending day${w.sending_days === 1 ? '' : 's'}`];
  if (w.next && w.next.sending_days_to_go > 0) parts.push(`${w.next.stage} a day after ${w.next.sending_days_to_go} more sending day${w.next.sending_days_to_go === 1 ? '' : 's'}`);
  else if (w.next && (w.unmet || []).length) parts.push(`stays at ${w.stage} until: ${w.unmet.join('; ')}`);
  else if (w.next) parts.push(`${w.next.stage} a day from its next morning check`);
  return parts.join(' · ');
}
function MailboxCap(c: Controls & { item: OutreachRecord }) {
  const [cap, setCap] = useState<number>(c.item.daily_cap);
  const w = useOutreachData(c.businessId, `setup/inboxes/${c.item.mailbox_id}/warmup`).data as OutreachRecord | undefined;
  return <Paper variant="outlined" sx={{ p: 2 }}><Stack spacing={1}>
    <Typography variant="subtitle2">Your own limit for this inbox</Typography>
    {w && <Typography variant="body2">{warmupLine(w)}</Typography>}
    {c.item.daily_cap < 20 && <Alert severity="info">Your own limit for this inbox is {c.item.daily_cap} a day, so it never sends more than that, whatever its warm-up allows.
      <Button size="small" sx={{ ml: 1 }} disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', `mailboxes/${c.item.mailbox_id}`, { daily_cap: 20 })}>Let the warm-up decide (20)</Button></Alert>}
    {w && w.stage === 20 && <BoostInbox businessId={c.businessId} mailboxId={String(c.item.mailbox_id)} email={c.item.email} compact />}
    <TextField label="Your own limit for this inbox (1–20)" type="number" value={Number.isNaN(cap) ? '' : cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap)} helperText={validCap(cap) ? '20 means no extra limit' : 'Enter a whole number from 1 to 20'} />
    <Button sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy || !validCap(cap)} onClick={() => c.write('PATCH', `mailboxes/${c.item.mailbox_id}`, { daily_cap: cap })}>Save inbox limit</Button>
  </Stack></Paper>;
}
