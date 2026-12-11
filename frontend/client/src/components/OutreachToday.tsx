import { useState } from 'react';
import { Alert, Box, Button, Chip, Paper, Stack, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { apiRequest } from '@/lib/queryClient';
import { OutreachRecord, outreachError, useOutreachData, useOutreachOwner } from '@/hooks/useOutreachData';
import { useAssistantName } from '@/hooks/useAssistantName';
import { BRAND, type Tone } from '@/lib/outreachTheme';
import { Pill } from '@/components/OutreachLimits';
import LinearProgress from '@mui/material/LinearProgress';

// OUT-29 B2 (Mike, 10 Dec 2026): "a summary of the campaign/sends in the
// dashboard each day", with the Outreach dashboard a click away. One quiet
// panel: what went today against each inbox's limit, replies and bounces, what
// waits for the owner, and, once, the offer to send automatically.

export function inboxLine(i: OutreachRecord): string {
  const parts = [`${i.address || 'An inbox'}: ${i.sent_today} of ${i.limit} sent today`];
  if ((i.stepped_today || []).length) parts.push(`now sends ${Math.max(...i.stepped_today)} a day`);
  else if (i.binding === 'your limit') parts.push(`held at ${i.limit} by your own limit for this inbox`);
  else if (i.next && i.next.sending_days_to_go > 0) {
    parts.push(`${i.next.stage} a day after ${i.next.sending_days_to_go} more sending day${i.next.sending_days_to_go === 1 ? '' : 's'}`);
  } else if ((i.holding || []).length) parts.push(`staying at ${i.limit} for now: ${i.holding[0]}`);
  return parts.join(' · ');
}

/** What an inbox's `state` means, in the owner's words. Never "done" for an inbox that simply cannot send. */
export function stateWords(state: string | null | undefined): string {
  return ({
    sending: 'Sending',
    done_for_today: 'Done for today',
    paused: 'Paused',
    check_not_run: "Waiting for today's inbox check",
    check_failed: 'Inbox check failed',
    outside_hours: 'Waiting for 9am',
    weekend: 'Back on Monday',
    not_registered: 'Not set up for outreach yet',
  } as Record<string, string>)[state || ''] || 'Checking';
}
export function stateTone(state: string | null | undefined): Tone {
  return state === 'sending' || state === 'done_for_today' ? 'good'
    : state === 'check_failed' || state === 'not_registered' ? 'bad' : 'wait';
}

/** The Outreach Home's first block (B1.1): per inbox, sent X of Y today, a bar, a status word, the next email. */
export function TodayStrip({ today }: { today: OutreachRecord }) {
  const boxes = (today.inboxes || []) as OutreachRecord[];
  if (boxes.length === 0) return null;
  const next = today.next_automatic_minutes as number | null | undefined;
  return <Stack spacing={1.5} data-testid="today-strip">
    <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: 'repeat(auto-fit, minmax(280px, 1fr))' } }}>
      {boxes.map(i => {
        const limit = Number(i.limit ?? 0), sent = Number(i.sent_today ?? 0);
        const tone = stateTone(i.state);
        const colour = { good: BRAND.green, wait: BRAND.amber, bad: BRAND.red, info: BRAND.indigo }[tone];
        return <Paper key={i.mailbox_id} variant="outlined" sx={{ p: 2, borderRadius: 3, borderTop: `4px solid ${colour}` }}>
          <Stack spacing={1}>
            <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>{i.address || 'An inbox'}</Typography>
            <Typography sx={{ fontSize: 28, fontWeight: 800, lineHeight: 1.1 }}>{sent}<Box component="span" sx={{ fontSize: 16, fontWeight: 500, color: 'text.secondary' }}> of {limit} sent today</Box></Typography>
            <LinearProgress variant="determinate" value={limit ? Math.min(100, (sent / limit) * 100) : 0}
              aria-label={`${sent} of ${limit} sent today`} sx={{ height: 8, borderRadius: 4, bgcolor: 'action.hover', '& .MuiLinearProgress-bar': { background: BRAND.gradient } }} />
            <Box><Pill tone={tone}>{stateWords(i.state)}</Pill></Box>
          </Stack>
        </Paper>;
      })}
    </Box>
    {next ? <Typography variant="body2" color="text.secondary">Next email in about {next} min.</Typography> : null}
  </Stack>;
}

export default function OutreachToday({ businessId }: { businessId: string }) {
  const assistantName = useAssistantName();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const q = useOutreachData(businessId, 'setup/today');
  const owner = useOutreachOwner(businessId);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const t = q.data as OutreachRecord | undefined;
  if (!t || !Array.isArray(t.inboxes) || t.inboxes.length === 0) return null;
  const auto = t.autosend || {};
  async function choose(method: 'POST', path: string) {
    setBusy(true); setError('');
    try {
      await apiRequest(method, `/v1/outreach/setup/${path}`, {});
      queryClient.invalidateQueries({ queryKey: ['outreach', businessId] });
      queryClient.invalidateQueries({ queryKey: ['aria-actions'] });
    } catch (e) { setError(outreachError(e)); } finally { setBusy(false); }
  }
  const quiet = !t.sent_today && !t.replies_today && !t.bounces_today && !t.waiting_for_you && !auto.offer;
  return <Paper variant="outlined" sx={{ p: 2, borderRadius: 3, mb: 2, overflowWrap: 'anywhere' }} data-testid="outreach-today">
    <Stack spacing={1}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>Outreach today</Typography>
        <Chip size="small" color={(auto.on && auto.valid) || auto.campaign_grants > 0 ? 'success' : 'default'}
          label={auto.on && auto.valid ? `${assistantName} sends automatically`
            : auto.campaign_grants > 0 ? `${auto.campaign_grants} campaign${auto.campaign_grants === 1 ? '' : 's'} send automatically`
              : 'You approve each email'} />
      </Stack>
      {auto.offer && owner.data && <Alert severity="info" sx={{ '& .MuiAlert-message': { width: '100%' } }}>
        <Typography variant="body2">
          You've approved {auto.earned} outreach emails yourself. Shall I send the rest automatically from now on? I'll keep
          to each inbox's warm-up limit, space emails 90–120 seconds apart, and replies always stay with you.
        </Typography>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mt: 1, '& .MuiButton-root': { minHeight: 44 } }}>
          <Button variant="contained" disabled={busy} onClick={() => choose('POST', 'autosend')}>Yes, send automatically</Button>
          <Button disabled={busy} onClick={() => choose('POST', 'autosend/not-now')}>Not now</Button>
        </Stack>
      </Alert>}
      {quiet ? <Typography variant="body2" color="text.secondary">Nothing sent yet today.</Typography> : <>
        {t.inboxes.map((i: OutreachRecord) => <Typography key={i.mailbox_id} variant="body2">{inboxLine(i)}</Typography>)}
        {(t.replies_today > 0 || t.bounces_today > 0) && <Typography variant="body2">
          {[t.replies_today ? `${t.replies_today} repl${t.replies_today === 1 ? 'y' : 'ies'}` : '',
            t.bounces_today ? `${t.bounces_today} bounce${t.bounces_today === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · ')} today
        </Typography>}
        {t.waiting_for_you > 0 && <Typography variant="body2">
          {t.waiting_for_you} email{t.waiting_for_you === 1 ? '' : 's'} waiting for your approval below
          {t.room_left_today > 0 ? ` · ${t.room_left_today} more can go today` : ' · none more can go today'}
        </Typography>}
      </>}
      {error && <Alert severity="error">{error}</Alert>}
      <Box><Button size="small" sx={{ px: 0 }} onClick={() => navigate('/app/outreach')}>Open outreach</Button></Box>
    </Stack>
  </Paper>;
}
