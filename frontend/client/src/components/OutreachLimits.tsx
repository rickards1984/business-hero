import { useState, type ReactNode } from 'react';
import { Box, Button, IconButton, Stack, Typography } from '@mui/material';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';
import { BRAND } from '@/lib/outreachTheme';

/**
 * OUT-30 D1 (Mike, 11 Dec 2026): one limit per inbox, said in plain English. Every limit on the Daily
 * limits screen is the same three things: a plain button, one sentence with the live numbers, and an
 * (i) that opens on a tap (phones have no hover) and explains it in two sentences.
 */

export const REMOVE_LIMIT = "Remove this campaign's limit";
export const REMOVE_LIMIT_TO = 20;   // "let the inbox decide" stores 20: the existing value that follows the boost

const emails = (n: number) => `${n} ${n === 1 ? 'email' : 'emails'}`;

export interface CampaignLimitFacts { campaignLimit: number; inbox: string; inboxHeadroom: number; warmingUp: boolean }

export function campaignLimitSentence(f: CampaignLimitFacts): string {
  const now = f.warmingUp ? `${f.inboxHeadroom} now, rising as the inbox warms up` : `${f.inboxHeadroom} now`;
  return `This campaign is limited to ${emails(f.campaignLimit)} a day. Remove the limit and it sends as many as ${f.inbox} allows today (${now}).`;
}

export const WARMUP_EXPLAINED = "A new inbox starts small to protect its reputation: 5 emails a day, then 10, then 20 as it proves itself. "
  + "This is the inbox's warm-up, and it moves up by itself while the record stays clean.";
export const CAMPAIGN_EXPLAINED = "A campaign's own limit holds it back even when its inbox could send more. "
  + "Removing it hands the decision to the inbox, and you can set a limit again at any time.";

/** The (i): opens on tap, closes on tap. */
export function InfoTip({ children, label = 'What does this mean?' }: { children: ReactNode; label?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <IconButton size="small" aria-label={label} aria-expanded={open} onClick={() => setOpen(o => !o)}
        sx={{ width: 44, height: 44, color: BRAND.indigo }}>
        <InfoOutlinedIcon fontSize="small" />
      </IconButton>
      {open && <Typography variant="body2" role="note" sx={{ flexBasis: '100%', bgcolor: 'action.hover', borderRadius: 1.5, p: 1.25 }}>{children}</Typography>}
    </>
  );
}

/** One limit: a plain button, one live sentence, a tap-to-open (i). */
export function LimitRow({ sentence, button, onPress, disabled, info }: {
  sentence: ReactNode; button?: string; onPress?: () => void; disabled?: boolean; info: ReactNode;
}) {
  return (
    <Stack direction="row" useFlexGap flexWrap="wrap" alignItems="center" columnGap={0.5} rowGap={1}>
      <Typography variant="body2" sx={{ flex: '1 1 240px', minWidth: 0 }}>{sentence}</Typography>
      <InfoTip>{info}</InfoTip>
      {button && <Button variant="contained" disabled={disabled} onClick={onPress} sx={{ minHeight: 44, flexBasis: { xs: '100%', sm: 'auto' } }}>{button}</Button>}
    </Stack>
  );
}

/**
 * A campaign's own limit. The button appears only when this limit is the one holding sends back
 * (`binding === 'campaign'`); otherwise there is nothing to remove that would change anything.
 */
export function CampaignLimitRow({ binding, onRemove, disabled, ...facts }: CampaignLimitFacts & {
  binding: string | null | undefined; onRemove: (limit: number) => void; disabled?: boolean;
}) {
  const holding = binding === 'campaign';
  return (
    <LimitRow sentence={holding ? campaignLimitSentence(facts) : `This campaign's own limit is ${emails(facts.campaignLimit)} a day. It is not the limit holding sends back today.`}
      button={holding ? REMOVE_LIMIT : undefined} disabled={disabled} onPress={() => onRemove(REMOVE_LIMIT_TO)}
      info={holding ? <>{CAMPAIGN_EXPLAINED} {facts.warmingUp ? WARMUP_EXPLAINED : ''}</> : CAMPAIGN_EXPLAINED} />
  );
}

/** Words for what is setting a limit, as the server reports it (`binding`). */
export function bindingWords(binding: string | null | undefined): string {
  return ({
    warmup: "the inbox's warm-up", boost: "the inbox's boosted limit", owner_inbox: 'your own limit for this inbox',
    provider: "the email provider's limit", ceiling: "this inbox's safety ceiling for all mail, replies included",
    brand_day: "the brand's daily limit", brand_month: "the brand's monthly allowance", campaign: "this campaign's own limit",
  } as Record<string, string>)[binding || ''] || 'the inbox';
}

export function Pill({ tone, children }: { tone: 'good' | 'wait' | 'bad' | 'info'; children: ReactNode }) {
  const colour = { good: BRAND.green, wait: BRAND.amber, bad: BRAND.red, info: BRAND.indigo }[tone];
  const bg = { good: BRAND.greenBg, wait: BRAND.amberBg, bad: BRAND.redBg, info: 'rgba(79, 70, 229, 0.10)' }[tone];
  return <Box component="span" sx={{ display: 'inline-block', px: 1.25, py: 0.25, borderRadius: 99, fontSize: 13, fontWeight: 700, color: colour, bgcolor: bg }}>{children}</Box>;
}
