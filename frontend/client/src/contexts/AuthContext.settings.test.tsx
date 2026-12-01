// @vitest-environment jsdom
/**
 * MSG-2a (Codex code review 1, finding 1): the REAL AuthProvider clears the cached assistant name on sign-out,
 * even when every component reading it has already unmounted (AppShell unmounts its pages at once). Signing
 * back in to the same account then fetches afresh, with production's query defaults (refetchOnMount: false).
 */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => ({
  session: null as null | { access_token: string; user: { id: string; email: string } },
  listener: null as null | ((event: string, session: unknown) => void),
}));
vi.mock('@/lib/supabase', () => {
  const chain: any = new Proxy({}, {
    get: (_t, prop) => (prop === 'then' ? undefined
      : prop === 'maybeSingle' ? async () => ({ data: null, error: null })
      : () => chain),
  });
  return {
    supabase: {
      auth: {
        getSession: async () => ({ data: { session: auth.session } }),
        refreshSession: async () => ({ error: null }),
        signOut: async () => {},
        onAuthStateChange: (cb: (event: string, session: unknown) => void) => {
          auth.listener = cb;
          return { data: { subscription: { unsubscribe: () => {} } } };
        },
      },
      from: () => chain,
    },
  };
});

import { AuthProvider, useAuth } from '@/contexts/AuthContext';
import { useAssistantName } from '@/hooks/useAssistantName';

let names: Record<string, string> = {};
function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function Name() {
  return <span data-testid="name">{useAssistantName()}</span>;
}
function Shell() {                       // like AppShell: nothing that reads the name is mounted when signed out
  const { user } = useAuth();
  return user ? <Name /> : <span data-testid="signed-out" />;
}

async function signIn(id: string) {
  auth.session = { access_token: 't', user: { id, email: `${id}@example.invalid` } };
  await act(async () => auth.listener!('SIGNED_IN', auth.session));
}
async function signOut() {
  auth.session = null;
  await act(async () => auth.listener!('SIGNED_OUT', null));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  auth.session = null;
  names = {};
});

describe('AuthProvider and the cached assistant name', () => {
  it('clears it on sign-out and fetches afresh when the same user signs back in', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => (String(url).endsWith('/v1/business/settings')
      ? json(200, { settings: {}, assistant_name: names[auth.session?.user.id ?? ''] ?? 'Aria' })
      : json(404, {}))));
    names['user-a'] = 'Max';
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5 * 60 * 1000,
                                                                   refetchOnMount: false } } });
    render(<QueryClientProvider client={client}><AuthProvider><Shell /></AuthProvider></QueryClientProvider>);
    await waitFor(() => expect(auth.listener).toBeTruthy());
    await act(async () => {});                                // the provider's first session check settles
    await signIn('user-a');
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));

    await signOut();
    await screen.findByTestId('signed-out');
    await waitFor(() => expect(client.getQueryData(['v1', 'business', 'settings', 'user-a'])).toBeUndefined());

    names['user-a'] = 'Sam';                                  // renamed meanwhile (another device)
    await signIn('user-a');
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Sam'));
  });
});
