import { useEffect } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/contexts/AuthContext';
import { apiRequest } from '@/lib/queryClient';

/**
 * MSG-2a (docs/MSG-2-TICKET.md §5, §10): the name this business gives its assistant.
 *
 * Read from GET /v1/business/settings, keyed by the signed-in user, so one user's answer is never shown to
 * another. "Aria" while loading, on error and when signed out.
 */
export const DEFAULT_ASSISTANT_NAME = 'Aria';

export const SETTINGS_KEY = ['v1', 'business', 'settings'] as const;

export function settingsKey(userId: string | null | undefined) {
  return [...SETTINGS_KEY, userId ?? null] as const;
}

interface SettingsResponse {
  assistant_name?: string;
}

export function useAssistantName(): string {
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const client = useQueryClient();

  useEffect(() => {
    // A change of signed-in user (or signing out) drops every other user's settings.
    client.removeQueries({
      queryKey: SETTINGS_KEY,
      predicate: (q) => q.queryKey[3] !== userId,
    });
  }, [client, userId]);

  const { data } = useQuery<SettingsResponse>({
    queryKey: settingsKey(userId),
    queryFn: async () => (await apiRequest('GET', '/v1/business/settings')).json(),
    enabled: !!userId,
    staleTime: 5 * 60 * 1000,
  });

  if (!userId) return DEFAULT_ASSISTANT_NAME;
  const name = data?.assistant_name;
  return typeof name === 'string' && name.trim() ? name : DEFAULT_ASSISTANT_NAME;
}
