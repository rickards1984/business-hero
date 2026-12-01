import { useEffect } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/contexts/AuthContext';
import { apiRequest } from '@/lib/queryClient';
import { dropOtherUsersSettings, settingsKey } from '@/lib/settingsCache';

export { SETTINGS_KEY, settingsKey } from '@/lib/settingsCache';

/**
 * MSG-2a (docs/MSG-2-TICKET.md §5, §10): the name this business gives its assistant.
 *
 * Read from GET /v1/business/settings, keyed by the signed-in user, so one user's answer is never shown to
 * another. "Aria" while loading, on error and when signed out.
 */
export const DEFAULT_ASSISTANT_NAME = 'Aria';

interface SettingsResponse {
  assistant_name?: string;
}

export function useAssistantName(): string {
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const client = useQueryClient();

  useEffect(() => {
    // AuthProvider does this for the whole app (it outlives every page); this covers a hook that sees the
    // change first.
    dropOtherUsersSettings(client, userId);
  }, [client, userId]);

  const { data, isError } = useQuery<SettingsResponse>({
    queryKey: settingsKey(userId),
    queryFn: async () => (await apiRequest('GET', '/v1/business/settings')).json(),
    enabled: !!userId,
    staleTime: 5 * 60 * 1000,
  });

  if (!userId || isError) return DEFAULT_ASSISTANT_NAME;   // a failed refetch never keeps an older name
  const name = data?.assistant_name;
  return typeof name === 'string' && name.trim() ? name : DEFAULT_ASSISTANT_NAME;
}
