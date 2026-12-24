import { useCallback } from 'react';
import { useAuth } from '../../contexts/AuthContext';

export const DEMO_RESTRICTION_MESSAGE = 'Unavailable in demo';
export const DEMO_RESTRICTION_EVENT = 'nodemere:demo-restricted';

export function useDemoRestriction() {
  const workforce = useAuth()?.workforce;
  const tenant = workforce?.tenant;
  const isDemoRep = tenant?.is_demo === true && tenant.role !== 'OWNER';

  return useCallback(() => {
    if (!isDemoRep) return false;
    window.dispatchEvent(new CustomEvent(DEMO_RESTRICTION_EVENT));
    return true;
  }, [isDemoRep]);
}
