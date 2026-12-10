import OutreachDashboard from '@/components/OutreachDashboard';
import OutreachEmails from '@/components/OutreachEmails';
import { useState, type ReactNode } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Stack, Tab, Tabs, TextField, Typography } from '@mui/material';
import { useMe } from '@/hooks/useMe';
import { useShellMobile } from '@/hooks/useShellMobile';
import { apiRequest } from '@/lib/queryClient';
import { OutreachRecord, outreachError, useOutreachData, useOutreachOwner, useRefreshOutreach } from '@/hooks/useOutreachData';
import ApprovalCard, { Proposal } from '@/components/ApprovalCard';
import OutreachReplyCard from '@/components/OutreachReplyCard';
import ReplyCeilingBanner from '@/components/ReplyCeilingBanner';
import OutreachSetupWizard, { BoostInbox, LaunchPanel, ChangeSendingMailbox, CopyCampaign, OutreachMailboxes, ResearchPanel, ResearchSummary, useSetupStatus } from '@/components/OutreachSetupWizard';
import { useAssistantName } from '@/hooks/useAssistantName';
const sections = ['overview', 'prospects', 'campaigns', 'replies', 'suppression', 'settings'];
// OUT-28a: plain names; the paths stay as they were so existing links still work.
const LABELS: Record<string, string> = { overview: 'Home', prospects: 'Prospects', campaigns: 'Emails', replies: 'Replies', suppression: 'Opt-outs', settings: 'Settings' };
const href = (section: string) => `/app/outreach${section === 'overview' ? '' : '/' + section}`;
function RecordText({ item }: { item: OutreachRecord }) { return <Stack spacing={.5}>{Object.entries(item).map(([key, value]) => <Typography key={key} variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}><strong>{key.replace(/_/g, ' ')}:</strong> {value == null ? 'Unknown / unavailable' : typeof value === 'object' ? JSON.stringify(value) : String(value)}</Typography>)}</Stack>; }
function QueryState({ query }: { query: ReturnType<typeof useOutreachData> }) {
  return query.isLoading ? <Typography>Loading…</Typography> : query.isError ? <Alert severity="warning">{outreachError(query.error)} <Button onClick={() => query.refetch()}>Reload</Button></Alert> : query.data?.data_quality === 'stale' ? <Alert severity="warning">Some records are stale or expired. Expired knowledge cannot support a reply.</Alert> : query.data?.data_quality === 'none' ? <Typography>None recorded.</Typography> : null;
}
export default function OutreachPage() { const { data: me } = useMe(); return me?.id ? <OutreachDepartment key={me.id} businessId={me.id} /> : <Typography>Loading business…</Typography>; }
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
  if (setup.data && !setup.data.started && owner.data && section === 'overview') return <Stack spacing={2} sx={{ minWidth: 0, '& .MuiButton-root': { minHeight: 44 }, overflowWrap: 'anywhere' }}>
    <Typography variant="h4">Outreach</Typography>
    <OutreachSetupWizard businessId={businessId} />
  </Stack>;
  return <Stack spacing={2} sx={{ minWidth: 0, '& .MuiButton-root': { minHeight: 44 }, overflowWrap: 'anywhere' }}>
    <Typography variant="h4">Outreach</Typography>
    <Typography>{assistantName} prepares; you decide. Every email needs your individual approval. Inbox sync freshness: unknown.</Typography>
    <Button variant="outlined" disabled={!owner.data || busy || !settings.data?.item} onClick={() => write('PATCH', 'settings', { pause_all: true })}>Pause all outreach{settings.data?.item?.pause_all ? ' — paused' : ''}</Button>
    {!owner.data && <Alert severity="info">Inspection only. Write controls require an active owner. The server checks account access on every request.</Alert>}
    {error && <Alert severity="error">{error}</Alert>}{notice && <Alert severity="success">{notice}</Alert>}
    <Tabs value={sections.includes(section) ? section : 'overview'} variant="scrollable" scrollButtons="auto" aria-label="Outreach sections">{sections.map(s => <Tab key={s} value={s} label={LABELS[s]} component={Link} to={href(s)} />)}</Tabs>
    {section === 'overview' && <>{owner.data && <LaunchPanel businessId={businessId} />}<OutreachDashboard businessId={businessId} owner={!!owner.data} /><ResearchSummary businessId={businessId} />{owner.data && <BrandsPanel businessId={businessId} />}</>}
    {section === 'prospects' && <Prospects {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'campaigns' && <Campaigns {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'replies' && <Replies businessId={businessId} offset={offset} mailbox={mailbox} setParams={setParams} />}
    {section === 'suppression' && <Suppressions {...controls} offset={offset} setOffset={n => setParams({ offset: String(n) })} />}
    {section === 'settings' && <><Settings {...controls} />{owner.data && <><ResearchPanel businessId={businessId} /><OutreachMailboxes businessId={businessId} /><ChangeSendingMailbox businessId={businessId} /></>}</>}
  </Stack>;
}
type Controls = { businessId: string; owner: boolean; busy: boolean; write: (method: string, path: string, body: unknown) => Promise<any> };
type Paging = { offset: number; setOffset: (n: number) => void };
function Pages({ offset, setOffset, total }: Paging & { total?: number }) { return <Stack direction="row" spacing={2}><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</Button><Typography sx={{ alignSelf: 'center' }}>{total == null ? 'Total unavailable' : `${total} recorded`}</Typography><Button disabled={total == null || offset + 20 >= total} onClick={() => setOffset(offset + 20)}>Next</Button></Stack>; }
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
  return <><Typography>Eligibility controls permission; a high score does not. Unknown or blocked prospects cannot be enrolled.</Typography><QueryState query={q} />{q.data?.items?.map(p => <Paper key={p.id} variant="outlined" sx={{ p: 2 }}><RecordText item={p} /><Button onClick={() => { setSelected(p.id); setEvidenceOffset(0); setTimelineOffset(0); }}>Evidence and timeline</Button></Paper>)}<Pages {...c} total={q.data?.total} /><Button component={Link} to={href('suppression')}>Manual opt-out</Button><RecordDialog title="Prospect evidence and history" open={!!selected} close={() => setSelected('')}><QueryState query={evidence} />{evidence.data?.items?.map(p => <RecordText key={p.id} item={p} />)}<Pages offset={evidenceOffset} setOffset={setEvidenceOffset} total={evidence.data?.total} /><Typography variant="h6">Timeline — imported and live history</Typography><QueryState query={timeline} />{timeline.data?.items?.map(p => <RecordText key={p.id} item={p} />)}<Pages offset={timelineOffset} setOffset={setTimelineOffset} total={timeline.data?.total} /></RecordDialog></>;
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
  return <><QueryState query={q} />{campaign && <><Typography variant="body2" color="text.secondary">Automatic sending is one switch for the whole business, in Settings.</Typography>{c.owner && <CopyCampaign businessId={c.businessId} campaignId={c.id} />}<RecordText item={campaign} /><TextField label="Campaign name" value={name ?? campaign.name} onChange={e => setName(e.target.value)} /><MailboxChooser value={mailbox ?? campaign.mailbox_id} onChange={setMailbox} accounts={c.accounts} operational={c.mailboxes} /><Typography>After any dispatch history, use a new campaign to change sender.</Typography><TextField type="number" label="This campaign's daily limit (1–20)" value={cap ?? campaign.daily_cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap ?? campaign.daily_cap)} helperText={validCap(cap ?? campaign.daily_cap) ? '20 leaves it to the warm-up and the brand limit' : 'Enter a whole number from 1 to 20'} /><Button disabled={!c.owner || c.busy || !validCap(cap ?? campaign.daily_cap)} onClick={() => c.write('PATCH', `campaigns/${c.id}`, { version: campaign.version, name: name ?? campaign.name, mailbox_id: mailbox ?? campaign.mailbox_id, daily_cap: cap ?? campaign.daily_cap })}>Save campaign changes</Button>
    <Alert severity="info">Edit the three emails on the Emails tab: open the campaign there and press Edit.</Alert>
    <Typography variant="h6">Enrol eligible prospects — maximum five active</Typography><QueryState query={prospects} />{prospects.data?.items?.map(p => <FormControlLabel key={p.id} control={<Checkbox disabled={!c.owner || p.eligibility !== 'eligible' || (!ids.includes(p.id) && ids.length >= 5)} checked={ids.includes(p.id)} onChange={(_, checked) => setIds(checked ? [...ids, p.id] : ids.filter(id => id !== p.id))} />} label={`${p.company || p.name || p.id} · ${p.eligibility}`} />)}<Pages offset={prospectOffset} setOffset={setProspectOffset} total={prospects.data?.total} /><Typography>The server rechecks brand, audience, suppression and other active sequences. Selection alone is not permission.</Typography><Button disabled={!c.owner || c.busy || !ids.length} onClick={async () => { const r = await c.write('POST', `campaigns/${c.id}/enrolments`, { prospect_ids: ids }); if (r) { setResult(r); setIds([]); } }}>Enrol selected prospects</Button><Button disabled={!c.owner || c.busy} onClick={async () => setResult(await c.write('POST', `campaigns/${c.id}/prepare`, {}))}>Prepare next emails</Button><Typography>Preparation only raises due cards. Each card still needs your tap to send.</Typography>{result && <RecordText item={result} />}{actions.isError && <Alert severity="warning">Approval cards unavailable. The existing {assistantName} action API also requires {assistantName} access.</Alert>}{actions.data?.filter(a => a.preview?.campaign_id === c.id).map(a => <ApprovalCard key={`${c.businessId}:${a.id}:${a.version}`} proposal={a} onChanged={refresh} />)}</>}</>;
}
function Replies({ businessId, offset, mailbox, setParams }: { businessId: string; offset: number; mailbox: string; setParams: (p: Record<string, string>) => void }) {
  const accounts = useAccounts(businessId), q = useOutreachData(businessId, `replies?limit=20&offset=${offset}${mailbox ? '&mailbox_id=' + mailbox : ''}`);
  return <><ReplyCeilingBanner businessId={businessId} /><TextField select label="Mailbox filter" value={mailbox} onChange={e => setParams({ mailbox: e.target.value, offset: '0' })}><MenuItem value="">All mailboxes</MenuItem>{accounts.data?.map(a => <MenuItem key={a.id} value={a.id}>{a.email_address} · {a.display_name || a.provider}</MenuItem>)}</TextField><QueryState query={q} />{q.data?.items?.map(r => <OutreachReplyCard key={r.id} businessId={businessId} reply={r} />)}<Pages offset={offset} setOffset={n => setParams({ mailbox, offset: String(n) })} total={q.data?.total} /></>;
}
function Suppressions(c: Controls & Paging) {
  const q = useOutreachData(c.businessId, `suppressions?limit=20&offset=${c.offset}`), [email, setEmail] = useState(''), [confirm, setConfirm] = useState(false);
  return <><Typography>Opt-out applies across this business's campaigns and mailboxes. Already dispatched mail cannot be recalled. No acknowledgement is sent.</Typography><TextField label="Exact email address" type="email" value={email} onChange={e => { setEmail(e.target.value); setConfirm(false); }} /><FormControlLabel control={<Checkbox checked={confirm} onChange={(_, v) => setConfirm(v)} />} label="Confirm opt-out across this business" /><Button disabled={!c.owner || c.busy || !confirm || !email} onClick={async () => { if (await c.write('POST', 'suppressions', { email, reason: 'manual_opt_out' })) { setEmail(''); setConfirm(false); } }}>Record opt-out</Button><QueryState query={q} />{q.data?.items?.map(r => <Paper key={r.id} variant="outlined" sx={{ p: 2 }}><Typography>Address withheld</Typography><RecordText item={r} />{r.prospect_id && <Button component={Link} to={href('prospects')}>View retained prospect records</Button>}</Paper>)}<Pages {...c} total={q.data?.total} /></>;
}
function Settings(c: Controls) {
  const q = useOutreachData(c.businessId, 'settings'), mailboxes = useOutreachData(c.businessId, 'mailboxes?limit=50'), brands = useOutreachData(c.businessId, 'brands?limit=50');
  const [brand, setBrand] = useState(''), [topic, setTopic] = useState(''), [answer, setAnswer] = useState(''), [source, setSource] = useState(''), [date, setDate] = useState('');
  const [knowledgeOffset, setKnowledgeOffset] = useState(0);
  const knowledge = useOutreachData(c.businessId, `knowledge?limit=20&offset=${knowledgeOffset}${brand ? '&brand_id=' + brand : ''}`);
  const [cap, setCap] = useState<number | null>(null), [cc, setCc] = useState<string | null>(null);
  return <><QueryState query={q} /><AutosendSwitch {...c} /><Typography>Emails go on UK weekdays, 09:00–17:00. Each inbox warms up by itself: 5 a day, then 10, then 20; after that you can choose 30 or 40. The lowest of the warm-up, your own limits and the brand's limit wins.</Typography>{q.data?.item && <><RecordText item={q.data.item} /><Button disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { pause_all: !q.data!.item!.pause_all })}>{q.data.item.pause_all ? 'Unpause future checks' : 'Pause all'}</Button><Typography>Unpausing does not resume stopped prospects, grant permissions or send anything.</Typography><TextField label="Daily new emails per brand (1–20)" type="number" value={cap ?? q.data.item.business_daily_cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap ?? q.data.item.business_daily_cap)} helperText={validCap(cap ?? q.data.item.business_daily_cap) ? "A brand's ceiling. Each inbox's warm-up still applies; the lowest limit wins." : 'Enter a whole number from 1 to 20'} /><Button disabled={!c.owner || c.busy || !validCap(cap ?? q.data.item.business_daily_cap)} onClick={() => c.write('PATCH', 'settings', { business_daily_cap: cap ?? q.data!.item!.business_daily_cap })}>Save daily limit</Button><TextField label="Owner CC address" type="email" value={cc ?? q.data.item.owner_cc_address ?? ''} onChange={e => setCc(e.target.value)} /><Button disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { owner_cc_default: true, owner_cc_address: cc ?? q.data!.item!.owner_cc_address })}>Enable CC on future cards</Button><Button disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', 'settings', { owner_cc_default: false })}>Turn CC off</Button><Typography>CC is off by default and pinned on each immutable card.</Typography></>}
    <Button component={Link} to="/app/settings/email">Manage connected mailboxes</Button><QueryState query={mailboxes} />{mailboxes.data?.items?.map(m => <MailboxCap key={`${m.id}:${m.daily_cap}`} {...c} item={m} />)}
    <Typography variant="h6">Knowledge by brand</Typography><TextField select label="Brand" value={brand} onChange={e => { setBrand(e.target.value); setKnowledgeOffset(0); }}><MenuItem value="">Choose brand for a new fact</MenuItem>{brands.data?.items?.map(b => <MenuItem key={b.id} value={b.id}>{b.name}</MenuItem>)}</TextField><QueryState query={knowledge} />{knowledge.data?.items?.map(k => <Paper key={k.id} variant="outlined" sx={{ p: 2 }}><Typography>{brands.data?.items?.find(b => b.id === k.brand_id)?.name || k.brand_id}</Typography><RecordText item={k} />{(k.status !== 'approved' || Date.parse(k.review_due_at) <= Date.now()) && <Alert severity="warning">Unavailable for replies: retired, unapproved or expired.</Alert>}</Paper>)}<Pages offset={knowledgeOffset} setOffset={setKnowledgeOffset} total={knowledge.data?.total} /><TextField label="Topic" value={topic} onChange={e => setTopic(e.target.value)} /><TextField label="Approved answer" multiline minRows={3} value={answer} onChange={e => setAnswer(e.target.value)} /><TextField label="Source reference" value={source} onChange={e => setSource(e.target.value)} /><TextField label="Explicit review date" type="date" InputLabelProps={{ shrink: true }} value={date} onChange={e => setDate(e.target.value)} /><Button disabled={!c.owner || c.busy || !brand || !topic || !answer || !source || !date} onClick={async () => { if (await c.write('POST', 'knowledge', { brand_id: brand, topic, answer, source_reference: source, review_due_at: new Date(date + 'T23:59:59Z').toISOString() })) { setTopic(''); setAnswer(''); setSource(''); setDate(''); } }}>Approve and save knowledge version</Button></>;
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
    <Typography variant="subtitle1">{w?.address || c.item.mailbox_id}</Typography>
    {w && <Typography variant="body2">{warmupLine(w)}</Typography>}
    {c.item.daily_cap < 20 && <Alert severity="info">Your own limit for this inbox is {c.item.daily_cap} a day, so it never sends more than that, whatever its warm-up allows.
      <Button size="small" sx={{ ml: 1 }} disabled={!c.owner || c.busy} onClick={() => c.write('PATCH', `mailboxes/${c.item.mailbox_id}`, { daily_cap: 20 })}>Let the warm-up decide (20)</Button></Alert>}
    {w && w.stage === 20 && <BoostInbox businessId={c.businessId} mailboxId={String(c.item.mailbox_id)} email={c.item.email} compact />}
    <TextField label="Your own limit for this inbox (1–20)" type="number" value={Number.isNaN(cap) ? '' : cap} onChange={e => setCap(e.target.value === '' ? NaN : Number(e.target.value))} error={!validCap(cap)} helperText={validCap(cap) ? '20 means no extra limit' : 'Enter a whole number from 1 to 20'} />
    <Button sx={{ alignSelf: 'flex-start' }} disabled={!c.owner || c.busy || !validCap(cap)} onClick={() => c.write('PATCH', `mailboxes/${c.item.mailbox_id}`, { daily_cap: cap })}>Save inbox limit</Button>
  </Stack></Paper>;
}
