import { useState } from 'react';
import { Box, Button, Paper, Stack, Typography } from '@mui/material';
import { OutreachRecord, useOutreachData } from '@/hooks/useOutreachData';
import { useClockTick, withheld } from '@/lib/outreachWithhold';
import { BRAND, toneBg, toneColour, type Tone } from '@/lib/outreachTheme';
import { CardSkeleton, formatWhen } from '@/lib/ownerFields';
import { Pill } from '@/components/OutreachLimits';

/**
 * OUT-30 B1.2 and B1.4: "Coming up" and "Aria and the scouts". Both come from the server's own
 * order and stored rows (`GET /v1/outreach/setup/today`): the list is a projection of what the
 * sender will actually take, and every timeline line is one stored fact.
 */

/** "Email 1 of 3", the first email or a follow-up. */
export const stepWords = (step: number) => (step <= 1 ? 'first email' : `follow-up ${step - 1}`);

function Section({ title, note, tone = 'info', children }: { title: string; note?: string; tone?: Tone; children: React.ReactNode }) {
  return <Paper variant="outlined" sx={{ p: 2, borderRadius: 3, borderLeft: `4px solid ${toneColour(tone)}` }}>
    <Typography variant="subtitle1" sx={{ fontWeight: 800 }}>{title}</Typography>
    {note && <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{note}</Typography>}
    <Box sx={{ mt: note ? 0 : 1 }}>{children}</Box>
  </Paper>;
}
export { Section as HomeSection };

function Draft({ businessId, campaignId, step }: { businessId: string; campaignId: string; step: number }) {
  const q = useOutreachData(businessId, `campaigns/${campaignId}/emails`);
  if (q.isLoading) return <CardSkeleton rows={2} label="Loading the draft" />;
  const emails = ((q.data as unknown as { emails?: { ordinal: number; subject: string; body: string }[] } | undefined)?.emails) || [];
  const email = emails.find(e => e.ordinal === step - 1);
  if (!email) return <Typography variant="body2" color="text.secondary">The wording isn't available just now.</Typography>;
  return <Box sx={{ bgcolor: 'action.hover', borderRadius: 2, p: 1.5 }}>
    <Typography variant="body2"><strong>{email.subject}</strong></Typography>
    <Typography variant="body2" sx={{ whiteSpace: 'pre-line', mt: 0.5 }}>{email.body}</Typography>
  </Box>;
}

/** One row, opened: who it is (names on tap, from the server's retention-aware detail) and the wording. */
function RowDetail({ businessId, enrolmentId, campaignId, step }: { businessId: string; enrolmentId: string; campaignId: string; step: number }) {
  const who = useOutreachData(businessId, `setup/today/coming-up/${enrolmentId}`);
  const person = who.data as unknown as OutreachRecord | undefined;
  return <Stack spacing={1}>
    {who.isLoading ? <CardSkeleton rows={1} label="Loading who this is" />
      : person?.details_withheld ? <Typography variant="body2">This person's details are withheld, so the email can't be shown.</Typography>
        : person ? <Typography variant="body2"><strong>{person.name || 'Name not recorded'}</strong>{person.email ? ` · ${person.email}` : ''}</Typography>
          : <Typography variant="body2" color="text.secondary">Who this is isn't available just now.</Typography>}
    {!person?.details_withheld && <Draft businessId={businessId} campaignId={campaignId} step={step} />}
  </Stack>;
}

export function ComingUp({ businessId, today }: { businessId: string; today: OutreachRecord }) {
  const up = today.coming_up as { items: OutreachRecord[]; more_today: number; waiting: number } | undefined;
  const [open, setOpen] = useState('');
  const tick = useClockTick();   // OUT-13: a row is withheld at its person's deadline by the browser's clock too
  if (!up) return null;
  const on = !!today.autosend?.on || (today.autosend?.campaign_grants || 0) > 0;
  const owner = today.waiting_for_you || 0;
  return <Section title="Coming up" tone="info" note={on ? 'The emails due today, in the order they will go. Names stay out of sight until you open one.' : undefined}>
    {!on ? <Typography variant="body2" color="text.secondary">
      {owner > 0 ? `Automatic sending is off, so nothing goes until you approve it. ${owner} ${owner === 1 ? 'email is' : 'emails are'} waiting for you below.`
        : 'Automatic sending is off, so nothing goes until you approve it.'}</Typography>
      : up.items.length === 0 ? <Typography variant="body2" color="text.secondary">Nothing is due. When someone is, they will appear here.</Typography>
        : <Stack spacing={1}>
          {up.items.map(row => {
            const i = withheld(row, tick);
            const tone: Tone = i.when === 'today' ? 'good' : 'wait';
            const id = String(i.enrolment_id);
            return <Paper key={id} variant="outlined" sx={{ p: 1.5, borderRadius: 2, bgcolor: toneBg(tone) }}>
              <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" useFlexGap flexWrap="wrap">
                <Box sx={{ minWidth: 0, flex: '1 1 200px' }}>
                  <Typography sx={{ fontWeight: 700, overflowWrap: 'anywhere' }}>{i.details_withheld ? 'Details withheld' : (i.company || 'A company')}</Typography>
                  <Typography variant="body2" color="text.secondary">{[i.details_withheld ? null : i.role, stepWords(Number(i.step))].filter(Boolean).join(' · ')}</Typography>
                </Box>
                <Pill tone={tone}>{i.when === 'today' ? 'Today' : 'Waiting'}</Pill>
                <Button size="small" sx={{ minHeight: 44 }} onClick={() => setOpen(open === id ? '' : id)}>{open === id ? 'Hide the email' : 'See the email'}</Button>
              </Stack>
              {i.when === 'waiting' && i.reason && <Typography variant="body2" sx={{ mt: 0.5 }}>{String(i.reason).replace(/^./, c => c.toUpperCase())}</Typography>}
              {open === id && <Box sx={{ mt: 1 }}><RowDetail businessId={businessId} enrolmentId={id} campaignId={String(i.campaign_id)} step={Number(i.step)} /></Box>}
            </Paper>;
          })}
          {(up.more_today > 0 || up.waiting > 0) && <Typography variant="body2" color="text.secondary">
            {[up.more_today > 0 && `${up.more_today} more due today`, up.waiting > 0 && `${up.waiting} waiting for the next weekday`].filter(Boolean).join(' · ')}
          </Typography>}
        </Stack>}
  </Section>;
}

const KIND_COLOUR: Record<string, string> = { sent: BRAND.green, replies: BRAND.indigo, research: BRAND.blue, warmup: BRAND.amber };

export function AriaTimeline({ today, name }: { today: OutreachRecord; name: string }) {
  const lines = (today.timeline || []) as OutreachRecord[];
  return <Section title={`${name} and the scouts`} note="What happened today, from the record. Nothing here is a guess.">
    {lines.length === 0 ? <Typography variant="body2" color="text.secondary">Nothing yet today.</Typography> : <Stack spacing={1}>
      {lines.map((l, i) => <Stack key={`${l.kind}-${i}`} direction="row" spacing={1.25} alignItems="flex-start">
        <Box sx={{ width: 10, height: 10, borderRadius: '50%', mt: 0.8, flexShrink: 0, bgcolor: KIND_COLOUR[l.kind] || BRAND.indigo }} />
        <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>
          {l.at ? <Box component="span" sx={{ color: 'text.secondary' }}>{formatWhen(l.at).split(', ').pop()} · </Box> : null}{l.text}
        </Typography>
      </Stack>)}
    </Stack>}
    {(today.being_sent_automatically || 0) > 0 && <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
      {today.being_sent_automatically} {today.being_sent_automatically === 1 ? 'email is' : 'emails are'} being sent automatically right now.</Typography>}
  </Section>;
}
