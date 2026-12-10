import { useState } from 'react';
import { Alert, Box, Button, Chip, Paper, Stack, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { apiRequest } from '@/lib/queryClient';
import { OutreachRecord, outreachError, useOutreachData, useOutreachOwner } from '@/hooks/useOutreachData';
import { useAssistantName } from '@/hooks/useAssistantName';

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
