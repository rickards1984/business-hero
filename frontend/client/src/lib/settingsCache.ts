import type { QueryClient } from '@tanstack/react-query';

/**
 * MSG-2a: the business settings (and so the assistant's name) are cached per signed-in user under
 * ['v1','business','settings', userId]. Only the signed-in user's entry may survive: on sign-out every entry
 * goes, and on a change of user every other user's entry goes.
 */
export const SETTINGS_KEY = ['v1', 'business', 'settings'] as const;

export function settingsKey(userId: string | null | undefined) {
  return [...SETTINGS_KEY, userId ?? null] as const;
}

export function dropOtherUsersSettings(client: QueryClient, userId: string | null | undefined) {
  client.removeQueries({ queryKey: SETTINGS_KEY, predicate: (q) => q.queryKey[3] !== (userId ?? null) });
}
