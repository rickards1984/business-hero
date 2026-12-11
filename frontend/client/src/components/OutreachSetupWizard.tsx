// OUT-15 — the owner's outreach setup wizard, and changing the sending
// mailbox. Every step saves on the server, so the owner can leave and come
// back. Aria's drafts are suggestions: nothing takes effect until the owner
// approves it, and nothing here sends an email.
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Checkbox, Chip, CircularProgress,
  FormControlLabel, MenuItem, Paper, Stack, Step, StepContent, StepLabel, Stepper, TextField, Typography,
} from '@mui/material';
import { ExpandMore } from '@mui/icons-material';
import { useOutreachOwner } from '@/hooks/useOutreachData';
import { apiRequest } from '@/lib/queryClient';
import { outreachError } from '@/hooks/useOutreachData';
import { useAssistantName } from '@/hooks/useAssistantName';

type StepState = 'done' | 'todo' | 'blocked';
export interface BrandAudience { id: string; description: string; segments?: string[]; regions?: string[]; sources?: string[]; approved: boolean; campaign: null | { id: string; name: string; mailbox_id: string; approved: boolean; other_inbox: boolean; ready: boolean } }
export interface BrandProfile { offer?: string; audience?: string; proof?: string; tone?: string; ask?: string; website?: string }
export interface BrandSetup { id: string; name: string; sender_identity: string; profile?: BrandProfile; mailbox_id: string | null; mailbox_address: string | null; mailbox_ok: boolean; privacy: boolean; audiences: BrandAudience[]; ready: boolean }
export interface SetupStatus { steps: Record<string, StepState>; next: string | null; complete: boolean; started: boolean; brands?: BrandSetup[] }
interface Account { id: string; email_address: string; display_name?: string | null; provider: string }
interface GuideRecord { what: 'spf' | 'dkim' | 'dmarc'; type: string; host: string; host_label?: string; action: string; current?: string | string[] | null; value?: string | null; why: string; steps?: string[]; help_url?: string }
interface Guide { domain: string; mail_provider: string; records: GuideRecord[]; email_to_helper: { subject: string; body: string };
  dns_host: { key: string; name: string | null; help_url: string | null; domain_connect: { supported: boolean; available: boolean } } }
interface Health { status: 'pass' | 'fail'; advice: string[]; evidence: Record<string, unknown>; enabled?: boolean; hold?: string | null; guide?: Guide }

export const STEPS: { key: string; label: string; optional?: boolean }[] = [
  { key: 'brand', label: 'What you do outreach for' },
  { key: 'mailboxes', label: 'Sending inbox' },
  { key: 'audience', label: "Who it contacts, and why" },
  { key: 'privacy', label: 'Privacy notice' },
  { key: 'knowledge', label: 'Facts {assistant} may use', optional: true },
  { key: 'limits', label: 'Daily limits' },
  { key: 'campaign', label: 'The emails for each audience' },
];

/** A step's label, with the business's name for its assistant (MSG-2a). */
export function stepLabel(step: { label: string }, assistantName: string): string {
  return step.label.replace('{assistant}', assistantName);
}

const setupPath = (path: string) => `/v1/outreach/setup/${path}`;

// Every cached list is keyed by business, so switching business never shows
// another business's choices (Codex OUT-15 review 1).
const BusinessKey = createContext('');
const useBusinessKey = () => useContext(BusinessKey);

export function useSetupStatus(businessId: string, enabled = true) {
  return useQuery<SetupStatus>({
    queryKey: ['outreach-setup', businessId], enabled: !!businessId && enabled,
    queryFn: async () => (await apiRequest('GET', setupPath('status'))).json(),
    staleTime: 10000, retry: false,
  });
}

function useAccounts(businessId: string) {
  return useQuery<Account[]>({
    queryKey: ['email-accounts', businessId],
    queryFn: async () => {
      const data = await (await apiRequest('GET', '/v1/email/accounts')).json();
      return Array.isArray(data) ? data : (data.accounts || data.items || []);
    },
    retry: false,
  });
}

// OUT-20 (Mike's click test): say what is happening while a step saves or
// Aria writes, so a few seconds' wait never looks like nothing happened.
function doingLabel(method: string, path: string, assistantName: string): string {
  if (path === 'begin') return 'Getting outreach ready…';
  if (path.startsWith('brands') && path.includes('/privacy/draft')) return `${assistantName} is drafting your privacy notice…`;
  if (path.includes('/privacy/approve')) return 'Publishing your privacy notice…';
  if (path.startsWith('brands')) return 'Saving your brand…';
  if (path.endsWith('/check')) return "Checking your domain's email settings — this takes a few seconds…";
  if (path.startsWith('mailboxes')) return 'Adding the mailbox…';
  if (path === 'audience/draft') return `${assistantName} is drafting why contacting them is fair — about 10 seconds…`;
  if (path.startsWith('audience')) return 'Saving your approval…';
  if (path === 'campaign') return `${assistantName} is writing your three emails — usually 10–20 seconds…`;
  if (path.endsWith('/redraft')) return `${assistantName} is rewriting the emails with your notes…`;
  if (path === 'finish') return 'Starting outreach…';
  return method === 'GET' ? 'Loading…' : 'Saving…';
}

function useCall(businessId: string) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [doing, setDoing] = useState('');
  const [error, setError] = useState('');
  async function call<T = any>(method: string, path: string, body?: unknown): Promise<T | null> {
    setBusy(true); setError(''); setDoing(doingLabel(method, path, assistantName));
    try {
      const result = await (await apiRequest(method, setupPath(path), body)).json();
      // Refresh only what the change affects (refreshing every outreach view made each step slower).
      client.invalidateQueries({ queryKey: ['outreach-setup', businessId] });
      client.invalidateQueries({ queryKey: ['outreach', businessId, 'launch'] });   // OUT-20
      if (/^(campaign|campaigns\/|mailboxes|finish)/.test(path)) client.invalidateQueries({ queryKey: ['outreach', businessId] });
      return result as T;
    } catch (e) {
      const text = e instanceof Error ? e.message : '';
      // The server explains a refusal in plain words; show it.
      setError(/^\d{3}:\s*/.test(text) ? text.replace(/^\d{3}:\s*/, '').replace(/^\{"detail":"?|"?\}$/g, '') : outreachError(e));
      return null;
    } finally { setBusy(false); setDoing(''); }
  }
  return { call, busy, error, doing };
}

const MAGIC = ['Making a little magic…', 'Nearly there…', 'Still working on it…'];

export function Working({ label }: { label: string }) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!label) { setTick(0); return; }
    const t = window.setInterval(() => setTick(n => n + 1), 5000);
    return () => window.clearInterval(t);
  }, [label]);
  if (!label) return null;
  return (
    <Stack direction="row" spacing={1.5} alignItems="center" role="status" aria-live="polite"
      sx={{ p: 1.25, borderRadius: 2, bgcolor: 'action.hover' }}>
      <CircularProgress size={18} />
      <Typography variant="body2">{label}{tick > 0 ? ` ${MAGIC[(tick - 1) % MAGIC.length]}` : ''}</Typography>
    </Stack>
  );
}

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button size="small" variant="outlined" onClick={async () => {
      try { await navigator.clipboard.writeText(text); setDone(true); window.setTimeout(() => setDone(false), 2000); } catch { /* copy by hand */ }
    }}>{done ? 'Copied ✓' : label}</Button>
  );
}

// OUT-18: outreach is set up per brand, product or service — its own inbox,
// its own audiences, one email sequence per audience. Setup is finished when
// one brand is ready; another is set up by repeating the steps.
const REQUIRED_STEPS = STEPS.filter(s => !s.optional).map(s => s.key);

function brandSteps(brand: BrandSetup | undefined, knowledge: StepState | undefined): Record<string, StepState> {
  return {
    brand: brand ? 'done' : 'todo',
    mailboxes: brand?.mailbox_ok ? 'done' : 'todo',
    audience: brand?.audiences.some(a => a.approved) ? 'done' : (brand ? 'todo' : 'blocked'),
    privacy: brand?.privacy ? 'done' : 'todo',
    knowledge: knowledge || 'todo',
    limits: 'done',
    campaign: brand?.audiences.some(a => a.approved && a.campaign?.ready) ? 'done' : 'todo',
  };
}

export default function OutreachSetupWizard({ businessId, adding = false, onClose }: {
  businessId: string; adding?: boolean; onClose?: () => void;
}) {
  const assistantName = useAssistantName();
  const status = useSetupStatus(businessId);
  const accounts = useAccounts(businessId);
  const api = useCall(businessId);
  const [active, setActive] = useState<string | null>(adding ? 'brand' : null);
  const [brandId, setBrandId] = useState('');
  const [newBrand, setNewBrand] = useState(adding);
  // A ready brand shows its summary unless the owner opens one of its steps
  // (Codex OUT-18 part B review 1: finishing the steps must reach the summary).
  const [revisiting, setRevisiting] = useState(false);
  const brands = status.data?.brands || [];
  const brand = brandId ? brands.find(b => b.id === brandId)
    : newBrand ? undefined : (brands.find(b => !b.ready) || brands[0]);
  const steps = brandSteps(brand, status.data?.steps?.knowledge);
  const begun = !!status.data && (brands.length > 0 || Object.values(status.data.steps || {}).some(x => x === 'done'));
  const current = active || REQUIRED_STEPS.find(k => steps[k] !== 'done') || 'campaign';
  const choose = (id: string) => { setBrandId(id); setNewBrand(false); setActive(null); setRevisiting(false); };
  const another = () => { setBrandId(''); setNewBrand(true); setActive('brand'); setRevisiting(false); };
  const showReady = !!brand?.ready && !revisiting;

  if (status.isLoading) return <Typography>Loading setup…</Typography>;
  if (status.isError) return <Alert severity="warning">{outreachError(status.error)}</Alert>;

  return (
    <BusinessKey.Provider value={businessId}>
    <Paper variant="outlined" sx={{ p: { xs: 2, sm: 3 } }}>
      <Stack spacing={2}>
        <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" flexWrap="wrap" useFlexGap>
          <Typography variant="h5">{brand ? `Set up outreach for ${brand.name}` : 'Set up outreach'}</Typography>
          {onClose && <Button onClick={onClose}>Close</Button>}
        </Stack>
        <Typography color="text.secondary">
          Each brand, product or service you promote gets its own inbox, its own audiences and its own emails.
          Steps save as you go. {assistantName} drafts the wording; you edit and approve everything. Nothing is sent until you
          approve it.
        </Typography>
        <Working label={api.doing} />
        {api.error && (current !== 'brand' || showReady) && <Alert severity="error">{api.error}</Alert>}
        {!begun && (
          <Button variant="contained" disabled={api.busy} onClick={() => api.call('POST', 'begin')}>
            Start setting up outreach
          </Button>
        )}
        {brands.length > 1 && (
          <TextField select label="Setting up" value={brand?.id || ''} onChange={e => choose(e.target.value)}>
            {brands.map(b => <MenuItem key={b.id} value={b.id}>{b.name}{b.ready ? ' · ready' : ' · in progress'}</MenuItem>)}
          </TextField>
        )}
        {showReady && brand ? (
          <BrandReady brand={brand} started={!!status.data?.started} busy={api.busy}
            onAnother={another} onStart={() => api.call('POST', 'finish')} onClose={onClose}
            onReview={() => { setActive('mailboxes'); setRevisiting(true); }} />
        ) : (
          <Stepper orientation="vertical" nonLinear activeStep={STEPS.findIndex(s => s.key === current)}>
            {STEPS.map(step => (
              <Step key={step.key} completed={steps[step.key] === 'done'}>
                <StepLabel
                  optional={step.optional ? <Typography variant="caption">Optional, can be done later</Typography> : undefined}
                  onClick={() => { setActive(step.key); if (brand?.ready) setRevisiting(true); }} sx={{ cursor: 'pointer' }}
                >
                  {stepLabel(step, assistantName)}
                </StepLabel>
                <StepContent>
                  {step.key === 'brand' && <BrandsStep api={api} brands={brands} current={brand}
                    onSaved={choose} onNext={() => setActive('mailboxes')} onChoose={choose} />}
                  {step.key === 'mailboxes' && <><MailboxStep api={api} accounts={accounts.data || []} />
                    {brand && <BrandInbox api={api} brand={brand} accounts={accounts.data || []} />}</>}
                  {step.key === 'audience' && (brand ? <AudiencesStep key={brand.id} api={api} brand={brand} /> : <NeedBrand />)}
                  {step.key === 'privacy' && (brand ? <PrivacyStep key={brand.id} api={api} brand={brand} /> : <NeedBrand />)}
                  {step.key === 'knowledge' && <KnowledgeStep brandId={brand?.id || ''} />}
                  {step.key === 'limits' && <LimitsStep />}
                  {step.key === 'campaign' && (brand ? <EmailsStep key={brand.id} api={api} brand={brand} /> : <NeedBrand />)}
                </StepContent>
              </Step>
            ))}
          </Stepper>
        )}
        {brand?.ready && revisiting && <Button sx={{ alignSelf: 'flex-start' }} onClick={() => setRevisiting(false)}>Back to {brand.name}'s summary</Button>}
        {status.data?.complete && !status.data.started && !showReady && (
          <Box>
            <Button variant="contained" size="large" disabled={api.busy} onClick={() => api.call('POST', 'finish')}>
              Start outreach
            </Button>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              Starting sends nothing. {assistantName} prepares emails; you approve each one.
            </Typography>
          </Box>
        )}
      </Stack>
    </Paper>
    </BusinessKey.Provider>
  );
}

type Api = ReturnType<typeof useCall>;

function NeedBrand() {
  return <Alert severity="info">Add what you do outreach for first.</Alert>;
}

function BrandReady({ brand, started, busy, onAnother, onStart, onClose, onReview }: {
  brand: BrandSetup; started: boolean; busy: boolean; onAnother: () => void; onStart: () => void; onClose?: () => void;
  onReview: () => void;
}) {
  const assistantName = useAssistantName();
  const audiences = brand.audiences.filter(a => a.approved && a.campaign?.ready);
  return (
    <Alert severity="success" icon={false} sx={{ '& .MuiAlert-message': { width: '100%' } }}>
      <Stack spacing={1.5}>
        <Typography variant="h6">{brand.name} is ready.</Typography>
        <Typography variant="body2">
          {assistantName} will look for {audiences.map(a => a.description.toLowerCase()).join('; ') || 'your audiences'} and
          draft {audiences.length === 1 ? `the "${audiences[0].campaign!.name}" emails` : 'the right emails for each'}
          {brand.mailbox_address ? `, sent from ${brand.mailbox_address}` : ''}. You approve every email before it goes.
        </Typography>
        <Typography variant="body2">
          <strong>Have another business, service or product to promote?</strong> Set it up the same way: it gets its
          own inbox, its own audiences and its own emails.
        </Typography>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          <Button variant="outlined" onClick={onAnother}>+ Set up another</Button>
          <Button onClick={onReview}>Review or change {brand.name}'s setup</Button>
          {!started && <Button variant="contained" disabled={busy} onClick={onStart}>Start outreach</Button>}
          {started && onClose && <Button variant="contained" onClick={onClose}>Done</Button>}
        </Stack>
      </Stack>
    </Alert>
  );
}

function BrandsStep({ api, brands, current, onSaved, onNext, onChoose }: {
  api: Api; brands: BrandSetup[]; current?: BrandSetup; onSaved: (id: string) => void; onNext: () => void;
  onChoose: (id: string) => void;
}) {
  const assistantName = useAssistantName();
  const blank = { name: '', sender: '', profile: {} as BrandProfile };
  const [rows, setRows] = useState([blank]);
  const [editing, setEditing] = useState('');
  // Mike's click test (25 Oct 2026): saving gave no sign it had worked, and the
  // step moved on by itself. Now it says what was saved and stays here, so
  // another brand can be added; "Next" moves on when the owner is ready.
  const [saved, setSaved] = useState<string[]>([]);
  const filled = rows.filter(r => r.name.trim() && r.sender.trim());
  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">
        Add each brand, product or service you want to win customers for: for example "New Body Gym", or
        "FitFutures". Most businesses need just one.
      </Typography>
      <Alert severity="info" icon={false}>
        <strong>The more {assistantName} knows, the better your emails.</strong> {assistantName} writes your outreach from these details:
        what you offer, who it's for, why people choose you, how you like to sound and what you'd like them to do.
        A few honest, specific sentences make the difference between an email that gets a reply and one that
        reads like spam. You can change these at any time.
      </Alert>
      {brands.length > 0 && (
        <Stack spacing={1}>
          {brands.map(b => (
            <Paper key={b.id} variant="outlined" sx={{ p: 1.5, borderColor: current?.id === b.id ? 'primary.main' : undefined }}>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <Typography sx={{ fontWeight: 600 }}>{b.name}</Typography>
                <Chip size="small" color={b.ready ? 'success' : 'default'} label={b.ready ? 'Ready' : 'In progress'} />
                {b.mailbox_address && <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>{b.mailbox_address}</Typography>}
                {current?.id !== b.id && <Button size="small" onClick={() => onChoose(b.id)}>Set up</Button>}
                <Button size="small" onClick={() => setEditing(editing === b.id ? '' : b.id)}>
                  {editing === b.id ? 'Close' : 'Edit details'}
                </Button>
              </Stack>
              {!b.profile?.offer && editing !== b.id &&
                <Typography variant="caption" color="text.secondary">Add what you offer and who it's for, so {assistantName} can write better emails.</Typography>}
              {editing === b.id && <BrandEditor api={api} brand={b} onDone={() => setEditing('')} />}
            </Paper>
          ))}
        </Stack>
      )}
      {rows.map((row, i) => (
        <Paper key={i} variant="outlined" sx={{ p: 1.5 }}>
          <Stack spacing={1}>
            <TextField label="Brand, product or service" value={row.name}
              onChange={e => setRows(rows.map((r, j) => j === i ? { ...r, name: e.target.value } : r))} />
            <TextField label="Who it's sent by (shown in every email footer)" helperText='e.g. "New Body Gym Ltd"'
              value={row.sender} onChange={e => setRows(rows.map((r, j) => j === i ? { ...r, sender: e.target.value } : r))} />
            <ProfileFields value={row.profile} onChange={profile => setRows(rows.map((r, j) => j === i ? { ...r, profile } : r))} />
            {rows.length > 1 && <Button size="small" sx={{ alignSelf: 'flex-start' }}
              onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</Button>}
          </Stack>
        </Paper>
      ))}
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        <Button variant="text" onClick={() => setRows([...rows, blank])}>+ Add another brand, product or service</Button>
        <Button variant="contained" disabled={api.busy || filled.length === 0} onClick={async () => {
          let first = '';
          const names: string[] = [];
          setSaved([]);
          for (const r of filled) {
            const out = await api.call<{ id: string }>('POST', 'brands', { name: r.name.trim(), sender_identity: r.sender.trim(), profile: r.profile });
            if (!out) {
              setSaved(names);
              setRows(rows.filter(x => !names.includes(x.name.trim())));   // keep what didn't save, to try again
              return;
            }
            names.push(r.name.trim());
            first = first || out.id;
          }
          setSaved(names);
          setRows([blank]);
          if (first) onSaved(first);
        }}>{api.busy ? 'Saving…' : 'Save'}</Button>
        {brands.length > 0 && <Button variant="outlined" onClick={onNext}>Next: sending inbox</Button>}
      </Stack>
      {saved.length > 0 && <Alert severity="success">Saved: {saved.join(', ')}. Add another below, or go on to the sending inbox.</Alert>}
      {api.error && <Alert severity="error">Not saved: {api.error}</Alert>}
    </Stack>
  );
}

const PROFILE_LABELS: [keyof BrandProfile, string, string][] = [
  ['offer', 'What you offer', 'e.g. Free 12-week Level 3 fitness interns who support your members and staff'],
  ['audience', "Who it's for", 'e.g. Independent gyms and health clubs in Essex and Kent'],
  ['proof', 'Why people choose you', 'e.g. 120 interns placed since 2019; Ofsted-rated training provider'],
  ['tone', 'How you like to sound', 'e.g. Friendly, direct, no jargon'],
  ['ask', "What you'd like them to do", 'e.g. A 15-minute call this week'],
  ['website', 'Website (optional)', 'e.g. https://newbodyhf.co.uk/fitfutures'],
];

// OUT-22 (Mike): room to say plenty, and the limit shown before it's reached,
// never discovered after typing. Matches the server (outreach_setup.PROFILE_LIMITS).
const PROFILE_MAX = 4000;
const WEBSITE_MAX = 1000;

function ProfileFields({ value, onChange }: { value: BrandProfile; onChange: (v: BrandProfile) => void }) {
  const assistantName = useAssistantName();
  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2">Tell {assistantName} about it (recommended)</Typography>
      <Typography variant="body2" color="text.secondary">
        The more {assistantName} knows, the better her emails. Up to {PROFILE_MAX.toLocaleString()} characters for each answer
        (roughly 600 words); the counter shows how much room is left.
      </Typography>
      {PROFILE_LABELS.map(([key, label, hint]) => {
        const max = key === 'website' ? WEBSITE_MAX : PROFILE_MAX;
        const used = (value[key] || '').length;
        return (
          <TextField key={key} label={label} placeholder={hint} value={value[key] || ''} multiline={key !== 'website'}
            minRows={key === 'offer' || key === 'proof' ? 2 : 1}
            inputProps={{ maxLength: max }}
            helperText={key === 'website' && !used ? undefined : `${used.toLocaleString()} / ${max.toLocaleString()}`}
            FormHelperTextProps={{ sx: { textAlign: 'right', color: used >= max ? 'warning.main' : undefined } }}
            onChange={e => onChange({ ...value, [key]: e.target.value.slice(0, max) })} />
        );
      })}
    </Stack>
  );
}

function BrandEditor({ api, brand, onDone }: { api: Api; brand: BrandSetup; onDone: () => void }) {
  const [name, setName] = useState(brand.name);
  const [sender, setSender] = useState(brand.sender_identity);
  const [profile, setProfile] = useState<BrandProfile>(brand.profile || {});
  return (
    <Stack spacing={1} sx={{ mt: 1.5 }}>
      <TextField label="Brand, product or service" value={name} onChange={e => setName(e.target.value)} />
      <TextField label="Who it's sent by (shown in every email footer)" value={sender} onChange={e => setSender(e.target.value)} />
      <ProfileFields value={profile} onChange={setProfile} />
      <Button variant="contained" sx={{ alignSelf: 'flex-start' }} disabled={api.busy || !name.trim() || !sender.trim()}
        onClick={async () => {
          if (await api.call('PATCH', `brands/${brand.id}`, { name: name.trim(), sender_identity: sender.trim(), profile })) onDone();
        }}>Save changes</Button>
    </Stack>
  );
}

function BrandInbox({ api, brand, accounts }: { api: Api; brand: BrandSetup; accounts: Account[] }) {
  return (
    <Stack spacing={1} sx={{ mt: 2 }} key={brand.id}>
      <TextField select label={`Send ${brand.name} emails from`} value={brand.mailbox_id || ''}
        helperText={brand.mailbox_id && !brand.mailbox_ok ? 'Check this mailbox above before it can send.' :
          'Each brand sends from its own inbox. Your general email default never changes this.'}
        onChange={e => api.call('POST', 'brands', { name: brand.name, sender_identity: brand.sender_identity, default_mailbox_id: e.target.value })}>
        {accounts.map(a => <MenuItem key={a.id} value={a.id}>{a.email_address}</MenuItem>)}
      </TextField>
    </Stack>
  );
}

function MailboxStep({ api, accounts }: { api: Api; accounts: Account[] }) {
  const businessId = useBusinessKey();
  const client = useQueryClient();
  const [results, setResults] = useState<Record<string, Health>>({});
  async function addAndCheck(id: string) {
    // No cap on a check: a new mailbox starts at 5 and an existing limit is kept.
    if (!(await api.call('POST', 'mailboxes', { mailbox_id: id }))) return;
    const health = await api.call<Health>('POST', `mailboxes/${id}/check`);
    if (health) setResults(r => ({ ...r, [id]: health }));
  }
  // OUT-20: while a mailbox needs attention and this page is open, check it
  // again every few minutes, so nobody has to keep pressing "Check again".
  const failing = Object.entries(results).filter(([, h]) => h.status !== 'pass').map(([id]) => id);
  const rounds = useRef(0);
  const running = useRef(false);
  useEffect(() => {
    if (!failing.length) { rounds.current = 0; return; }
    let live = true;
    const t = window.setInterval(async () => {
      if (rounds.current >= 20) return window.clearInterval(t);
      if (running.current) return;                       // never overlap a slow round
      running.current = true; rounds.current += 1;
      try {
        for (const id of failing) {
          if (!live) return;
          try {
            const health = await (await apiRequest('POST', setupPath(`mailboxes/${id}/check`))).json();
            if (!live) return;
            setResults(r => ({ ...r, [id]: health }));
            if (health?.status === 'pass') {                // readiness and mailbox lists change with it
              client.invalidateQueries({ queryKey: ['outreach-setup', businessId] });
              client.invalidateQueries({ queryKey: ['outreach', businessId] });
            }
          } catch { /* the next round tries again */ }
        }
      } finally { running.current = false; }
    }, 180000);
    return () => { live = false; window.clearInterval(t); };
  }, [failing.join(',')]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">
        Tick the mailboxes that may send outreach. Each is checked automatically so your emails don't land in spam.
        New mailboxes start at 5 emails a day, rising to 10, then 20, as they build a sending history.
      </Typography>
      <Button component={Link} to="/app/settings/email" variant="text" sx={{ alignSelf: 'flex-start' }}>
        Connect another mailbox
      </Button>
      {accounts.length === 0 && <Alert severity="info">No mailboxes connected yet.</Alert>}
      {accounts.map(a => {
        const health = results[a.id];
        return (
          <Paper key={a.id} variant="outlined" sx={{ p: 1.5 }}>
            <Stack spacing={1}>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                <Typography sx={{ overflowWrap: 'anywhere' }}>{a.email_address}</Typography>
                {a.display_name && <Chip size="small" label={a.display_name} />}
                {health && <Chip size="small" color={health.status === 'pass' && !health.hold ? 'success' : 'warning'}
                  label={health.hold ? 'On hold' : health.status === 'pass' ? 'Ready' : 'Needs attention'} />}
              </Stack>
              <Button size="small" variant="outlined" disabled={api.busy} onClick={() => addAndCheck(a.id)}>
                {health ? 'Check again' : 'Use for outreach and check'}
              </Button>
              {health?.hold && <Alert severity="warning" sx={{ overflowWrap: 'anywhere' }}>Its records are fine, but this mailbox is on hold: {health.hold}. A passing check never lifts a hold.</Alert>}
              {health && health.status !== 'pass' && (health.guide
                ? <DnsHelp guide={health.guide} />
                : health.advice?.map(line => <Alert key={line} severity="info" sx={{ overflowWrap: 'anywhere' }}>{line}</Alert>))}
            </Stack>
          </Paper>
        );
      })}
    </Stack>
  );
}

// OUT-20 (Mike): a failed check explained plainly, with a choice of ways to fix it.
function DnsHelp({ guide }: { guide: Guide }) {
  const host = guide.dns_host;
  const where = host.name ? `at ${host.name}` : 'wherever your domain is managed';
  const [asked, setAsked] = useState('');
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState('');
  const conversation = useRef('');   // kept if escalation fails, so a retry never opens a second conversation
  // Say what is actually needed (Codex OUT-20 review 4): adding, changing, or only checking.
  const n = guide.records.length;
  const actions = new Set(guide.records.map(r => r.action));
  const verb = [...actions].every(a => a === 'add') ? 'adding' : [...actions].every(a => a === 'unknown') ? 'checking' : 'adding or changing';
  return (
    <Stack spacing={1}>
      <Alert severity="warning" icon={false}>
        <strong>Your emails aren't yet proven to come from you</strong>, so more of them may land in spam. To fix
        it, {n === 1 ? 'one setting needs' : `${n} settings need`} {verb} on {guide.domain} {where}. It usually takes
        about 10 minutes, and we'll keep checking for you.
      </Alert>
      <Accordion disableGutters>
        <AccordionSummary expandIcon={<ExpandMore />}><Typography sx={{ fontWeight: 600 }}>I'll do it myself</Typography></AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1.5}>
            <Typography variant="body2">
              {host.name ? <>Your domain's settings (DNS) are managed at <strong>{host.name}</strong>. Log in there, open
                {' '}{guide.domain}, then its DNS settings.</> : <>Log in where your domain's settings (DNS) are managed — often
                where you bought the domain, or your web designer's account.</>}
              {host.help_url && <> <a href={host.help_url} target="_blank" rel="noreferrer">Their guide</a>.</>}
            </Typography>
            {guide.records.map((r, i) => (
              <Paper key={r.what} variant="outlined" sx={{ p: 1.5 }}>
                <Stack spacing={0.75}>
                  <Typography variant="subtitle2">
                    {i + 1}. {r.what === 'spf' ? 'Sender check (SPF)' : r.what === 'dkim' ? 'Email signature (DKIM)' : 'Email policy (DMARC)'}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">{r.why}</Typography>
                  {r.steps && <Box component="ol" sx={{ m: 0, pl: 2.5 }}>{r.steps.map(step => <li key={step}><Typography variant="body2">{step}</Typography></li>)}</Box>}
                  {r.help_url && <Typography variant="body2"><a href={r.help_url} target="_blank" rel="noreferrer">{guide.mail_provider}'s guide</a></Typography>}
                  {r.value && <>
                    <Typography variant="body2">
                      {r.action === 'edit' ? 'Edit the existing' : 'Add a'} <strong>{r.type}</strong> record · name/host{' '}
                      {r.host_label === 'leave it blank' ? <strong>leave it blank</strong> : <code>{r.host_label || r.host}</code>}
                      {r.action === 'edit' ? ', so it reads:' : ' · value:'}
                    </Typography>
                    <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                      <Box component="code" sx={{ p: 0.75, bgcolor: 'action.hover', borderRadius: 1, overflowWrap: 'anywhere' }}>{r.value}</Box>
                      <CopyButton text={r.value} />
                    </Stack>
                    {r.action === 'edit' && typeof r.current === 'string' && <Typography variant="caption" color="text.secondary">It currently reads: {r.current}</Typography>}
                  </>}
                </Stack>
              </Paper>
            ))}
          </Stack>
        </AccordionDetails>
      </Accordion>
      <Accordion disableGutters>
        <AccordionSummary expandIcon={<ExpandMore />}><Typography sx={{ fontWeight: 600 }}>Send this to my web person or IT</Typography></AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1}>
            <Typography variant="body2">Copy this email and send it to whoever looks after your website or domain.</Typography>
            <Typography variant="body2"><strong>Subject:</strong> {guide.email_to_helper.subject}</Typography>
            <Box component="pre" sx={{ m: 0, p: 1.25, bgcolor: 'action.hover', borderRadius: 1, whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: 14 }}>
              {guide.email_to_helper.body}
            </Box>
            <Stack direction="row" spacing={1}>
              <CopyButton text={guide.email_to_helper.body} label="Copy the email" />
              <CopyButton text={guide.email_to_helper.subject} label="Copy the subject" />
            </Stack>
          </Stack>
        </AccordionDetails>
      </Accordion>
      {/* "Connect my domain now" (Domain Connect) appears here once a provider has accepted our template. */}
      <Accordion disableGutters>
        <AccordionSummary expandIcon={<ExpandMore />}><Typography sx={{ fontWeight: 600 }}>Set it up for me (paid)</Typography></AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1}>
            <Typography variant="body2">
              Our team can make these changes with you for a one-off fee. We'll confirm the price before doing anything.
            </Typography>
            {asked ? <Alert severity="success">{asked}</Alert> : (
              <Button variant="outlined" sx={{ alignSelf: 'flex-start' }} disabled={asking} onClick={async () => {
                setAsking(true); setAskError('');
                try {
                  if (!conversation.current) {
                    const chat = await (await apiRequest('POST', '/v1/support/chat', {
                      content: `Please help me set up email authentication (SPF/DKIM/DMARC) for ${guide.domain} so outreach can send. `
                        + `DNS is managed ${where}. I'd like the paid set-up service.` })).json();
                    if (!chat?.conversation_id) throw new Error('no conversation');
                    conversation.current = chat.conversation_id;
                    if (chat.escalated) { setAsked("Thanks. Our team will be in touch with the price, usually within one working day. You'll see the conversation in Help & Support."); return; }
                  }
                  await apiRequest('POST', '/v1/support/escalate', { conversation_id: conversation.current });
                  setAsked("Thanks. Our team will be in touch with the price, usually within one working day. You'll see the conversation in Help & Support.");
                } catch { setAskError("We couldn't send that just now. Please try again, or use Help & Support."); }
                finally { setAsking(false); }
              }}>{asking ? 'Sending…' : 'Ask our team'}</Button>
            )}
            {askError && <Alert severity="error">{askError}</Alert>}
          </Stack>
        </AccordionDetails>
      </Accordion>
      <Typography variant="caption" color="text.secondary">
        We'll check again automatically every few minutes while this page is open, and every morning anyway.
      </Typography>
    </Stack>
  );
}

function AudiencesStep({ api, brand }: { api: Api; brand: BrandSetup }) {
  const assistantName = useAssistantName();
  const [adding, setAdding] = useState(brand.audiences.length === 0);
  const [again, setAgain] = useState<BrandAudience | null>(null);    // OUT-23 Part B: re-approve with Hunter
  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">
        Add each type of organisation {brand.name} contacts. Each gets its own email: for example schools get a PE
        provision email, charities a collaboration email.
      </Typography>
      <Typography variant="body2" color="text.secondary">
        Be specific: "independent gyms and health clubs in Kent and Essex" works far better than "gyms". {assistantName} uses
        this to find the right organisations and to write to them in their terms.
      </Typography>
      {brand.audiences.map(a => (
        <Paper key={a.id} variant="outlined" sx={{ p: 1.5 }}>
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <Typography sx={{ overflowWrap: 'anywhere' }}>{a.description}</Typography>
            <Chip size="small" color={a.approved ? 'success' : 'default'} label={a.approved ? 'Approved' : 'Draft'} />
            {(a.sources || []).includes('hunter.io') && <Chip size="small" variant="outlined" label="Hunter.io" />}
            {a.approved && !(a.sources || []).includes('hunter.io') && again?.id !== a.id &&
              <Button size="small" onClick={() => setAgain(a)}>Re-approve with Hunter.io</Button>}
          </Stack>
          {again?.id === a.id && <AudienceForm api={api} brand={brand} initial={a} onApproved={() => setAgain(null)} />}
        </Paper>
      ))}
      {adding ? <AudienceForm api={api} brand={brand} onApproved={() => setAdding(false)} />
        : <Button variant="outlined" sx={{ alignSelf: 'flex-start' }} onClick={() => setAdding(true)}>+ Add another type of organisation</Button>}
    </Stack>
  );
}

function AudienceForm({ api, brand, onApproved, initial }: { api: Api; brand: BrandSetup; onApproved: () => void; initial?: BrandAudience }) {
  const assistantName = useAssistantName();
  // With `initial`, the same audience (same wording: its campaigns stay linked) re-approved with Hunter.io.
  const [description, setDescription] = useState(initial?.description ?? '');
  const [segments, setSegments] = useState((initial?.segments ?? []).join(', '));
  const [regions, setRegions] = useState((initial?.regions ?? []).join(', '));
  const [useHunter, setUseHunter] = useState(Boolean(initial));     // OUT-23 Part B: Hunter.io as a source
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  // Decision A: 12 months by default; the owner may choose a different date.
  const [reviewDate, setReviewDate] = useState(() => {
    const d = new Date(); d.setFullYear(d.getFullYear() + 1); return d.toISOString().slice(0, 10);
  });
  const list = (s: string) => s.split(',').map(x => x.trim()).filter(Boolean);
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack spacing={1.5}>
        <TextField label="Who should it contact?" multiline minRows={2} value={description}
          helperText="In your own words, e.g. secondary schools that need PE support"
          onChange={e => setDescription(e.target.value)} />
        <TextField label="Sectors (comma separated)" value={segments} onChange={e => setSegments(e.target.value)} />
        <TextField label="Areas (comma separated)" value={regions} onChange={e => setRegions(e.target.value)} />
        <FormControlLabel control={<Checkbox checked={useHunter} onChange={(_, v) => setUseHunter(v)} />}
          label="Also find named decision-makers through Hunter.io (if you connect it)" />
        <Button variant="outlined" disabled={api.busy || !description} onClick={async () => {
          const out = await api.call<Record<string, string>>('POST', 'audience/draft', { brand_id: brand.id, description, segments: list(segments), regions: list(regions),
            sources: useHunter ? ['public_websites', 'hunter.io'] : ['public_websites'] });
          if (out) setDraft(out);
        }}>Ask {assistantName} to draft the justification</Button>
        {draft && (
          <Stack spacing={1.5}>
            <Alert severity="info">{assistantName}'s draft. Edit anything, then approve. This is your record of why contacting these organisations is fair (UK GDPR legitimate interests).</Alert>
            {(['purpose', 'necessity', 'balancing_test', 'safeguards'] as const).map(k => (
              <TextField key={k} label={k.replace('_', ' ')} multiline minRows={2} value={draft[k] || ''}
                onChange={e => setDraft({ ...draft, [k]: e.target.value })} />
            ))}
            <TextField type="date" label="Review this again by" InputLabelProps={{ shrink: true }} value={reviewDate}
              onChange={e => setReviewDate(e.target.value)} helperText="12 months by default; choose sooner if you prefer" />
            <Button variant="contained" disabled={api.busy || !reviewDate} onClick={async () => {
              const { purpose, necessity, balancing_test, safeguards } = draft;
              const out = await api.call<{ id: string }>('POST', `audience/${draft.id}/approve`,
                { purpose, necessity, balancing_test, safeguards, review_due_at: `${reviewDate}T23:59:59Z` });
              if (out) { setDraft(null); setDescription(''); setSegments(''); setRegions(''); setUseHunter(false); onApproved(); }
            }}>Approve</Button>
          </Stack>
        )}
      </Stack>
    </Paper>
  );
}

function PrivacyStep({ api, brand }: { api: Api; brand: BrandSetup }) {
  const assistantName = useAssistantName();
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">Every {brand.name} email links to a short privacy notice. {assistantName} drafts it; you check and approve it; Business Hero publishes it.</Typography>
      {brand.privacy && !text && <Alert severity="success">{brand.name}'s notice is published. You can replace it below.</Alert>}
      <Button variant="outlined" disabled={api.busy} onClick={async () => {
        const out = await api.call<{ text: string }>('POST', `brands/${brand.id}/privacy/draft`);
        if (out) setText(out.text);
      }}>Ask {assistantName} to draft the notice</Button>
      <TextField label="Privacy notice" multiline minRows={8} value={text} onChange={e => setText(e.target.value)} />
      <Button variant="contained" disabled={api.busy || !text.trim()} onClick={async () => {
        const out = await api.call<{ url: string }>('POST', `brands/${brand.id}/privacy/approve`, { text });
        if (out) setUrl(out.url);
      }}>Approve and publish</Button>
      {url && <Alert severity="success" sx={{ overflowWrap: 'anywhere' }}>Published at {url}</Alert>}
    </Stack>
  );
}

function KnowledgeStep(_: { brandId: string }) {
  const assistantName = useAssistantName();
  return (
    <Stack spacing={1}>
      <Typography variant="body2">
        Facts {assistantName} may quote when someone replies with a question: prices, availability, what you offer. Each has a
        review date; when it passes, {assistantName} stops using it. You can add these now or later.
      </Typography>
      <Button component={Link} to="/app/outreach/settings" variant="outlined" sx={{ alignSelf: 'flex-start' }}>
        Add facts in Outreach settings
      </Button>
    </Stack>
  );
}

function LimitsStep() {
  return (
    <Stack spacing={1}>
      <Typography variant="body2">
        Up to 20 new emails a day for each brand, and never more than each mailbox's warm-up allows (5, then 10, then
        20 a day as it builds a sending history). Emails go on weekdays, 9am to 5pm UK. Copying yourself in is off
        unless you turn it on.
      </Typography>
      <Button component={Link} to="/app/outreach/settings" variant="text" sx={{ alignSelf: 'flex-start' }}>Change limits</Button>
    </Stack>
  );
}

function EmailsStep({ api, brand }: { api: Api; brand: BrandSetup }) {
  const assistantName = useAssistantName();
  const approved = brand.audiences.filter(a => a.approved);
  const [open, setOpen] = useState<string>('');
  if (approved.length === 0) return <Alert severity="info">Approve who {brand.name} contacts first.</Alert>;
  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">
        {assistantName} drafts three emails for each type of organisation: a first email and two follow-ups. Edit anything, then
        approve. Approving sends nothing.
      </Typography>
      {!brand.mailbox_id && <Alert severity="info">Choose {brand.name}'s sending inbox first.</Alert>}
      {!brand.profile?.offer && <Alert severity="info" icon={false}>
        Tip: {assistantName} writes much better emails when she knows what {brand.name} offers and who it's for. Add those under
        <strong> What you do outreach for → Edit details</strong>, then draft or redraft.
      </Alert>}
      {approved.map(a => (
        <Paper key={a.id} variant="outlined" sx={{ p: 1.5 }}>
          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <Typography sx={{ fontWeight: 600, overflowWrap: 'anywhere' }}>{a.description}</Typography>
              {a.campaign && <Chip size="small" color={a.campaign.ready ? 'success' : a.campaign.other_inbox ? 'warning' : 'default'}
                label={a.campaign.ready ? 'Emails approved' : a.campaign.other_inbox ? 'On another inbox' : !a.campaign.approved ? 'Waiting for your approval' : 'Inbox needs its check'} />}
            </Stack>
            {!a.campaign ? (
              <Button variant="contained" sx={{ alignSelf: 'flex-start' }} disabled={api.busy || !brand.mailbox_id}
                onClick={() => api.call('POST', 'campaign', { name: a.description.slice(0, 120), brand_id: brand.id,
                  mailbox_id: brand.mailbox_id, compliance_id: a.id })}>
                Ask {assistantName} to draft the emails
              </Button>
            ) : a.campaign.other_inbox ? (
              <Stack spacing={1}>
                <Typography variant="body2">
                  These emails send from a different inbox to {brand.name}'s{brand.mailbox_address ? ` (${brand.mailbox_address})` : ''}.
                  Copy them across: same wording, which you approve once more.
                </Typography>
                <Button variant="contained" sx={{ alignSelf: 'flex-start' }} disabled={api.busy || !brand.mailbox_id}
                  onClick={() => api.call('POST', `campaigns/${a.campaign!.id}/copy`, { mailbox_id: brand.mailbox_id })}>
                  Copy the emails to {brand.name}'s inbox
                </Button>
              </Stack>
            ) : a.campaign.ready && open !== a.id ? (
              <Button size="small" sx={{ alignSelf: 'flex-start' }} onClick={() => setOpen(a.id)}>Read or edit the emails</Button>
            ) : <CampaignTemplates campaignId={a.campaign.id} />}
          </Stack>
        </Paper>
      ))}
    </Stack>
  );
}

// ------------------------------------------------ change sending mailbox ---

export function ChangeSendingMailbox({ businessId }: { businessId: string }) {
  const accounts = useAccounts(businessId);
  const api = useCall(businessId);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [reason, setReason] = useState('');
  const [retire, setRetire] = useState(false);
  const [result, setResult] = useState<{ switched: string[]; kept_on_old: string[]; paused_enrolments: number; dismissed_cards: string[] } | null>(null);
  const list = accounts.data || [];
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Typography variant="h6">Change sending mailbox</Typography>
        <Typography variant="body2">
          Rebrand, new name or a mailbox losing its reputation: move your brands and unsent campaigns to another mailbox in
          one step. The new mailbox must pass its check first. The old inbox stays connected, so replies are still read.
        </Typography>
        <TextField select label="From" value={from} onChange={e => setFrom(e.target.value)}>
          {list.map(a => <MenuItem key={a.id} value={a.id}>{a.email_address}</MenuItem>)}
        </TextField>
        <TextField select label="To" value={to} onChange={e => setTo(e.target.value)}>
          {list.filter(a => a.id !== from).map(a => <MenuItem key={a.id} value={a.id}>{a.email_address}</MenuItem>)}
        </TextField>
        <TextField label="Reason" value={reason} onChange={e => setReason(e.target.value)} helperText="e.g. Rebrand, or Reputation dropped" />
        <FormControlLabel control={<Checkbox checked={retire} onChange={(_, v) => setRetire(v)} />}
          label="Retire the old mailbox now (stops it sending; anyone part-way through is paused and listed for you)" />
        {api.error && <Alert severity="error">{api.error}</Alert>}
        <Button variant="contained" disabled={api.busy || !from || !to || !reason.trim()} onClick={async () => {
          const out = await api.call<typeof result>('POST', 'mailboxes/replace', { old_mailbox_id: from, new_mailbox_id: to, reason, retire_old: retire });
          if (out) setResult(out);
        }}>Change mailbox</Button>
        {result && (
          <Alert severity="success">
            Moved {result.switched.length} campaign(s). {result.dismissed_cards.length} waiting email(s) will be prepared again from the new mailbox.
            {result.kept_on_old.length > 0 && ` ${result.kept_on_old.length} campaign(s) already part-way through stay on the old mailbox so their threads continue${retire ? `; ${result.paused_enrolments} prospect(s) paused` : ''}. You can copy them to the new mailbox from Campaigns.`}
          </Alert>
        )}
      </Stack>
    </Paper>
  );
}


// The three emails, read, edited and approved without leaving the wizard
// (Codex OUT-15 review 1: setup could not be finished in the app).
function CampaignTemplates({ campaignId }: { campaignId: string }) {
  const assistantName = useAssistantName();
  const businessId = useBusinessKey();
  const client = useQueryClient();
  const campaign = useQuery<{ item?: { version: number; sequence_version: number } }>({
    queryKey: ['outreach', businessId, `campaigns/${campaignId}`],
    queryFn: async () => (await apiRequest('GET', `/v1/outreach/campaigns/${campaignId}`)).json(), retry: false,
  });
  const sequence = useQuery<{ items?: { ordinal: number; delay_business_days: number; subject: string; body: string; approved_at?: string | null }[] }>({
    queryKey: ['outreach', businessId, `campaigns/${campaignId}/sequence`],
    queryFn: async () => (await apiRequest('GET', `/v1/outreach/campaigns/${campaignId}/sequence`)).json(), retry: false,
  });
  const [edits, setEdits] = useState<Record<number, { subject: string; body: string }>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // OUT-20 (Mike): work on the wording WITH Aria — notes in, a redraft out,
  // nothing saved until the owner saves and approves it.
  const [notes, setNotes] = useState('');
  const [rewriting, setRewriting] = useState(false);
  const [rewritten, setRewritten] = useState(false);
  const steps = [...(sequence.data?.items || [])].sort((a, b) => a.ordinal - b.ordinal);
  const approved = steps.length === 3 && steps.every(s => s.approved_at);
  const changed = Object.keys(edits).length > 0;
  const refresh = () => { client.invalidateQueries({ queryKey: ['outreach', businessId] }); client.invalidateQueries({ queryKey: ['outreach-setup', businessId] }); };
  async function send(method: string, path: string, body: unknown) {
    setBusy(true); setError('');
    try { await (await apiRequest(method, path, body)).json(); refresh(); return true; }
    catch (e) { setError(outreachError(e)); return false; } finally { setBusy(false); }
  }
  if (!campaign.data?.item || steps.length !== 3) return <Typography>Loading the drafted emails…</Typography>;
  const labels = ['First email', 'Follow-up after 5 working days', 'Final email after 7 more'];
  return (
    <Stack spacing={1.5}>
      <Alert severity={approved ? 'success' : 'info'}>
        {approved ? 'Approved. These three emails are ready.' : `${assistantName}'s drafts. Edit anything, save, then approve. Approving sends nothing.`}
      </Alert>
      {steps.map(step => {
        const value = edits[step.ordinal] || { subject: step.subject, body: step.body };
        return (
          <Paper key={step.ordinal} variant="outlined" sx={{ p: 1.5 }}>
            <Stack spacing={1}>
              <Typography variant="subtitle2">{labels[step.ordinal]}</Typography>
              <TextField label="Subject" value={value.subject} disabled={rewriting} onChange={e => setEdits({ ...edits, [step.ordinal]: { ...value, subject: e.target.value } })} />
              <TextField label="Email" multiline minRows={4} value={value.body} disabled={rewriting} onChange={e => setEdits({ ...edits, [step.ordinal]: { ...value, body: e.target.value } })} />
            </Stack>
          </Paper>
        );
      })}
      <Paper variant="outlined" sx={{ p: 1.5, bgcolor: 'action.hover' }}>
        <Stack spacing={1}>
          <Typography variant="subtitle2">Work on these with {assistantName}</Typography>
          <Typography variant="body2" color="text.secondary">
            Tell {assistantName} what to change: something to mention, a different angle, shorter, warmer, more direct. She
            rewrites all three emails; you review them here before anything is saved. Go back and forth as often as
            you like.
          </Typography>
          <TextField multiline minRows={2} value={notes} onChange={e => setNotes(e.target.value)}
            placeholder="e.g. Mention our free trial week. Gyms care about member retention, not staffing. Make the first email shorter." />
          <Stack direction="row" spacing={1} alignItems="center">
            <Button variant="contained" disabled={busy || rewriting || !notes.trim()} onClick={async () => {
              setRewriting(true); setError(''); setRewritten(false);
              try {
                const current = steps.map(st => edits[st.ordinal] || { subject: st.subject, body: st.body });
                const out = await (await apiRequest('POST', setupPath(`campaigns/${campaignId}/redraft`), { notes, current })).json();
                const next: Record<number, { subject: string; body: string }> = {};
                steps.forEach((st, i) => { next[st.ordinal] = out.emails[i]; });
                setEdits(next); setRewritten(true);
              } catch (e) { setError(outreachError(e)); } finally { setRewriting(false); }
            }}>Redraft with my notes</Button>
          </Stack>
          {rewriting && <Working label={`${assistantName} is rewriting the emails with your notes… (editing is paused until she's done)`} />}
          {rewritten && <Alert severity="success">{assistantName}'s new version is above. Edit anything, then Save wording and approve.</Alert>}
        </Stack>
      </Paper>
      {busy && <Working label="Saving your emails…" />}
      {error && <Alert severity="error">{error}</Alert>}
      <Stack direction="row" spacing={1} flexWrap="wrap">
        <Button variant="outlined" disabled={busy || rewriting || !changed} onClick={async () => {
          const body = { version: campaign.data!.item!.version, steps: steps.map(s => ({ ordinal: s.ordinal, delay_business_days: s.delay_business_days, ...(edits[s.ordinal] || { subject: s.subject, body: s.body }) })) };
          if (await send('PUT', `/v1/outreach/campaigns/${campaignId}/sequence`, body)) setEdits({});
        }}>Save wording</Button>
        <Button variant="contained" disabled={busy || rewriting || changed || approved} onClick={() =>
          send('POST', `/v1/outreach/campaigns/${campaignId}/approve-templates`, { version: campaign.data!.item!.version, sequence_version: campaign.data!.item!.sequence_version })
        }>Approve these templates</Button>
      </Stack>
    </Stack>
  );
}

// ------------------------- after setup: mailboxes and campaign copy (review 3) ---

// Mailbox registration and "Check again" stay available once outreach has
// started, so a paused mailbox can be rechecked and a replacement prepared.
export function OutreachMailboxes({ businessId }: { businessId: string }) {
  const accounts = useAccounts(businessId);
  const api = useCall(businessId);
  return (
    <BusinessKey.Provider value={businessId}>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack spacing={1.5}>
          <Typography variant="h6">Sending mailboxes</Typography>
          <Working label={api.doing} />
          {api.error && <Alert severity="error">{api.error}</Alert>}
          <MailboxStep api={api} accounts={accounts.data || []} />
          {(accounts.data || []).map(a => <BoostInbox key={a.id} businessId={businessId} mailboxId={a.id} email={a.email_address} />)}
        </Stack>
      </Paper>
    </BusinessKey.Provider>
  );
}

// OUT-19 G: boosting an inbox with a proven record (Mike, 30 Oct 2026: free,
// the owner opts in; dropping back is automatic). 20 → 30 → 40 → 50 a day.
interface BoostStatus { mailbox_id: string; level: number; effective: number; next: number | null; eligible: boolean; unmet: string[];
  evidence: { cold: number; bounces: number; unsubscribes: number; complaints: number; failed_check_days: number; genuine_replies: number; days: number };
  notice: string }
export function BoostInbox({ businessId, mailboxId, email, compact }: { businessId: string; mailboxId: string; email?: string; compact?: boolean }) {
  const client = useQueryClient();
  const api = useCall(businessId);
  const q = useQuery<BoostStatus>({ queryKey: ['outreach-boost', businessId, mailboxId], retry: false, staleTime: 60000,
    queryFn: async () => (await apiRequest('GET', setupPath(`inboxes/${mailboxId}/boost`))).json() });
  const owner = useOutreachOwner(businessId);
  const [open, setOpen] = useState(false);
  const b = q.data;
  if (!b || b.unmet.some(u => u.startsWith("This isn't one of"))) return null;   // not a campaign inbox
  if (compact && !owner.data) return null;                                       // boosting is the owner's choice
  async function step() {
    const out = await api.call<{ level: number }>('POST', `inboxes/${mailboxId}/boost`);
    client.invalidateQueries({ queryKey: ['outreach-boost', businessId, mailboxId] });
    client.invalidateQueries({ queryKey: ['outreach', businessId] });
    if (out) setOpen(false);
  }
  const who = email || 'This inbox';
  return (
    <Stack spacing={0.75}>
      {owner.data && (b.eligible && b.next
        ? <Button variant={compact ? 'outlined' : 'contained'} size={compact ? 'medium' : 'small'} sx={{ alignSelf: 'flex-start' }}
            disabled={api.busy} onClick={step}>Boost {compact ? 'this inbox' : who} to {b.next} a day</Button>
        : <Button variant="outlined" size={compact ? 'medium' : 'small'} sx={{ alignSelf: 'flex-start' }} onClick={() => setOpen(v => !v)}>
            {b.next ? `Boost this inbox: not yet` : `${who} is at the 50-a-day ceiling`}</Button>)}
      {!compact && <Typography variant="body2">{b.effective > 0
        ? `${who} can send up to ${b.effective} cold emails a day`
        : `${who} can't send cold emails today`}{b.level > 20 ? ` (boosted to ${b.level}${b.effective < b.level ? '; a lower limit applies' : ''})` : ''}.</Typography>}
      {open && !b.eligible && <Alert severity="info">
        <Typography variant="body2" sx={{ mb: 0.5 }}>{b.next ? `To step up to ${b.next} a day, still needed:` : 'For more volume, add a properly warmed second inbox.'}</Typography>
        {b.next && <ul style={{ margin: 0, paddingLeft: 18 }}>{b.unmet.map(u => <li key={u}><Typography variant="body2">{u}</Typography></li>)}</ul>}
        <Typography variant="caption" component="p" sx={{ mt: 0.5 }}>
          Last {b.evidence.days} days: {b.evidence.cold} cold emails, {b.evidence.bounces} bounces, {b.evidence.unsubscribes} unsubscribes, {b.evidence.complaints} complaints, {b.evidence.failed_check_days} days with a failed inbox check, {b.evidence.genuine_replies} genuine replies.
        </Typography>
      </Alert>}
      {(open || b.eligible) && <Typography variant="caption">{b.notice} If results worsen, the inbox drops back a step on its own.</Typography>}
      {api.error && <Alert severity="error">{api.error}</Alert>}
    </Stack>
  );
}

export function CopyCampaign({ businessId, campaignId }: { businessId: string; campaignId: string }) {
  const accounts = useAccounts(businessId);
  const api = useCall(businessId);
  const [mailbox, setMailbox] = useState('');
  const [done, setDone] = useState('');
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Typography variant="subtitle1" fontWeight={600}>Copy to another mailbox</Typography>
        <Typography variant="body2">Same audience and wording, sent from a different mailbox. You'll approve the wording once more.</Typography>
        <TextField select label="Send from" value={mailbox} onChange={e => setMailbox(e.target.value)}>
          {(accounts.data || []).map(a => <MenuItem key={a.id} value={a.id}>{a.email_address}</MenuItem>)}
        </TextField>
        <Button variant="outlined" sx={{ alignSelf: 'flex-start' }} disabled={api.busy || !mailbox} onClick={async () => {
          const out = await api.call<{ id: string }>('POST', `campaigns/${campaignId}/copy`, { mailbox_id: mailbox });
          if (out) setDone(out.id);
        }}>Copy campaign</Button>
        {done && <Alert severity="success">Copied. Open it from Campaigns to approve its wording.</Alert>}
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}

// ---------------------------------------------------- OUT-10: research ---

interface AudienceBank { audience_hash: string; description: string; target: number; banked: number; held: number; review_held: number; waiting: number; oldest_days_left: number | null; blocked: string | null }
interface BrandResearch { brand_id: string; name: string; enabled: boolean; monthly_cap_pence: number; spent_pence: number; paused_reason?: string | null; lessons: string[]; allowance_used_percent?: number; bank?: AudienceBank[] }
interface ResearchStatus { brands: BrandResearch[]; enabled: boolean; daily_target_per_brand: number; min_cap_pence: number; last_run?: string | null; summary?: string | null }

// OUT-20 (Mike, 4 Nov 2026): one place that shows whether each brand is
// actually running, what's missing and where to fix it, with one Launch.
interface LaunchItem { key: string; label: string; done: boolean; fix?: string | null; section: string }
interface LaunchBrand { brand_id: string; name: string; items: LaunchItem[]; can_launch: boolean; launched: boolean; research_enabled: boolean; room_today?: number; no_room_reason?: string | null; daily_target?: number; last_run?: string | null }
const LAUNCH_HREF: Record<string, string> = { setup: '/app/outreach/settings', settings: '/app/outreach/settings', campaigns: '/app/outreach/campaigns' };

export function LaunchPanel({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const api = useCall(businessId);
  const q = useQuery<{ brands: LaunchBrand[] }>({
    queryKey: ['outreach', businessId, 'launch'],
    queryFn: async () => (await apiRequest('GET', setupPath('launch'))).json(),
    staleTime: 15000, retry: 1,
  });
  if (q.isError) return (
    <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => q.refetch()}>Retry</Button>}>
      The launch checklist couldn't be loaded. {outreachError(q.error)}
    </Alert>);
  if (!q.data || q.data.brands.length === 0) return null;
  async function act(path: string, brandId: string) {
    if (await api.call('POST', path, { brand_id: brandId })) {
      client.invalidateQueries({ queryKey: ['outreach', businessId, 'launch'] });
      client.invalidateQueries({ queryKey: ['outreach-research', businessId] });
    }
  }
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Typography variant="h6">Launch</Typography>
        <Typography variant="body2" color="text.secondary">
          Launch starts {assistantName}'s weekday research for a brand. Every email still waits for your approval.
        </Typography>
        {api.error && <Alert severity="error">{api.error}</Alert>}
        {q.data.brands.map(b => <LaunchBrandRow key={b.brand_id} b={b} busy={api.busy} act={act} />)}
      </Stack>
    </Paper>
  );
}

// OUT-20b (Mike, 4 Nov 2026: "the simpler the UI, the better"): one line per
// brand; only what needs fixing is listed, and the full checklist is a tap away.
function LaunchBrandRow({ b, busy, act }: { b: LaunchBrand; busy: boolean; act: (path: string, brandId: string) => void }) {
  const [all, setAll] = useState(false);
  // Research's own row is shown only when it's paused (with the reason); 'off' is what Launch fixes.
  const todo = b.items.filter(i => !i.done && (i.key !== 'research' || b.research_enabled));
  const shown = all ? b.items : todo;
  const status = b.launched ? (b.room_today ? 'Running' : 'On, no room today') : (b.research_enabled ? 'Waiting' : 'Not running');
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack spacing={1}>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          <Typography variant="subtitle1" sx={{ fontWeight: 700, mr: 'auto' }}>{b.name}</Typography>
          <Chip size="small" label={status}
            color={b.launched ? (b.room_today ? 'success' : 'warning') : (b.research_enabled ? 'warning' : 'default')} />
          {b.research_enabled
            ? <Button size="small" variant="outlined" disabled={busy} onClick={() => act('launch/pause', b.brand_id)}>Pause</Button>
            : <Button size="small" variant="contained" disabled={busy || !b.can_launch} onClick={() => act('launch', b.brand_id)}>Launch</Button>}
          <Button size="small" onClick={() => setAll(v => !v)}>{all ? 'Hide checks' : 'All checks'}</Button>
        </Stack>
        {b.launched && !b.room_today && b.no_room_reason && <Typography variant="body2" color="text.secondary">{b.no_room_reason}.</Typography>}
        {!all && todo.length > 0 && <Typography variant="body2">{b.research_enabled ? 'Research is on but waiting for:' : 'To launch:'}</Typography>}
        {shown.map(i => (
          <Stack key={i.key} direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <Typography variant="body2" sx={{ color: i.done ? 'success.main' : 'warning.main', fontWeight: 700 }}>{i.done ? '\u2713' : '\u2022'}</Typography>
            <Typography variant="body2">{i.label}</Typography>
            {!i.done && i.fix && (i.key === 'research'
              ? <Typography variant="body2" color="text.secondary">{i.fix}</Typography>
              : <Button size="small" component={Link} to={LAUNCH_HREF[i.section] || '/app/outreach'}>{i.fix}</Button>)}
          </Stack>
        ))}
      </Stack>
    </Paper>
  );
}

export function useResearchStatus(businessId: string) {
  return useQuery<ResearchStatus>({
    queryKey: ['outreach-research', businessId],
    queryFn: async () => (await apiRequest('GET', setupPath('research'))).json(),
    staleTime: 30000, retry: false,
  });
}

export function ResearchSummary({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const research = useResearchStatus(businessId);
  if (!research.data?.summary) return null;
  return <Alert severity="info" icon={false}><strong>{assistantName}:</strong> {research.data.summary}</Alert>;
}

// OUT-23 Part B: the Hunter.io add-on. The key is sent once and never shown again.
interface HunterBrandState { name: string; enabled: boolean; cap_credits: string | null; used_credits: string; notice_confirmed: boolean; suggested_wording: string }
interface HunterPool { used: string; available: string }
interface HunterState { connected: boolean; status: string; last4: string | null; plan: string | null; as_of: string | null;
  pools: { credit?: HunterPool; search?: HunterPool; verification?: HunterPool; model?: string; reset_date?: string | null };
  blocked: Record<string, string>; brands: Record<string, HunterBrandState> }

export function HunterPanel({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const api = useCall(businessId);
  const [key, setKey] = useState('');
  const hunter = useQuery<HunterState>({
    queryKey: ['outreach-hunter', businessId],
    queryFn: async () => (await apiRequest('GET', setupPath('hunter'))).json(),
    staleTime: 60000, retry: false,
  });
  const data = hunter.data;
  const refresh = () => client.invalidateQueries({ queryKey: ['outreach-hunter', businessId] });
  if (hunter.isError) return null;
  if (!data) return null;
  const pools = data.pools || {};
  const left = pools.credit ? `${Number(pools.credit.available)} credits left`
    : pools.search ? `${Number(pools.search.available)} searches and ${Number(pools.verification?.available ?? 0)} verifications left` : null;
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.25}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>Hunter.io (optional add-on)</Typography>
        <Typography variant="body2" color="text.secondary">
          Hunter finds the named decision-makers at the companies {assistantName} finds. {assistantName} keeps only addresses Hunter found
          published on a public page, that she sees on that page herself, and that Hunter verifies as valid. You pay
          Hunter directly; each search is one Hunter credit and each verification half a credit.
        </Typography>
        {data.status === 'invalid' && <Alert severity="warning">Hunter no longer accepts the saved key. Paste a new one below.</Alert>}
        {data.connected ? (
          <Stack spacing={0.5}>
            <Typography variant="body2">Connected (key ending {data.last4}){data.plan ? ` · ${data.plan} plan` : ''}{left ? ` · ${left}` : ''}
              {data.as_of ? ` (as of ${new Date(data.as_of).toLocaleString('en-GB')})` : ''}.</Typography>
            {Object.keys(data.blocked || {}).some(k => new Date(data.blocked[k]) > new Date()) &&
              <Alert severity="warning">Hunter's credits for this month are used. {assistantName} carries on with web research until they reset.</Alert>}
            <Button variant="text" color="error" sx={{ alignSelf: 'flex-start' }} disabled={api.busy}
              onClick={async () => { if (await api.call('POST', 'hunter/disconnect')) refresh(); }}>Disconnect Hunter</Button>
          </Stack>
        ) : (
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <TextField size="small" type="password" label="Hunter API key" value={key} autoComplete="off"
              onChange={e => setKey(e.target.value)} helperText="From Hunter: API in your dashboard" />
            <Button variant="contained" disabled={api.busy || key.trim().length < 20}
              onClick={async () => { const ok = await api.call('POST', 'hunter/connect', { key: key.trim() }); setKey(''); if (ok) refresh(); }}>Connect</Button>
          </Stack>
        )}
        {data.connected && Object.entries(data.brands).map(([brandId, b]) =>
          <HunterBrandRow key={brandId} businessId={businessId} brandId={brandId} brand={b} onChange={refresh} />)}
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}

function HunterBrandRow({ businessId, brandId, brand, onChange }: { businessId: string; brandId: string; brand: HunterBrandState; onChange: () => void }) {
  const api = useCall(businessId);
  const [confirm, setConfirm] = useState(false);
  const [cap, setCap] = useState('');
  async function save(body: Record<string, unknown>) {
    if (await api.call('POST', 'hunter/brand', { brand_id: brandId, ...body })) onChange();
  }
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack spacing={1}>
        <Typography variant="subtitle2">{brand.name}</Typography>
        {!brand.notice_confirmed ? (
          <Stack spacing={1}>
            <Typography variant="body2">Before Hunter is used for {brand.name}, its privacy notice must say where contact details come from. Suggested wording to include:</Typography>
            <Alert severity="info" icon={false}>{brand.suggested_wording}</Alert>
            <FormControlLabel control={<Checkbox checked={confirm} onChange={(_, v) => setConfirm(v)} />}
              label={`${brand.name}'s published privacy notice says this`} />
            <Button variant="outlined" sx={{ alignSelf: 'flex-start' }} disabled={api.busy || !confirm}
              onClick={() => save({ confirm_notice: true })}>Confirm</Button>
          </Stack>
        ) : (
          <FormControlLabel control={<Checkbox checked={brand.enabled} disabled={api.busy}
            onChange={(_, v) => save({ enabled: v })} />} label={`Use Hunter for ${brand.name}`} />
        )}
        <Typography variant="body2">This month: {Number(brand.used_credits)} credits{brand.cap_credits ? ` of a ${Number(brand.cap_credits)}-credit cap` : ''}.</Typography>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          <TextField size="small" type="number" label="Monthly credit cap (optional)" value={cap} inputProps={{ min: 1 }}
            onChange={e => setCap(e.target.value)} />
          <Button variant="outlined" disabled={api.busy || !(Number(cap) > 0)} onClick={async () => { await save({ cap_credits: Number(cap) }); setCap(''); }}>Save cap</Button>
          {brand.cap_credits && <Button variant="text" disabled={api.busy} onClick={() => save({ clear_cap: true })}>Remove cap</Button>}
        </Stack>
        <Typography variant="caption" color="text.secondary">
          Hunter is used only for audiences approved with Hunter.io as a source. If you change {brand.name}'s privacy notice, confirm it again here.
        </Typography>
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}

export function ResearchPanel({ businessId, withHunter = true }: { businessId: string; withHunter?: boolean }) {
  const assistantName = useAssistantName();
  const research = useResearchStatus(businessId);
  const data = research.data;
  if (!data) return null;
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Typography variant="h6">Research</Typography>
        <Typography variant="body2">
          Each weekday morning {assistantName} looks for as many new contacts as each brand's inbox can email that day (up to {data.daily_target_per_brand}, mostly named decision-makers), and checks every one before it's kept: the email is on their website, the
          domain receives mail, the company is registered at Companies House, and they haven't been contacted or opted out.
        </Typography>
        {data.summary && <Alert severity="info" icon={false}><strong>Latest:</strong> {data.summary}</Alert>}
        {data.brands.length === 0 && <Typography variant="body2">Add a brand in setup to start research.</Typography>}
        {data.brands.map(b => <BrandResearchCard key={b.brand_id} businessId={businessId} brand={b} minCap={data.min_cap_pence} />)}
        {withHunter && <HunterPanel businessId={businessId} />}
        <OutreachBudget businessId={businessId} />
      </Stack>
    </Paper>
  );
}

// OUT-19 F: paying for a brand, top-ups and stopping a brand's billing.
interface BillingRow { brand_id: string; billing: string; price_pence: number; live: boolean; ends_at?: string | null; note?: string | null; checking?: boolean }
interface BillingStatus { brands: BillingRow[]; topup_sizes: number[]; topups_in_progress: { brand_id: string; amount_pence: number }[] }
function BrandBilling({ businessId, brandId, brandName }: { businessId: string; brandId: string; brandName: string }) {
  const client = useQueryClient();
  const api = useCall(businessId);
  const q = useQuery<BillingStatus>({ queryKey: ['outreach-billing', businessId], retry: false,
    staleTime: 15000, queryFn: async () => (await apiRequest('GET', setupPath('billing'))).json(),
    // while Stripe is confirming a payment or a top-up, check every 10 seconds so the result shows on its own
    refetchInterval: query => (query.state.data?.brands.some(b => b.billing === 'pending' || b.checking)
      || (query.state.data?.topups_in_progress || []).length ? 10000 : false) });
  const [note, setNote] = useState('');
  const [confirmStop, setConfirmStop] = useState(false);
  const row = q.data?.brands.find(b => b.brand_id === brandId);
  if (!row) return null;
  const pounds = (p: number) => `£${(p / 100).toFixed(p % 100 ? 2 : 0)}`;
  const refresh = () => {
    client.invalidateQueries({ queryKey: ['outreach-billing', businessId] });
    client.invalidateQueries({ queryKey: ['outreach-budget', businessId] });
    client.invalidateQueries({ queryKey: ['outreach-research', businessId] });
  };
  async function pay() {
    const ok = await api.call('POST', `brands/${brandId}/billing`);
    refresh();   // after a failure too: an unconfirmed payment shows as being checked
    if (ok) setNote(`Thanks. ${brandName} goes live as soon as Stripe confirms the payment, usually within a minute.`);
  }
  async function stop() {
    const out = await api.call<{ ends_at?: string }>('DELETE', `brands/${brandId}/billing`);
    refresh();
    if (out) {
      setConfirmStop(false);
      setNote(`Billing for ${brandName} stops. It stays live until ${out.ends_at ? new Date(out.ends_at).toLocaleDateString('en-GB') : 'the end of this month'}.`);
      refresh();
    }
  }
  async function topUp(amount: number) {
    const out = await api.call<{ status: string; checkout_url?: string }>('POST', 'topups', { brand_id: brandId, amount_pence: amount });
    refresh();
    if (out?.checkout_url) window.location.href = out.checkout_url;   // paid on Stripe's own secure page
  }
  return (
    <Stack spacing={1}>
      {row.billing === 'awaiting_payment' && <Alert severity="info" action={
        <Button size="small" variant="contained" disabled={api.busy} onClick={pay}>Add for {pounds(row.price_pence)}/month</Button>}>
        {row.note ? `${row.note} ` : ''}{brandName} costs {pounds(row.price_pence)} a month. It's added to your subscription now (charged pro-rata for the rest of this month) and goes live once paid.
      </Alert>}
      {row.billing === 'pending' && <Alert severity="info">{row.checking
        ? `We're checking with Stripe whether the payment for ${brandName} went through. Please don't pay again.`
        : `Waiting for Stripe to confirm the payment for ${brandName}…`}</Alert>}
      {row.billing === 'ending' && <Alert severity="warning">{row.checking
        ? `We're asking Stripe to stop billing for ${brandName} and will keep trying until it confirms. `
        : 'Billing stopped: '}{brandName} stays live until {row.ends_at ? new Date(row.ends_at).toLocaleDateString('en-GB') : 'the end of the month'}.</Alert>}
      {row.live && (q.data?.topup_sizes || []).length > 0 && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
        <Typography variant="body2">Top up this month's research (you'll pay on Stripe's secure page):</Typography>
        {(q.data?.topup_sizes || []).map(a => <Button key={a} size="small" variant="outlined" disabled={api.busy} onClick={() => topUp(a)}>{pounds(a)}</Button>)}
      </Stack>}
      {row.billing === 'active' && (confirmStop
        ? <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
            <Typography variant="body2">Stop paying for {brandName}? It stays live until the end of the month already paid for. No refund.</Typography>
            <Button size="small" color="error" disabled={api.busy} onClick={stop}>Yes, stop</Button>
            <Button size="small" onClick={() => setConfirmStop(false)}>Keep it</Button>
          </Stack>
        : <Button size="small" sx={{ alignSelf: 'flex-start' }} onClick={() => setConfirmStop(true)}>Stop paying for this brand</Button>)}
      {(q.data?.topups_in_progress || []).filter(t => t.brand_id === brandId).map((t, i) =>
        <Typography key={i} variant="body2">A {pounds(t.amount_pence)} top-up is waiting for Stripe. It's added once paid, or released if the payment page expires.</Typography>)}
      {note && <Alert severity="success" onClose={() => setNote('')}>{note}</Alert>}
      {api.error && <Alert severity="error">{api.error}</Alert>}
    </Stack>
  );
}

// OUT-19 C: one monthly figure for what outreach may charge beyond the plan.
interface BudgetStatus { budget_pence: number | null; committed_pence: number; suggested_pence: number }
function OutreachBudget({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const api = useCall(businessId);
  const q = useQuery<BudgetStatus>({ queryKey: ['outreach-budget', businessId], retry: false, staleTime: 30000,
    queryFn: async () => (await apiRequest('GET', setupPath('budget'))).json() });
  const [value, setValue] = useState('');
  if (!q.data) return null;
  const b = q.data;
  const pounds = (p: number) => `£${(p / 100).toFixed(2)}`;
  async function save(pence: number) {
    if (await api.call('PUT', 'budget', { monthly_pence: pence })) {
      setValue('');
      client.invalidateQueries({ queryKey: ['outreach-budget', businessId] });
    }
  }
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack spacing={1}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>Your monthly outreach budget</Typography>
        <Typography variant="body2">
          The most outreach may charge each month beyond your plan, for extra brands and top-ups. Nothing is charged beyond it.
          Your outreach brands' monthly prices come to {pounds(b.committed_pence)}; the budget can't be lower than that.
        </Typography>
        <Typography variant="body2">{b.budget_pence === null ? 'No budget set yet.' : <>Your budget: <strong>{pounds(b.budget_pence)}</strong> a month.</>}</Typography>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
          <Button variant="outlined" disabled={api.busy} onClick={() => save(b.suggested_pence)}>Use {assistantName}'s suggestion: {pounds(b.suggested_pence)}</Button>
          <TextField size="small" label="Or your own (£)" type="number" value={value} onChange={e => setValue(e.target.value)} sx={{ width: 160 }} />
          <Button disabled={api.busy || !value} onClick={() => save(Math.round(Number(value) * 100))}>Save</Button>
        </Stack>
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}

// OUT-23 B6: what is banked for an audience, how soon the oldest must be
// emailed, and whatever stops Aria adding them to a campaign.
function ProspectBank({ bank, several }: { bank: AudienceBank; several: boolean }) {
  const days = (n: number) => `${n} day${n === 1 ? '' : 's'}`;
  const parts = [`Prospect bank${several && bank.description ? ` (${bank.description})` : ''}: ${bank.banked} of about ${bank.target}`];
  if (bank.banked && bank.oldest_days_left !== null) parts.push(`oldest must be emailed within ${days(bank.oldest_days_left)}`);
  if (bank.waiting) parts.push(`${bank.waiting} waiting for their first email`);
  if (bank.review_held) parts.push(`${bank.review_held} for you to review`);
  return (
    <Stack spacing={0.5}>
      <Typography variant="body2">{parts.join(' · ')}</Typography>
      {bank.held > 0 && <Typography variant="body2" color="text.secondary">{bank.held} are too close to their deadline to start a sequence, so they'll be removed rather than emailed.</Typography>}
      {bank.blocked && bank.banked > 0 && <Alert severity="warning">Not being added to campaigns: {bank.blocked}.</Alert>}
    </Stack>
  );
}

function BrandResearchCard({ businessId, brand, minCap }: { businessId: string; brand: BrandResearch; minCap: number }) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const api = useCall(businessId);
  const [budget, setBudget] = useState('');
  const [notes, setNotes] = useState<string | null>(null);
  const pounds = (p: number) => `£${(p / 100).toFixed(2)}`;
  const min = minCap / 100;
  async function save(path: string, body: Record<string, unknown>) {
    const ok = await api.call('POST', path, { brand_id: brand.brand_id, ...body });
    if (ok) {
      client.invalidateQueries({ queryKey: ['outreach-research', businessId] });
      client.invalidateQueries({ queryKey: ['outreach', businessId, 'launch'] });   // OUT-20
    }
    return ok;
  }
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.25}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{brand.name}</Typography>
        {brand.paused_reason && <Alert severity="warning">Paused: {brand.paused_reason}</Alert>}
        {typeof brand.allowance_used_percent === 'number' && (brand.allowance_used_percent >= 100
          ? <Alert severity="warning">This brand's AI allowance for the month is used, so research has stopped. A top-up below carries it on now.</Alert>
          : <Typography variant="body2">AI allowance this month: {brand.allowance_used_percent}% used.</Typography>)}
        {(brand.bank ?? []).map(a => <ProspectBank key={a.audience_hash} bank={a} several={(brand.bank ?? []).length > 1} />)}
        <BrandBilling businessId={businessId} brandId={brand.brand_id} brandName={brand.name} />
        <FormControlLabel control={<Checkbox checked={brand.enabled} disabled={api.busy}
          onChange={(_, v) => save('research', { enabled: v })} />} label={`${assistantName} researches new contacts for ${brand.name} each weekday`} />
        <Typography variant="body2">This month: {pounds(brand.spent_pence)} of {pounds(brand.monthly_cap_pence)}. Research for {brand.name} pauses when its budget is reached.</Typography>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          <TextField size="small" type="number" label="Monthly budget (£)" value={budget} inputProps={{ min }}
            placeholder={(brand.monthly_cap_pence / 100).toFixed(0)} onChange={e => setBudget(e.target.value)}
            helperText={`At least £${min.toFixed(0)}`} />
          <Button variant="outlined" disabled={api.busy || budget === '' || Number(budget) < min || Number(budget) > 1000}
            onClick={async () => { if (await save('research', { monthly_cap_pence: Math.round(Number(budget) * 100) })) setBudget(''); }}>Save budget</Button>
        </Stack>
        <Typography variant="subtitle2">What {assistantName} has learned for {brand.name}</Typography>
        <Typography variant="body2" color="text.secondary">
          {assistantName} learns from this brand's own results: which sectors, areas and roles reply. Add your own notes too, one per line.
        </Typography>
        <TextField multiline minRows={3} value={notes ?? brand.lessons.join('\n')} onChange={e => setNotes(e.target.value)}
          placeholder="e.g. Independent studios reply far more than chains." />
        <Button variant="outlined" disabled={api.busy || notes === null} sx={{ alignSelf: 'flex-start' }}
          onClick={async () => { if (await save('research/lessons', { lessons: (notes || '').split('\n').map(s => s.trim()).filter(Boolean) })) setNotes(null); }}>
          Save notes
        </Button>
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}

// ------------------------------------------------- OUT-11: auto-approve ---

interface AutopilotState { enabled: boolean; valid: boolean; reason?: string | null; manual_accepted: number; needed: number; granted_at?: string | null }

export function AutopilotSwitch({ businessId, campaign }: { businessId: string; campaign: { id: string; version: number; sequence_version: number } }) {
  const assistantName = useAssistantName();
  const client = useQueryClient();
  const api = useCall(businessId);
  const [confirming, setConfirming] = useState(false);
  const state = useQuery<Record<string, AutopilotState>>({
    queryKey: ['outreach-autopilot', businessId],
    queryFn: async () => (await apiRequest('GET', setupPath('autopilot'))).json(), retry: false,
  });
  const s = state.data?.[campaign.id];
  if (!s) return null;
  const refresh = () => client.invalidateQueries({ queryKey: ['outreach-autopilot', businessId] });
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
          <Typography variant="h6">Automatic sending</Typography>
          <Chip size="small" color={s.enabled && s.valid ? 'success' : 'default'}
            label={s.enabled && s.valid ? 'On' : s.enabled ? 'Paused' : 'Off'} />
        </Stack>
        {s.needed > 0 ? (
          <Typography variant="body2">
            Approve this campaign's first emails yourself to build trust: {s.manual_accepted} of 5 done, {s.needed} to go.
            Then you can let {assistantName} send them for you.
          </Typography>
        ) : s.enabled ? (
          <>
            <Typography variant="body2">
              {assistantName} sends this campaign's approved emails for you: one at a time, spread through the day, weekdays 9–5,
              within your limits. Answers to replies still wait for you.
            </Typography>
            {!s.valid && s.reason && <Alert severity="warning">{s.reason}</Alert>}
            <Button variant="outlined" color="warning" disabled={api.busy} sx={{ alignSelf: 'flex-start' }}
              onClick={async () => { await api.call('DELETE', `autopilot/${campaign.id}`); refresh(); }}>
              Turn off automatic sending
            </Button>
          </>
        ) : confirming ? (
          <>
            <Alert severity="info">
              {assistantName} will send this campaign's emails without asking each time: only the wording you approved, from this
              campaign's mailbox, within its caps and warm-up, weekdays 9–5. Every opt-out, reply check and pause still
              applies. Changing the wording or sender turns it off until you switch it on again.
            </Alert>
            <Stack direction="row" spacing={1}>
              <Button variant="contained" disabled={api.busy} onClick={async () => {
                if (await api.call('POST', `autopilot/${campaign.id}`, { version: campaign.version, sequence_version: campaign.sequence_version })) {
                  setConfirming(false); refresh();
                }
              }}>Yes, let {assistantName} send them</Button>
              <Button onClick={() => setConfirming(false)}>Cancel</Button>
            </Stack>
          </>
        ) : (
          <Button variant="contained" sx={{ alignSelf: 'flex-start' }} onClick={() => setConfirming(true)}>
            Let {assistantName} send this campaign's emails automatically
          </Button>
        )}
        {api.error && <Alert severity="error">{api.error}</Alert>}
      </Stack>
    </Paper>
  );
}
