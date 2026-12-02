import { useState } from 'react';
import { Alert, Box, Button, Card, CardContent, Stack, TextField, Typography } from '@mui/material';
import { useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/contexts/AuthContext';
import { apiRequest } from '@/lib/queryClient';
import { settingsKey, useAssistantName } from '@/hooks/useAssistantName';

/** MSG-2a: the owner names their assistant. The server validates and refuses with a reason. */

function reason(err: unknown): string {
  const raw = (err as Error)?.message || '';
  const body = raw.replace(/^\d+:\s*/, '');
  try {
    const detail = JSON.parse(body)?.detail;
    if (typeof detail === 'string') return detail;
  } catch {
    /* not JSON */
  }
  return raw.startsWith('403') ? 'Only the business owner can change the name.'
    : 'That name could not be saved. Please try again.';
}

export function AssistantNameField() {
  const name = useAssistantName();
  const { user } = useAuth();
  const client = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const submit = async (value: string | null) => {
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const r = await apiRequest('PUT', '/v1/business/assistant-name', { name: value });
      const out = await r.json();
      // A first load still in flight started before the save; v5 would hand that stale answer back to a
      // refetch, so it is cancelled first and the settings are fetched again.
      await client.cancelQueries({ queryKey: settingsKey(user?.id) });
      await client.invalidateQueries({ queryKey: settingsKey(user?.id) });
      setDraft(null);
      setSaved(out?.assistant_name ?? null);
    } catch (e) {
      setError(reason(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card sx={{ mb: 3 }}>
      <CardContent>
        <Typography variant="h3" sx={{ mb: 1 }}>Your assistant's name</Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} alignItems={{ sm: 'center' }}>
          <TextField size="small" label="Assistant's name" value={draft ?? name}
            inputProps={{ maxLength: 24 }}
            onChange={(e) => setDraft(e.target.value)} />
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button variant="contained" disabled={busy} onClick={() => submit((draft ?? name).trim())}>
              Save
            </Button>
            <Button variant="outlined" disabled={busy} onClick={() => submit(null)}>
              Reset to Aria
            </Button>
          </Box>
        </Stack>
        {error && <Alert severity="error" role="alert" sx={{ mt: 1.5 }}>{error}</Alert>}
        {saved && !error && <Alert severity="success" role="status" sx={{ mt: 1.5 }}>Saved. You'll now see {saved} in the app.</Alert>}
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
          Emails, calls, WhatsApp and board meetings will use the new name in a later update.
        </Typography>
      </CardContent>
    </Card>
  );
}
