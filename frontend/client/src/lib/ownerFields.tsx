import { useState, type ReactNode } from 'react';
import { Accordion, AccordionDetails, AccordionSummary, Box, Skeleton, Stack, Typography } from '@mui/material';

/**
 * OUT-30 B3 (Mike, 11 Dec 2026): no developer fields on owner screens.
 *
 * A stored record becomes words: no ids, no ISO timestamps, no true/false, no
 * "Unknown / unavailable" for a missing value (it is simply left out), no
 * version counters. The raw record stays one tap away, under "Technical
 * details", for support. Every owner screen uses this one formatter so they
 * read the same.
 */

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{3,12}/i;
const ISO = /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d/;
export const CONFIDENCE_SHOWN_FROM = 50;   // below this (as a percentage) the guess isn't worth showing

const LABELS: Record<string, string> = {
  company: 'Company', name: 'Name', role: 'Role', email: 'Email', domain: 'Website', stage: 'Stage',
  eligibility: 'Can be emailed', status: 'Status', category: 'Reply type', resolution: 'Handled',
  received_at: 'Received', created_at: 'Added', updated_at: 'Last changed', approved_at: 'Approved',
  retired_at: 'Retired', review_due_at: 'Review due', evidence_checked_at: 'Address checked',
  withhold_at: 'Must be emailed by', captured_at: 'Found', retention_due_at: 'Kept until',
  timezone: 'Time zone', business_daily_cap: 'Daily limit per brand', daily_cap: 'Daily limit',
  pause_all: 'All outreach paused', owner_cc_default: 'Copy me on every email', owner_cc_address: 'Copy-me address',
  topic: 'Topic', answer: 'Answer', source_reference: 'Source', confidence: 'Confidence',
  suppressed_at: 'Opted out', reason: 'Why', key_type: 'Opted out by', health_status: 'Inbox check',
  warmup_stage: 'Warm-up step', sending_days: 'Sending days', enabled: 'Switched on',
  subject: 'Subject', from_email: 'From', brand_name: 'Brand', mailbox_id: 'Sending from', brand_id: 'Brand',
  campaign_id: 'Campaign', prospect_id: 'Person',
};
const VALUES: Record<string, string> = {
  unknown: 'Not sorted yet', ready: 'Ready', paused: 'Paused', draft: 'Not started', approved: 'Approved',
  pending: 'Waiting', resolved: 'Handled', handed_over: 'You are handling it', dismissed: 'Dismissed',
  eligible: 'Yes', ineligible: 'No', manual_opt_out: 'You recorded it', unsubscribe: 'They unsubscribed',
  interested: 'Interested', question: 'Asked a question', not_now: 'Not now', objection: 'Objection',
  wrong_person: 'Wrong person', referral: 'Passed you on', bounce: 'Bounced', out_of_office: 'Out of office',
  email: 'Email address', domain: 'Whole company',
};
// Keys that are bookkeeping, not facts the owner reads.
const HIDDEN = /(^id$|_id$|_ids$|digest|hash|version$|^version|_by$|token|ciphertext|evidence$|payload|snapshot|key$)/i;
// Ids that can be shown as a name when the screen knows the name.
const NAMED = new Set(['mailbox_id', 'brand_id', 'campaign_id', 'prospect_id']);

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2026-11-18T15:59:58+00:00" -> "18 Nov, 3:59pm" (UK time). Anything else comes back untouched. */
export function formatWhen(value: unknown, now: Date = new Date()): string {
  if (typeof value !== 'string' || !ISO.test(value)) return String(value ?? '');
  const d = new Date(value.includes('T') || value.includes('+') || value.endsWith('Z') ? value : `${value.replace(' ', 'T')}Z`);
  if (Number.isNaN(d.getTime())) return '';
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/London', day: 'numeric', month: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', hour12: false,
  }).formatToParts(d).map(p => [p.type, p.value]));
  const hour = Number(parts.hour) % 24, minute = parts.minute;
  const time = `${hour % 12 || 12}${minute === '00' ? '' : ':' + minute}${hour < 12 ? 'am' : 'pm'}`;
  const year = Number(parts.year) !== now.getFullYear() ? ` ${parts.year}` : '';
  return `${Number(parts.day)} ${MONTHS[Number(parts.month) - 1]}${year}, ${time}`;
}

export function humanKey(key: string): string {
  const words = key.replace(/_/g, ' ').trim();
  return LABELS[key] || words.charAt(0).toUpperCase() + words.slice(1);
}

export type NameLookup = Partial<Record<'mailbox_id' | 'brand_id' | 'campaign_id' | 'prospect_id', Record<string, string>>>;

/** One stored value in the owner's words, or null when it should not be shown at all. */
export function ownerValue(key: string, value: unknown): string | null {
  if (value === null || value === undefined || value === '') return null;
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number') {
    if (key === 'confidence') {
      const pct = value <= 1 ? value * 100 : value;
      return pct < CONFIDENCE_SHOWN_FROM ? null : `${Math.round(pct)}%`;
    }
    return String(value);
  }
  if (typeof value === 'object') return null;      // lists and nested records belong under Technical details
  const text = String(value);
  if (UUID.test(text)) return null;
  if (ISO.test(text)) return formatWhen(text);
  return VALUES[text] || text;
}

/** [label, text] pairs for an owner screen. Nothing here is an id, an ISO date, true/false or a counter. */
export function ownerEntries(record: Record<string, unknown>, lookup: NameLookup = {}): [string, string][] {
  const out: [string, string][] = [];
  for (const [key, raw] of Object.entries(record || {})) {
    if (NAMED.has(key)) {
      const name = lookup[key as keyof NameLookup]?.[String(raw)];
      if (name) out.push([humanKey(key), name]);
      continue;
    }
    if (HIDDEN.test(key)) continue;
    const text = ownerValue(key, raw);
    if (text !== null) out.push([humanKey(key), text]);
  }
  return out;
}

/** The raw record, for support, shown only when opened. */
export function TechnicalDetails({ record, title = 'Technical details' }: { record: unknown; title?: string }) {
  return (
    <Accordion disableGutters elevation={0} square slotProps={{ transition: { unmountOnExit: true } }}
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, '&:before': { display: 'none' }, bgcolor: 'transparent' }}>
      <AccordionSummary sx={{ minHeight: 44, '& .MuiAccordionSummary-content': { my: 0.5 } }}>
        <Typography variant="caption" color="text.secondary">{title}</Typography>
      </AccordionSummary>
      <AccordionDetails>
        <Box component="pre" sx={{ m: 0, fontSize: 12, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(record, null, 2)}</Box>
      </AccordionDetails>
    </Accordion>
  );
}

/** A record as plain label: value lines, with its raw form under Technical details. */
export function OwnerFields({ item, lookup, hideTechnical }: { item: Record<string, unknown>; lookup?: NameLookup; hideTechnical?: boolean }) {
  const entries = ownerEntries(item, lookup);
  return (
    <Stack spacing={0.5}>
      {entries.map(([label, text]) => (
        <Typography key={label} variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
          <Box component="span" sx={{ color: 'text.secondary' }}>{label}: </Box><strong>{text}</strong>
        </Typography>
      ))}
      {!hideTechnical && <TechnicalDetails record={item} />}
    </Stack>
  );
}

/** Skeleton rows in place of "Loading…" (OUT-30 B5). */
export function CardSkeleton({ rows = 3, label = 'Loading' }: { rows?: number; label?: string }) {
  return (
    <Stack spacing={1} role="status" aria-label={label} aria-busy="true" data-testid="skeleton">
      <Skeleton variant="rounded" height={22} width="40%" />
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} variant="rounded" height={16} width={i % 2 ? '90%' : '70%'} />)}
    </Stack>
  );
}

/** A section that opens on tap and tells you what is inside before you open it (OUT-30 B4). */
export function Collapsible({ title, summary, children, defaultOpen = false }: { title: string; summary?: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Accordion expanded={open} onChange={(_, v) => setOpen(v)} disableGutters variant="outlined" square
      slotProps={{ transition: { unmountOnExit: true } }} sx={{ borderRadius: 2, '&:before': { display: 'none' }, overflow: 'hidden' }}>
      <AccordionSummary aria-label={title} sx={{ minHeight: 56, px: 2 }}>
        <Stack spacing={0.25} sx={{ minWidth: 0 }}>
          <Typography sx={{ fontWeight: 700 }}>{title}</Typography>
          {summary && <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>{summary}</Typography>}
        </Stack>
      </AccordionSummary>
      <AccordionDetails sx={{ px: 2, pb: 2 }}>{children}</AccordionDetails>
    </Accordion>
  );
}
