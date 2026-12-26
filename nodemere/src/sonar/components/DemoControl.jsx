import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Bell, Check, Eye, EyeOff, LockKeyhole, RefreshCw, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import DemoTeam from './DemoTeam';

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
  const [snapshots, setSnapshots] = useState(null);
  const [snapshotError, setSnapshotError] = useState('');
  const sequence = useRef(0);
  const refresh = useCallback(async () => {
    const id = ++sequence.current;
    try {
      const next = await api.demoStatus(locker);
      if (sequence.current === id) {
        setData(next);
        setError('');
      }
      if (locker && next?.role && next?.business) {
        try {
          const saved = await api.demoSnapshots();
          if (sequence.current === id) {
            setSnapshots(saved);
            setSnapshotError('');
          }
        } catch {
          if (sequence.current === id) {
            setSnapshots(null);
            setSnapshotError('Could not check saved demos. Refresh Locker.');
          }
        }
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
  const snapshotAction = async (action, details = {}) => {
    if (busy || !data?.business) return null;
    setBusy(true);
    setError('');
    sequence.current++;
    try {
      const result = await api.demoSnapshotAction({ generation: data.business.demo_generation, action, ...details });
      if (!['reveal', 'delete_preview'].includes(action)) await refresh();
      return result;
    } catch (e) {
      await refresh();
      setError(e.message || 'Could not complete this Locker action.');
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { data, error, busy, refresh, submit, latest, snapshots, snapshotError, snapshotAction, pending: latest?.outcome === 'pending' };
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

function ProspectForm({ enroll = false }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    const email = event.currentTarget.elements.email.value.trim();
    setBusy(true);
    setMessage('');
    try {
      const result = await (enroll ? api.enrollDemo(email) : api.inviteDemoOwner(email));
      setMessage(enroll ? `Workspace ${result.business_id} created. Sign in as ${email} to prepare it.` :
        `Invitation sent to ${email}. It expires in 24 hours.`);
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <form className={card} onSubmit={submit}>
    <h2 className="text-sm font-semibold">{enroll ? 'New prospect demo' : 'Transfer ownership'}</h2>
    <p className={muted}>{enroll ? 'Use a new login confirmed in Supabase.' :
      'Acceptance gives the customer this workspace and ends your access. All records stay in demo mode.'}</p>
    <div className="mt-3 flex flex-wrap items-center gap-2">
      <input type="email" name="email" required aria-label={enroll ? 'Demo login email' : 'Customer email'}
        placeholder={enroll ? 'Demo login email' : 'Customer email'}
        className={'min-w-0 flex-1 rounded-xl border border-white/10 bg-black px-3 py-2 text-sm' + (enroll ? '' : ' placeholder:text-zinc-700')} />
      <button className={enroll ? primary : 'settings-neutral-button inline-flex shrink-0 items-center rounded-xl px-4 py-2 text-[10px] font-black uppercase tracking-widest transition-all active:scale-95 disabled:cursor-wait disabled:opacity-50'} disabled={busy}>{enroll ? 'Create demo' : 'Send invitation'}</button>
    </div>
    {message && <p role="status" className={'mt-2 ' + muted}>{message}</p>}
  </form>;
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
        {data.in_demo && data.business?.demo_state === 'active' && <Link className={button} to="/demo-report">Preparation report</Link>}
      </div>
    </section>
    {!data.in_demo && children}
  </>;
  if (data.role !== 'rep') return children;
  if (data.business?.prospect_demo) return data.can_transfer && data.business.demo_state === 'active'
    ? <ProspectForm /> : <p className={muted}>{states[data.business.demo_state]}</p>;
  return (
    <section className={card}>
      <div className="settings-compact-header flex flex-wrap items-center justify-between gap-4">
        <div>
          <h4 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-100"><RefreshCw size={15} />Shared demo</h4>
          <p role="status" className={'mt-2 ' + muted}>{pending ? 'Waiting for owner approval in Locker.' :
            latest?.outcome === 'denied' ? 'Reset declined. The current demo is unchanged.' :
            data.cleanup_pending ? 'Finishing reset. Wait for Locker cleanup.' :
            states[data.business?.demo_state] || 'Request owner approval to clear this demo.'}</p>
        </div>
        <button type="button" className={primary} disabled={busy || pending || !data.business} onClick={() => submit('request')}>
          {pending ? 'Request pending' : busy ? 'Requesting…' : 'Request Demo Reset'}
        </button>
        {data.business?.demo_state === 'active' && <Link className={button} to="/demo-report">Preparation report</Link>}
      </div>
      {error && <p className="mt-2 text-xs text-rose-300" role="alert">{error}</p>}
    </section>
  );
}

function Workspace({ state }) {
  const { data, busy, submit, pending, latest, snapshots, snapshotError, snapshotAction } = state;
  const { business, role, viewers } = data;
  const [confirm, setConfirm] = useState(false);
  const [viewer, setViewer] = useState('');
  const [creating, setCreating] = useState(false);
  const [creationError, setCreationError] = useState('');
  if (!business) return <section className={card}>
    <h2 className="mb-2 text-sm font-semibold">No demo account connected</h2>
    <p className={muted}>Create a dedicated demo workspace to invite representatives.</p>
    {role === 'owner' && <button className={primary + ' mt-3'} disabled={creating} onClick={async()=>{
      setCreating(true);setCreationError('');
      try {await api.demoTeamCreateWorkspace();await state.refresh();}
      catch(e){setCreationError(e.message);}finally{setCreating(false);}
    }}>{creating?'Creating…':'Create demo workspace'}</button>}
    {creationError && <p role="alert" className="mt-2 text-xs text-rose-300">{creationError}</p>}
  </section>;
  const owner = role === 'owner';
  const active = snapshots?.active;
  const activeItem = snapshots?.items?.find(item => item.id === active?.id);
  const canSave = owner && active?.can_save;
  const canRestore = owner && business.demo_state === 'ready' && !pending && snapshots?.cleanup?.length === 0;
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
        <span className="rounded-full border border-white/10 px-3 py-1.5 text-[11px] text-zinc-300">{data.cleanup_pending ? 'Finishing reset' : states[business.demo_state]}</span>
      </div>
      {owner && <div className={'mt-3 flex flex-wrap gap-x-5 ' + muted}>
        <span>Demo Line · {data.line_configured ? 'Configured' : 'Blocked'}</span>
        <span>Demo Email · {data.email_configured ? 'Configured' : 'Blocked'}</span>
      </div>}
      {pending && <p role="status" className="mt-4 flex items-center gap-2 text-[13px] text-cyan-200"><Bell size={15} />Reset requested {time(latest.requested_at)}</p>}
      {snapshotError && <p className="mt-3 text-xs text-rose-300" role="alert">{snapshotError}</p>}
      {['active', 'failed'].includes(business.demo_state) && active && <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-4">
        <div>
          <p className={'text-xs font-semibold ' + (active.state === 'Saved' ? 'text-emerald-300' : active.state === 'Save Failed' ? 'text-rose-300' : 'text-amber-200')}>{active.state}</p>
          {activeItem?.saved_at && <p className={muted}>Last saved {time(activeItem.saved_at)}</p>}
          {active.error && <p role="alert" className="mt-1 text-xs text-rose-300">{active.error}</p>}
          {!active.can_save && <p className={muted}>Complete preparation and both receptionist hires first.</p>}
        </div>
        {canSave && <button className={primary} disabled={busy || active.state === 'Saved'} onClick={() => snapshotAction('save')}>
          <Save size={13}/>{active.id ? 'Save Changes' : 'Save'}
        </button>}
      </div>}
      {owner && <div className="mt-5 border-t border-white/[0.06] pt-4">
        {confirm && <p role="alert" className="mb-4 text-[13px] leading-5 text-amber-200">
          Clear {business.name} now? {active?.state === 'Saved' ? 'The saved version will be retained. Presentation activity will be cleared.' : 'Unsaved work will be cleared unless you save first.'} End any presentation and active calls first.
        </p>}
        <div className="flex flex-wrap gap-2">
          {confirm ? <>
            <button className={button} disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
            {canSave && active.state !== 'Saved' && <button className={primary} disabled={busy} onClick={async () => {
              const result = await snapshotAction('save_reset', { confirm: true, ...(pending ? { ticket: latest.id } : {}) });
              if (result) setConfirm(false);
            }}>Save &amp; Reset</button>}
            <button className={button} disabled={busy || !snapshots} onClick={() => decide(pending ? 'approve' : 'reset')}>{active?.state === 'Saved' ? 'Confirm reset' : 'Reset without saving'}</button>
          </> : <>
            <button className={primary} disabled={busy} onClick={() => setConfirm(true)}><RefreshCw size={13} />{busy ? 'Updating…' : pending ? 'Approve' : 'Reset Demo'}</button>
            {pending && <button className={button} disabled={busy} onClick={() => decide('deny')}>Deny</button>}
          </>}
        </div>
      </div>}
    </section>
    {!!snapshots?.cleanup?.length && <section className={card}>
      <h2 className="text-sm font-semibold">Finishing reset</h2>
      <p className={'mt-2 ' + muted}>Prior prospect knowledge and activity files must be cleared before preparation can continue.</p>
      {snapshots.cleanup.map(row => <div key={row.generation} className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.05] pt-3">
        <p role="status" className={row.error ? 'text-xs text-rose-300' : muted}>{row.error || (row.busy ? 'Cleanup in progress…' : 'Cleanup pending')}</p>
        {owner && !row.busy && <button className={button} disabled={busy} onClick={() => snapshotAction('cleanup')}>Retry cleanup</button>}
      </div>)}
    </section>}
    {snapshots && <section className={card}>
      <div className="flex items-center justify-between gap-3"><h2 className="text-sm font-semibold">Saved businesses</h2><span className={label}>{snapshots.items.length}</span></div>
      {!snapshots.items.length && <p className={'mt-3 ' + muted}>No saved demos yet.</p>}
      {snapshots.items.map(item => <SavedBusiness key={item.id} item={item} owner={owner} busy={busy} saved={active?.state === 'Saved'}
        active={active?.id === item.id} canRestore={canRestore} action={snapshotAction} ticket={pending ? latest.id : null}/>)}
    </section>}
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
    {owner && <section className={card}><DemoTeam /></section>}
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

function SavedBusiness({ item, active, owner, busy, canRestore, action, ticket, saved }) {
  const [code, setCode] = useState('');
  const [confirmation, setConfirmation] = useState(null);
  const [deletePlan, setDeletePlan] = useState(null);
  const details = { snapshot_id: item.id, version: item.version };
  const available = item.deletion_state === 'available' && !!item.saved_at;
  const toggleCode = async () => {
    if (code) setCode('');
    else {
      const result = await action('reveal', details);
      if (result?.code) setCode(result.code);
    }
  };
  return <article className="mt-4 border-t border-white/[0.06] pt-4">
    <div className="flex items-start gap-3">
      {item.logo ? <img src={item.logo} alt="" className="size-10 shrink-0 rounded-xl border border-white/10 object-cover" /> :
        <div aria-hidden="true" className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.03] text-sm font-semibold text-zinc-300">{item.name?.slice(0, 1)}</div>}
      <div className="min-w-0 flex-1">
        <h3 className="break-words text-[14px] font-semibold">{item.name} {active && <span className="ml-1 text-[10px] text-cyan-200">Active</span>}</h3>
        <p className="break-all text-[11px] text-zinc-500">Demo ID · {item.id}</p>
        <p className={muted}>{item.saved_at ? `Saved ${time(item.saved_at)} · Version ${item.version}` : 'Discarded preparation · no saved version'}</p>
      </div>
    </div>
    <dl className="mt-3 grid grid-cols-1 gap-y-1 text-[11px] text-zinc-400 sm:grid-cols-2 sm:gap-x-2">
      <div>Created · {time(item.created_at)}</div>
      <div>Last presentation · {item.presented_at ? time(item.presented_at) : 'None recorded'}</div>
      <div>Assets · {item.assets}{item.assets_checked_at ? ` · ${time(item.assets_checked_at)}` : ''}</div>
      <div>Review · {item.approval_state === 'approved' ? 'Approved' : 'Draft'}</div>
      <div>Report · {item.report_id ? <Link className="text-cyan-200 underline underline-offset-2" to={`/locker/report/${item.report_id}?version=${item.version}`}>View report</Link> : 'Pending save'}</div>
    </dl>
    {available && <div className="mt-4 flex items-center gap-2 text-xs text-zinc-400">
      <span>Import code</span><span aria-label={code ? 'Revealed code' : 'Concealed import code'} className="font-mono tracking-widest text-zinc-200">{code || '••••••••'}</span>
      {owner && <button type="button" className="rounded-lg p-1.5 hover:bg-white/[0.06]" disabled={busy} aria-label={code ? 'Hide import code' : 'Reveal import code'} onClick={toggleCode}>{code ? <EyeOff size={14}/> : <Eye size={14}/>}</button>}
    </div>}
    {item.error && <p role="alert" className="mt-3 text-xs text-rose-300">{item.error}</p>}
    {owner && <div className="mt-3 flex flex-wrap gap-2">
      {confirmation ? <>
        <p role="alert" className="w-full text-xs leading-5 text-amber-200">{confirmation === 'delete' ? `Permanently delete ${item.name}? Saved data and exclusively owned assets will be removed. ${active ? 'The current demo, including unsaved changes, will also be reset. End all calls before continuing.' : deletePlan && Object.keys(deletePlan).some(k => k.startsWith('keep_') && deletePlan[k]) ? 'Shared assets will be retained.' : 'Shared resources are protected.'}` : `Restore the saved version of ${item.name} into the cleared demo account?`}</p>
        {confirmation === 'delete' && deletePlan && !active && <div className="w-full grid grid-cols-1 gap-1 text-xs text-zinc-400 sm:grid-cols-2">{[
          ['Custom receptionist','record'], ['Custom voice','voice'], ['Portrait','portrait'], ['Voice preview','preview'], ['Logo','logo'],
        ].map(([name, key]) => <div key={key}>{name} · {deletePlan[`keep_${key}`] ? 'Retain' : 'Remove if owned'}</div>)}</div>}
        <button className={button} disabled={busy} onClick={() => setConfirmation(null)}>Cancel</button>
        <button className={primary} disabled={busy || (confirmation === 'restore' && !canRestore)} onClick={async () => {
          if (await action(confirmation, { ...details, confirm: true, ...(confirmation === 'delete' && active && ticket ? {ticket} : {}) })) {setConfirmation(null);setCode('');}
        }}>{confirmation === 'delete' ? 'Delete Demo' : 'Confirm restore'}</button>
      </> : <>
        {available && <button className={button} disabled={busy || !canRestore} onClick={() => setConfirmation('restore')}>Restore</button>}
        {available && <button className={button} disabled={busy} onClick={() => action('verify_assets', details)}>Check assets</button>}
        {active && available && <button className={button} disabled={busy || !saved || item.approval_state !== 'approved'} onClick={() => action('presented', { ...details, confirm: true })}>Mark presented</button>}
        <button className={button} disabled={busy || item.busy} onClick={async () => {
          const plan=await action('delete_preview',details);
          if (plan) {setDeletePlan(plan);setConfirmation('delete');}
        }}><Trash2 size={13}/>{item.busy ? 'Deleting…' : item.deletion_state === 'failed' || item.deletion_state === 'deleting' ? 'Retry deletion' : 'Delete Demo'}</button>
        {!active && available && !canRestore && <p className="w-full text-[11px] text-zinc-500">Reset the shared demo before restoring.</p>}
      </>}
    </div>}
  </article>;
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
      {data?.role === 'owner' && (data.prospects_enabled
        ? <ProspectForm enroll />
        : <p className={muted}>New prospect demos require the workspace transfer update on this database.</p>)}
      {data ? <Workspace state={state} key={[data.business?.demo_generation, latest?.id, latest?.outcome].join('-')} /> :
        !error && <p className={muted}>Checking access…</p>}
    </div>
  </main>;
}
