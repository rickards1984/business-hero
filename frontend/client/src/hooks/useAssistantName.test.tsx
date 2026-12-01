// @vitest-environment jsdom
/**
 * MSG-2a (docs/MSG-2-TICKET.md §5, §10): the assistant's name in the app.
 *
 * - useAssistantName() reads GET /v1/business/settings under ['v1','business','settings', userId].
 * - It is "Aria" while loading, on error, and when signed out.
 * - A change of user removes every other user's settings query, so a slow response for the earlier user is
 *   never shown for the next one.
 * - AssistantNameField saves via PUT /v1/business/assistant-name, shows the server's refusal, resets to Aria
 *   and refetches.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => ({ user: null as null | { id: string } }));
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => ({ user: auth.user }) }));
vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: { access_token: 't' } } }),
                      refreshSession: async () => ({ error: null }) } },
}));

import { AssistantNameField } from '@/components/AssistantNameField';
import AriaAutomationsSettings from '@/pages/AriaAutomationsSettings';
import { DEFAULT_ASSISTANT_NAME, useAssistantName } from '@/hooks/useAssistantName';

type Pending = { url: string; method: string; body: any; resolve: (r: Response) => void };
let pending: Pending[] = [];
let server: { names: Record<string, string> };

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

/** A fetch whose responses the test releases explicitly (manual) or at once (auto). */
function installFetch(mode: 'auto' | 'manual') {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = (init?.method || 'GET').toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    const who = auth.user?.id ?? 'nobody';                                  // who asked, at request time
    const respond = (): Response => {
      if (url.endsWith('/v1/business/settings') && method === 'GET') {
        return json(200, { id: 's', business_id: who, settings: {}, assistant_name: server.names[who] ?? 'Aria' });
      }
      if (url.endsWith('/v1/business/assistant-name') && method === 'PUT') {
        if (body.name === 'Siri') return json(422, { detail: '"Siri" can\'t be used as a name.' });
        if (body.name === null) delete server.names[who]; else server.names[who] = body.name;
        return json(200, { assistant_name: server.names[who] ?? 'Aria' });
      }
      if (url.endsWith('/v1/automations/invoice-chasing') && method === 'GET') {
        return json(200, { enabled: false, first_after_days: 7, every_days: 7, max_auto_stage: 3,
                           start_hour: 9, end_hour: 17, weekdays_only: true, customer_gap_days: 7,
                           daily_cap: 20, paused_customers: [] });          // the real shape (automations.CHASE_DEFAULTS)
      }
      return json(404, { detail: 'not found' });
    };
    if (mode === 'auto') return Promise.resolve(respond());
    return new Promise<Response>((resolve) => pending.push({ url, method, body, resolve: () => resolve(respond()) }));
  }));
}

function Name() {
  return <span data-testid="name">{useAssistantName()}</span>;
}

function renderWith(ui: React.ReactElement, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const utils = render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  return { ...utils, client, rerenderWith: (next: React.ReactElement) =>
    utils.rerender(<QueryClientProvider client={client}>{next}</QueryClientProvider>) };
}

beforeEach(() => {
  pending = [];
  server = { names: {} };
  auth.user = { id: 'user-a' };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('useAssistantName', () => {
  it('defaults to Aria and exports the default', async () => {
    installFetch('auto');
    expect(DEFAULT_ASSISTANT_NAME).toBe('Aria');
    renderWith(<Name />);
    expect(screen.getByTestId('name').textContent).toBe('Aria');            // while loading
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.getByTestId('name').textContent).toBe('Aria');
  });

  it('shows the business name for its assistant once loaded', async () => {
    installFetch('auto');
    server.names['user-a'] = 'Max';
    renderWith(<Name />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
  });

  it('is Aria when the settings request fails', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(500, { detail: 'boom' })));
    renderWith(<Name />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.getByTestId('name').textContent).toBe('Aria');
  });

  it('is Aria again when a refetch fails after a name was loaded (Codex code review 1)', async () => {
    installFetch('auto');
    server.names['user-a'] = 'Max';
    const { client } = renderWith(<Name />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    vi.stubGlobal('fetch', vi.fn(async () => json(500, { detail: 'boom' })));
    await act(async () => { await client.refetchQueries({ queryKey: ['v1', 'business', 'settings', 'user-a'] }); });
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Aria'));
  });

  it('is Aria and makes no request when signed out', async () => {
    installFetch('auto');
    auth.user = null;
    renderWith(<Name />);
    await act(async () => {});
    expect(fetch).not.toHaveBeenCalled();
    expect(screen.getByTestId('name').textContent).toBe('Aria');
  });

  it('keys the query by user and refetches on sign-in', async () => {
    installFetch('auto');
    server.names = { 'user-a': 'Max', 'user-b': 'Sam' };
    const { client, rerenderWith } = renderWith(<Name />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    expect(client.getQueryData(['v1', 'business', 'settings', 'user-a'])).toBeTruthy();
    auth.user = null;                                                       // sign out
    rerenderWith(<Name />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Aria'));
    expect(client.getQueryData(['v1', 'business', 'settings', 'user-a'])).toBeUndefined();
    auth.user = { id: 'user-b' };                                           // sign in as someone else
    rerenderWith(<Name />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Sam'));
  });

  it("never shows a slow response for the previous user to the next one", async () => {
    installFetch('manual');
    server.names = { 'user-a': 'Max', 'user-b': 'Sam' };
    const { rerenderWith } = renderWith(<Name />);
    await waitFor(() => expect(pending.length).toBe(1));                     // A's request, held
    const slowA = pending.shift()!;
    auth.user = { id: 'user-b' };
    rerenderWith(<Name />);
    await waitFor(() => expect(pending.length).toBe(1));                     // B's request
    await act(async () => { pending.shift()!.resolve(new Response()); });
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Sam'));
    await act(async () => { slowA.resolve(new Response()); });              // A's late answer: "Max"
    await act(async () => {});
    expect(screen.getByTestId('name').textContent).toBe('Sam');             // never shown for B
  });
});

describe('AssistantNameField', () => {
  function Page() {
    return (<><Name /><AssistantNameField /></>);
  }

  it('saves a name, refetches, and every use of the hook shows it', async () => {
    installFetch('auto');
    renderWith(<Page />);
    fireEvent.change(screen.getByLabelText(/assistant's name/i), { target: { value: 'Max' } });
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    const puts = (fetch as any).mock.calls.filter((c: any[]) => (c[1]?.method || 'GET') === 'PUT');
    expect(puts.length).toBe(1);
    expect(JSON.parse(puts[0][1].body)).toEqual({ name: 'Max' });
  });

  it('fetches the settings again after a save (not only the PUT response)', async () => {
    installFetch('manual');
    renderWith(<Page />);
    await waitFor(() => expect(pending.length).toBe(1));                     // the first GET
    await act(async () => { pending.shift()!.resolve(new Response()); });
    fireEvent.change(screen.getByLabelText(/assistant's name/i), { target: { value: 'Max' } });
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(pending.some((r) => r.method === 'PUT')).toBe(true));
    const put = pending.splice(pending.findIndex((r) => r.method === 'PUT'), 1)[0];
    await act(async () => { put.resolve(new Response()); });
    await waitFor(() => expect(pending.some((r) => r.method === 'GET' && r.url.endsWith('/v1/business/settings')))
      .toBe(true));                                                         // a refetch was issued
    await act(async () => { pending.splice(0).forEach((r) => r.resolve(new Response())); });
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
  });

  it("shows the server's reason when a name is refused, and nothing changes", async () => {
    installFetch('auto');
    server.names['user-a'] = 'Max';
    renderWith(<Page />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    fireEvent.change(screen.getByLabelText(/assistant's name/i), { target: { value: 'Siri' } });
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain("can't be used"));
    expect(screen.getByTestId('name').textContent).toBe('Max');
  });

  it('resets to Aria', async () => {
    installFetch('auto');
    server.names['user-a'] = 'Max';
    renderWith(<Page />);
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    fireEvent.click(screen.getByRole('button', { name: 'Reset to Aria' }));
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Aria'));
    const puts = (fetch as any).mock.calls.filter((c: any[]) => (c[1]?.method || 'GET') === 'PUT');
    expect(JSON.parse(puts[0][1].body)).toEqual({ name: null });
  });

  it('a saved name persists across a reload (a fresh query client)', async () => {
    installFetch('auto');
    const first = renderWith(<Page />);
    fireEvent.change(screen.getByLabelText(/assistant's name/i), { target: { value: 'Max' } });
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    first.unmount();
    renderWith(<Name />);                                                   // new client = page reload
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
  });

  it('is mounted on the real /settings/aria page and works there', async () => {
    installFetch('auto');
    renderWith(<><Name /><AriaAutomationsSettings /></>);
    await screen.findByRole('button', { name: 'Save rules' });             // the page loaded normally
    expect(screen.queryByText(/could not be loaded/i)).toBeNull();
    const field = screen.getByLabelText(/assistant's name/i);
    fireEvent.change(field, { target: { value: 'Max' } });
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));       // the name's Save, not "Save rules"
    await waitFor(() => expect(screen.getByTestId('name').textContent).toBe('Max'));
    const puts = (fetch as any).mock.calls.filter((c: any[]) => (c[1]?.method || 'GET') === 'PUT');
    expect(puts.map((c: any[]) => c[0])).toEqual([expect.stringMatching(/\/v1\/business\/assistant-name$/)]);
    expect(screen.getByRole('button', { name: 'Reset to Aria' })).toBeTruthy();
  });

  it('tells the owner where the new name does not reach yet (2b)', () => {
    installFetch('auto');
    renderWith(<AssistantNameField />);
    expect(screen.getByText(/Emails, calls, WhatsApp and board meetings will use the new name in a later update/))
      .toBeTruthy();
  });
});
