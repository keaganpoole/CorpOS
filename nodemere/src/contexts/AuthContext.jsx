// src/contexts/AuthContext.jsx — Sonar Auth (simplified, no Nodemere backend)

import React, { createContext, useState, useEffect, useContext, useCallback, useRef } from 'react';
import { supabase, setWorkforceContext } from '../supabaseClient';
import { needsMfa } from '../lib/workforceSecurity';
import { resetVisitorIdentity, updateVisitorAuth } from '../lib/visitorTracking.js';

const AuthContext = createContext(null);
const REQUEST_TIMEOUT_MS = 12000;

const withTimeout = (promise, label, timeoutMs = REQUEST_TIMEOUT_MS) => {
    let timer = null;
    const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(`${label} timed out after ${timeoutMs}ms`)), timeoutMs);
    });
    return Promise.race([promise, timeout]).finally(() => {
        if (timer) clearTimeout(timer);
    });
};

export const AuthProvider = ({ children }) => {
    const [session, setSession] = useState(null);
    const [profile, setProfile] = useState(null);
    const [isSessionLoading, setIsSessionLoading] = useState(true);
    const [isProfileLoaded, setIsProfileLoaded] = useState(false);
    const [isAppLoading, setIsAppLoading] = useState(false);
    const currentUserIdRef = useRef(null);
    const workforceRefreshRevisionRef = useRef(0);
    const [workforce, setWorkforce] = useState(null);
    const refreshWorkforce = useCallback(async () => {
        const refreshRevision = workforceRefreshRevisionRef.current + 1;
        workforceRefreshRevisionRef.current = refreshRevision;
        const { data } = await withTimeout(supabase.auth.getSession(), 'Supabase session');
        const active = data.session;
        if (!active) { setWorkforce(null); setWorkforceContext(null); return null; }
        try {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
            const [response, assurance] = await Promise.all([
                fetch(`${import.meta.env.VITE_API_URL || window.sonar?.apiUrl || ''}/api/workforce/session`, {
                    headers: { Authorization: `Bearer ${active.access_token}` },
                    signal: controller.signal,
                }).finally(() => clearTimeout(timeout)),
                withTimeout(supabase.auth.mfa.getAuthenticatorAssuranceLevel(), 'MFA assurance'),
            ]);
            if (!response.ok) throw new Error('Workforce access is unavailable. Check that the backend and security migrations are ready.');
            const body = await response.json();
            if (assurance.error) throw new Error('Could not verify authentication assurance. Please sign in again.');
            const value = { tenant: body.tenant, policy_requires_mfa: body.policy_requires_mfa, wasTeamMember: body.was_team_member, needsMfa: needsMfa(assurance.data, body.tenant) };
            if (currentUserIdRef.current !== active.user.id || workforceRefreshRevisionRef.current !== refreshRevision) return null;
            setWorkforceContext(body.tenant); setWorkforce(value); return value;
        } catch (error) {
            if (currentUserIdRef.current === active.user.id && workforceRefreshRevisionRef.current === refreshRevision) {
                const requestWasAborted = error?.name === 'AbortError' || /signal is aborted|operation was aborted/i.test(String(error?.message || ''));
                setWorkforce((current) => {
                    if (current?.tenant && !current.error) return current;
                    return {
                        error: requestWasAborted
                            ? 'Workforce access is taking longer than expected. Please retry.'
                            : (error?.message || 'Workforce access is temporarily unavailable.'),
                    };
                });
            }
            return null;
        }
    }, []);

    useEffect(() => {
        if (session?.access_token) refreshWorkforce();
        else { setWorkforce(null); setWorkforceContext(null); }
    }, [session?.access_token, refreshWorkforce]);
    useEffect(() => {
        if (session?.access_token && document.cookie.split('; ').includes('nodemere_referral_present=1')) {
            fetch('/api/partner-attribution/capture', {
                method: 'POST',
                headers: { Authorization: `Bearer ${session.access_token}` },
            }).catch(() => {});
        }
    }, [session?.access_token]);
    useEffect(() => {
        if (!session?.user) return undefined;
        const timer = setInterval(refreshWorkforce, 60000);
        window.addEventListener('focus', refreshWorkforce);
        return () => { clearInterval(timer); window.removeEventListener('focus', refreshWorkforce); };
    }, [session?.user?.id, refreshWorkforce]);

    useEffect(() => {
        if (!session?.user || !workforce?.tenant?.is_demo) return undefined;
        let cancelled = false;
        const heartbeat = async () => {
            if (cancelled || document.hidden) return;
            try {
                const { api } = await import('../sonar/lib/api');
                if (!cancelled) await api.demoTeamPresence();
            } catch { /* Session access remains enforced by the backend. */ }
        };
        void heartbeat();
        const timer = setInterval(heartbeat, 30000);
        document.addEventListener('visibilitychange', heartbeat);
        return () => { cancelled = true; clearInterval(timer); document.removeEventListener('visibilitychange', heartbeat); };
    }, [session?.user?.id, workforce?.tenant?.is_demo]);

    const ensureProfile = useCallback(async (user) => {
        const { data: existingProfile, error } = await supabase
            .from('users')
            .select('*')
            .eq('id', user.id)
            .maybeSingle();

        if (!error && existingProfile) {
            return existingProfile;
        }

        const fallbackProfile = {
            id: user.id,
            email: user.email,
            full_name: user.user_metadata?.full_name || user.user_metadata?.name || null,
            phone: user.user_metadata?.phone || null,
            onboarded: false,
        };

        return fallbackProfile;
    }, []);

    useEffect(() => {
        currentUserIdRef.current = session?.user?.id ?? null;
    }, [session?.user?.id]);

    useEffect(() => {
        let isMounted = true;
        let visitorAuthRevision = 0;

        supabase.auth.getSession().then(({ data }) => {
            if (!isMounted) return;
            const nextSession = data.session ?? null;
            if (visitorAuthRevision === 0) updateVisitorAuth(nextSession);
            setSession(nextSession);
            setIsProfileLoaded(!nextSession?.user);
            setIsSessionLoading(false);
        }).catch(() => {
            if (isMounted) {
                if (visitorAuthRevision === 0) updateVisitorAuth(null);
                setSession(null);
                setProfile(null);
                setIsProfileLoaded(true);
                setIsSessionLoading(false);
            }
        });

        const { data: { subscription } } = supabase.auth.onAuthStateChange(
            (event, nextSession) => {
                if (event === 'SIGNED_IN') {
                    try { sessionStorage.setItem('nodemere:demo-welcome-pending', 'true'); } catch { /* Storage is optional. */ }
                }
                visitorAuthRevision += 1;
                updateVisitorAuth(nextSession ?? null);
                const nextUserId = nextSession?.user?.id ?? null;
                const isSameUser = Boolean(nextUserId && nextUserId === currentUserIdRef.current);

                setSession(nextSession ?? null);

                if (!nextUserId) {
                    setWorkforce(null);
                    setWorkforceContext(null);
                    supabase.removeAllChannels();
                    setProfile(null);
                    setIsProfileLoaded(true);
                    return;
                }

                if (!isSameUser) {
                    setIsProfileLoaded(false);
                }
            }
        );

        return () => {
            isMounted = false;
            subscription.unsubscribe();
        };
    }, []);

    useEffect(() => {
        if (isSessionLoading) return undefined;

        if (!session?.user) {
            setProfile(null);
            setIsProfileLoaded(true);
            return undefined;
        }

        let isCancelled = false;
        setIsProfileLoaded(false);

        withTimeout(ensureProfile(session.user), 'Profile load')
            .then((data) => {
                if (!isCancelled) setProfile(data || null);
            })
            .catch((error) => {
                console.error("AuthContext.jsx:event_136");
                if (!isCancelled) {
                    setProfile({
                        id: session.user.id,
                        email: session.user.email,
                        full_name: session.user.user_metadata?.full_name || session.user.user_metadata?.name || null,
                        phone: session.user.user_metadata?.phone || null,
                        onboarded: true,
                    });
                }
            })
            .finally(() => {
                if (!isCancelled) setIsProfileLoaded(true);
            });

        return () => {
            isCancelled = true;
        };
    }, [ensureProfile, isSessionLoading, session?.user?.id]);

    const isLoading = isSessionLoading || Boolean(session?.user && !isProfileLoaded);

    const value = {
        session,
        workforce,
        refreshWorkforce,
        profile,
        isLoading,
        isAppLoading,
        setIsAppLoading,
        refreshProfile: async () => {
            if (!session?.user) return null;
            const { data } = await supabase
                .from('users')
                .select('*')
                .eq('id', session.user.id)
                .maybeSingle();
            const nextProfile = data || {
                id: session.user.id,
                email: session.user.email,
                full_name: session.user.user_metadata?.full_name || session.user.user_metadata?.name || null,
                phone: session.user.user_metadata?.phone || null,
                onboarded: true,
            };
            setProfile(nextProfile);
            setIsProfileLoaded(true);
            return nextProfile;
        },
        login: async (email, password) => {
            const { error } = await supabase.auth.signInWithPassword({ email, password });
            if (error) throw error;
        },
        logout: async () => {
            resetVisitorIdentity();
            setWorkforce(null);
            setWorkforceContext(null);
            setProfile(null);
            await supabase.removeAllChannels();
            await supabase.auth.signOut();
        },
    };

    return (
        <AuthContext.Provider value={value}>
            {children}
        </AuthContext.Provider>
    );
};

export const useAuth = () => useContext(AuthContext);
