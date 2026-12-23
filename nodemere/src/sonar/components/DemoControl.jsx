import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Bell, Check, LockKeyhole, RefreshCw, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';

const DemoContext = createContext(null);
const card = 'settings-compact-card rounded-[24px] border border-white/[0.06] bg-zinc-950/50 p-5';
const button = 'inline-flex shrink-0 items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-[10px] font-black uppercase tracking-widest text-zinc-200 transition hover:bg-white/[0.06] active:scale-95 disabled:opacity-50';
const primary = button + ' border-cyan-300/20 bg-cyan-300/10 text-cyan-200 hover:bg-cyan-300/15';
const muted = 'text-[12px] leading-5 text-zinc-400';
const label = 'text-[10px] font-black uppercase tracking-widest text-zinc-500';
const states = { active: 'Active demo', ready: 'Ready for Preparation', preparing: 'Preparing', failed: 'Reset failed' };
const time = stamp => new Date(stamp).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });

function useDemo(locker = false) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const refresh = useCallback(async () => {
    const id = ++sequence.current;
    try {
      const next = await api.demoStatus(locker);
      if (sequence.current === id) {
        setData(next);
        setError('');
      }
    } catch (e) {
      if (sequence.current === id) {
        setData(null);
        setError(e.status === 403 ? 'Locker access required.' : 'Could not check demo access.');
      }
    }
  }, [locker]);
  useEffect(() => {
    refresh();
    return () => { sequence.current++; };
  }, [refresh]);
  useEffect(() => {
    if (!data?.role || busy) return;
    const poll = () => { if (!document.hidden) refresh(); };
    const interval = window.setInterval(poll, 20000);
    window.addEventListener('focus', poll);
    return () => { window.clearInterval(interval); window.removeEventListener('focus', poll); };
  }, [refresh, data?.role, busy]);

  const submit = async (action, details = {}) => {
    if (busy || !data?.business) return;
    setBusy(true);
    setError('');
    sequence.current++;
    try {
      await api.demoControl({ generation: data.business.demo_generation, action, ...details });
      await refresh();
      return true;
    } catch (e) {
      await refresh();
      setError(e.message || 'Could not complete that action. Check the current status.');
      return false;
    } finally {
      setBusy(false);
    }
  };
  const latest = data?.history?.[0];
  return { data, error, busy, refresh, submit, latest, pending: latest?.outcome === 'pending' };
}

export function DemoProvider({ children }) {
  return <DemoContext.Provider value={useDemo()}>{children}</DemoContext.Provider>;
}

export function DemoNotification() {
  const state = useContext(DemoContext);
  if (state?.data?.role !== 'owner' || !state.pending) return null;
  return (
    <Link to="/locker" className="flex items-center justify-center gap-2 border-b border-cyan-300/10 bg-cyan-300/[0.06] px-4 py-3 text-[12px] text-cyan-200 hover:bg-cyan-300/10">
      <Bell size={14} /><span role="status" className="truncate">Reset requested for {state.data.business.name}</span>
      <span className="shrink-0 font-semibold">Open Locker →</span>
    </Link>
  );
}

export function DemoLifecycle({ children }) {
  const state = useContext(DemoContext);
  if (!state) return children;
  const { data, busy, error, submit, pending, refresh, latest } = state;
  if (!data) return error ? <button type="button" className={button} onClick={refresh}>Retry account controls</button> : null;
  if (data.role === 'owner' || data.role === 'viewer') return <>
    <section className={card}>
      <div className="settings-compact-header flex flex-wrap items-center justify-between gap-4">
        <div>
          <h4 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-100"><LockKeyhole size={15} />Locker</h4>
          <p className={'mt-2 ' + muted}>{pending ? 'Demo reset requested.' : 'View the shared demo and reset history.'}</p>
        </div>
        <Link className={button} to="/locker">Open Locker</Link>
      </div>
    </section>
    {children}
  </>;
  if (data.role !== 'rep') return children;
  return (
    <section className={card}>
      <div className="settings-compact-header flex flex-wrap items-center justify-between gap-4">
        <div>
          <h4 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-100"><RefreshCw size={15} />Shared demo</h4>
          <p role="status" className={'mt-2 ' + muted}>{pending ? 'Waiting for owner approval in Locker.' :
            latest?.outcome === 'denied' ? 'Reset declined. The current demo is unchanged.' :
            states[data.business?.demo_state] || 'Request owner approval to clear this demo.'}</p>
        </div>
        <button type="button" className={primary} disabled={busy || pending || !data.business} onClick={() => submit('request')}>
          {pending ? 'Request pending' : busy ? 'Requesting…' : 'Request Demo Reset'}
        </button>
      </div>
      {error && <p className="mt-2 text-xs text-rose-300" role="alert">{error}</p>}
    </section>
  );
}

function Workspace({ state }) {
  const { data, busy, submit, pending, latest } = state;
  const { business, role, viewers } = data;
  const [confirm, setConfirm] = useState(false);
  const [viewer, setViewer] = useState('');
  if (!business) return <section className={card}>
    <h2 className="mb-2 text-sm font-semibold">No demo account connected</h2>
    <p className={muted}>Reset controls will appear when a separate demo account is assigned.</p>
  </section>;
  const owner = role === 'owner';
  const decide = async action => {
    setConfirm(false);
    await submit(action, pending ? { ticket: latest.id } : {});
  };
  return <>
    <section className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className={label}>Shared demo</p>
          <h2 className="mt-1 break-words text-lg font-semibold">{business.name}</h2>
        </div>
        <span className="rounded-full border border-white/10 px-3 py-1.5 text-[11px] text-zinc-300">{states[business.demo_state]}</span>
      </div>
      {owner && <div className={'mt-3 flex flex-wrap gap-x-5 ' + muted}>
        <span>Demo Line · {data.line_configured ? 'Configured' : 'Blocked'}</span>
        <span>Demo Email · {data.email_configured ? 'Configured' : 'Blocked'}</span>
      </div>}
      {pending && <p role="status" className="mt-4 flex items-center gap-2 text-[13px] text-cyan-200"><Bell size={15} />Reset requested {time(latest.requested_at)}</p>}
      {owner && <div className="mt-5 border-t border-white/[0.06] pt-4">
        {confirm && <p role="alert" className="mb-4 text-[13px] leading-5 text-amber-200">Clear {business.name} now? Unsaved demo records will be lost. Snapshot saving is unavailable. End any presentation and active calls first.</p>}
        <div className="flex flex-wrap gap-2">
          {confirm ? <>
            <button className={button} disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
            <button className={primary} disabled={busy} onClick={() => decide(pending ? 'approve' : 'reset')}>Confirm reset</button>
          </> : <>
            <button className={primary} disabled={busy} onClick={() => setConfirm(true)}><RefreshCw size={13} />{busy ? 'Updating…' : pending ? 'Approve' : 'Reset Demo'}</button>
            {pending && <button className={button} disabled={busy} onClick={() => decide('deny')}>Deny</button>}
          </>}
        </div>
      </div>}
    </section>
    <section className={card}>
      <h2 className="text-sm font-semibold">Reset history</h2>
      {!latest && <p className={'mt-3 ' + muted}>No reset requests yet.</p>}
      {data.history.map(row => <div key={row.id} className="mt-3 flex flex-wrap items-start justify-between gap-2 border-t border-white/[0.05] pt-3">
        <div className="min-w-0">
          <p className={muted}>{time(row.requested_at)}</p>
          <p className="break-all text-[11px] text-zinc-500">Requested by {row.requested_by}</p>
          {row.decided_at && <p className="text-[11px] text-zinc-500">Owner decision · {time(row.decided_at)}</p>}
        </div>
        <span className={'flex items-center gap-1 text-xs capitalize ' + (row.outcome === 'failed' ? 'text-rose-300' : 'text-zinc-300')}>
          {row.outcome === 'completed' && <Check size={12} />}{row.outcome} {row.error_code}
        </span>
      </div>)}
    </section>
    {owner && <section className={card}>
      <h2 className="flex items-center gap-2 text-sm font-semibold"><ShieldCheck size={15} />Locker access</h2>
      <p className={'my-2 ' + muted}>Viewers can see the demo and reset history. Only you can reset it.</p>
      <form className="flex flex-wrap gap-2" onSubmit={async e => {
        e.preventDefault();
        if (await submit('grant', { viewer: viewer.trim() })) setViewer('');
      }}>
        <input aria-label="Viewer account ID" placeholder="Nodemere user ID" className="min-w-0 flex-1 rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-xs outline-none focus:border-cyan-300/40" required pattern="[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}" value={viewer} onChange={e => setViewer(e.target.value)} />
        <button className={button} disabled={busy}>Add viewer</button>
      </form>
      {viewers.map(id => <div key={id} className="mt-3 flex items-center justify-between gap-3">
        <span className="break-all text-xs text-zinc-300">{id}</span>
        <button className={button} disabled={busy} onClick={() => submit('revoke', { viewer: id })}>Revoke</button>
      </div>)}
    </section>}
  </>;
}

export function Locker() {
  const state = useDemo(true);
  const { data, error, refresh, busy, latest } = state;
  return <main className="sonar-dashboard-shell min-h-screen bg-[#020202] px-5 py-8 font-sans text-zinc-100 sm:py-14">
    <div className="mx-auto max-w-2xl space-y-4">
      <Link to="/dashboard" className="inline-flex items-center gap-2 text-xs text-zinc-400 hover:text-white"><ArrowLeft size={14} />Dashboard</Link>
      <header className="flex items-center justify-between gap-3 pb-2">
        <h1 className="flex items-center gap-3 text-2xl font-semibold tracking-tight"><LockKeyhole size={21} />Locker</h1>
        <button className={button} disabled={busy} onClick={refresh}>Refresh</button>
      </header>
      {error && <p role="alert" className="text-[13px] text-rose-300">{error}</p>}
      {data ? <Workspace state={state} key={[data.business?.demo_generation, latest?.id, latest?.outcome].join('-')} /> :
        !error && <p className={muted}>Checking access…</p>}
    </div>
  </main>;
}
