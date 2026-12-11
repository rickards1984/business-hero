import { useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from '@/lib/queryClient';
import { supabase } from '@/lib/supabase';
import { useAuth } from '@/contexts/AuthContext';
import { useClockTick, withheld } from '@/lib/outreachWithhold';

export type OutreachRecord = Record<string, any>;
export interface OutreachResult { item?: OutreachRecord | null; items?: OutreachRecord[]; total?: number; data_quality?: string; message?: string; totals?: Record<string, number>; sources?: Record<string, string>; as_of?: string; erasure_escalations?: Record<string, number> }
const LIVE = { staleTime: 30000, refetchOnMount: 'always' as const, refetchOnWindowFocus: true, retry: false };
// OUT-13 core: refreshed every 5 minutes, and withheld by the browser's clock
// at each contact's deadline (the select runs on every render).
export const OUTREACH_REFRESH_MS = 5 * 60 * 1000;
function hideByClock(data: OutreachResult, now: number): OutreachResult {
  // A response that is itself one person's record (the Coming up detail) carries its own deadline.
  return { ...withheld(data as any, now), item: data.item ? withheld(data.item, now) : data.item, items: data.items?.map((i) => withheld(i, now)) };
}
export function useOutreachData(businessId: string | undefined, path: string, enabled = true) {
  // A new select each tick: TanStack re-runs it, so the clock alone hides.
  const tick = useClockTick();
  const select = useCallback((data: OutreachResult) => hideByClock(data, tick), [tick]);
  return useQuery<OutreachResult>({ queryKey: ['outreach', businessId, path], enabled: !!businessId && enabled,
    queryFn: async () => (await apiRequest('GET', `/v1/outreach/${path}`)).json(), ...LIVE,
    refetchInterval: OUTREACH_REFRESH_MS, select });
}
export function useOutreachSummary(businessId?: string) { return useOutreachData(businessId, 'summary'); }
export function useOutreachOwner(businessId?: string) {
  const { user } = useAuth();
  return useQuery({ queryKey: ['outreach-owner', businessId, user?.id], enabled: !!businessId && !!user,
    queryFn: async () => {
      const { data, error } = await supabase.from('business_members').select('role,is_active').eq('business_id', businessId!).eq('user_id', user!.id);
      if (error) throw error;
      return data?.some(m => m.role === 'owner' && m.is_active === true) ?? false;
    }, ...LIVE });
}
export function useRefreshOutreach(businessId: string) {
  const client = useQueryClient();
  return () => { client.invalidateQueries({ queryKey: ['outreach', businessId] }); client.invalidateQueries({ queryKey: ['aria-actions', businessId] }); };
}
export { outreachError, serverReason } from '@/lib/outreachErrors';
