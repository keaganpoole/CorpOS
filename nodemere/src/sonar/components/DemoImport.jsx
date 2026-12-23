import React, { createContext, useContext, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowDownToLine, ChevronDown, ChevronUp, LoaderCircle, RefreshCw, X } from 'lucide-react';
import { api } from '../lib/api';

const Context = createContext(null);
const button = 'inline-flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-[10px] font-black uppercase tracking-widest text-zinc-200 transition hover:bg-white/[0.06] active:scale-95 disabled:opacity-50';
const primary = button + ' settings-neutral-button';
const input = 'w-full rounded-xl border border-white/10 bg-black/40 px-4 py-3 text-sm text-zinc-100 outline-none focus:border-cyan-300/40';
const categories = { profile: 'Business information', services: 'Services and prices', staff: 'Staff and schedules', receptionist: 'Custom receptionist', activity: 'Demo activity', settings: 'Account settings' };
const labels = { ready: 'Ready', conflict: 'Conflict', retained: 'Already present', skipped: 'Skipped' };
const choiceLabels = { keep: 'Keep existing', overwrite: 'Overwrite', append: 'Append' };
function display(value) {
  if (value == null || value === '') return 'Empty';
  if (typeof value !== 'object') return String(value);
  if (Array.isArray(value)) return value.map(display).join(', ');
  if ('price_type' in value || 'price_min' in value) {
    const amount = v => v == null ? '' : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(v);
    const price = value.price_type === 'quote' ? 'By quote' : value.price_type === 'free' ? 'Free' :
      value.price_type === 'range' ? amount(value.price_min) + ' – ' + amount(value.price_max) :
      (value.price_type === 'starting_at' ? 'From ' : '') + amount(value.price_min);
    return [value.name, price, ...Object.entries(value).filter(([key]) => !['name','price_type','price_min','price_max'].includes(key)).map(([key,v]) => key.replaceAll('_',' ') + ' · ' + display(v))].filter(Boolean).join('\n');
  }
  const clock = hour => { const minutes = Math.round(Number(hour) * 60); return String(Math.floor(minutes / 60)).padStart(2,'0') + ':' + String(minutes % 60).padStart(2,'0'); };
  if (value.days) return Object.entries(value.days).map(([day, data]) => {
    const layers = Object.entries(data.layers || {}).map(([key, shift]) => key + ' ' + (shift.enabled ? clock(shift.start) + '–' + clock(shift.end) : 'Closed'));
    return day + ' · ' + layers.join(', ');
  }).join('\n');
  if ('enabled' in value && 'open' in value) return value.enabled ? value.open + '–' + value.close : 'Closed';
  return Object.entries(value).map(([key,v]) => key.replaceAll('_',' ') + ' · ' + display(v)).join('\n');
}

export function DemoImportProvider({ children }) {
  const [modal, setModal] = useState(false);
  const [id, setId] = useState('');
  const [code, setCode] = useState('');
  const [session, setSession] = useState('');
  const [review, setReview] = useState(null);
  const [choices, setChoices] = useState({});
  const [stage, setStage] = useState('');
  const [error, setError] = useState('');
  const [minimized, setMinimized] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const busy = !!stage;

  function clear() {
    setModal(false); setSession(''); setReview(null); setChoices({}); setError(''); setConfirm(false);
    setId(''); setCode(''); setMinimized(false);
  }
  function open() {
    setError('');
    if (session) setMinimized(false);
    else setModal(true);
  }
  async function scan(token) {
    setStage('Gathering verified records and comparing your account');
    const next = await api.demoImportScan(token);
    setChoices(previous => Object.fromEntries((next.items || []).filter(item =>
      item.state === 'conflict' && previous[item.id]?.revision === item.revision).map(item => [item.id, previous[item.id]])));
    setReview(next);
    if (next.summary) window.dispatchEvent(new Event('nodemere:demo-imported'));
    setConfirm(false);
  }
  async function access(event) {
    event.preventDefault();
    setError(''); setStage('Checking Demo ID and code');
    try {
      const result = await api.demoImportAccess({ demo_id: id.trim(), code });
      setSession(result.review_id); setCode(''); setModal(false); setMinimized(false);
      await scan(result.review_id);
    } catch (e) { setError(e.message || 'Unable to verify this demo.'); }
    finally { setStage(''); }
  }
  async function recheck() {
    setStage('Rechecking current account data'); setError('');
    try { await scan(session); }
    catch (e) { setError(e.message || 'Unable to recheck.'); setConfirm(false); setReview(previous => previous ? { ...previous, stale: true } : previous); }
    finally { setStage(''); }
  }
  async function apply() {
    setStage('Importing reviewed business information'); setError(''); setConfirm(false);
    try {
      const result = await api.demoImportApply(session, { revision: review.revision,
        choices: Object.fromEntries(Object.entries(choices).map(([key, item]) => [key, item.value])), confirm: true });
      setReview(result); setChoices({});
      window.dispatchEvent(new Event('nodemere:demo-imported'));
    } catch (e) {
      setError((e.message || 'Unable to verify the import.') + ' Recheck before retrying.');
      setReview(previous => ({ ...previous, stale: true }));
    } finally { setStage(''); }
  }
  async function cancel() {
    if (!session || review?.summary) { clear(); return; }
    setStage('Closing import review'); setError('');
    try { await api.demoImportCancel(session); clear(); }
    catch (e) { setError(e.message || 'Unable to close the review.'); }
    finally { setStage(''); }
  }
  const conflicts = review?.items?.filter(item => item.state === 'conflict') || [];
  const ready = review?.items?.filter(item => item.state === 'ready') || [];
  return <Context.Provider value={{ open, active: !!session }}>
    {children}
    {modal && createPortal(<div className="responsive-dialog fixed inset-0 z-[1400] flex items-center justify-center bg-black/75 px-4 py-5 backdrop-blur-xl" onMouseDown={() => !busy && clear()}>
      <section role="dialog" aria-modal="true" aria-labelledby="demo-import-title" className="relative w-full max-w-[520px] rounded-[30px] border border-white/[0.08] bg-[#070707] p-6 text-zinc-100 shadow-[0_28px_90px_rgba(0,0,0,0.62)] sm:p-8" onMouseDown={event => event.stopPropagation()}>
        <div className="flex items-center justify-between gap-3"><h2 id="demo-import-title" className="text-lg font-semibold">Import from Demo</h2><button className="rounded-full p-2 text-zinc-500 hover:bg-white/5 hover:text-white" disabled={busy} aria-label="Close import" onClick={clear}><X size={17}/></button></div>
        <p className="mt-2 text-[12px] leading-5 text-zinc-400">Enter the Demo ID and the eight-digit code provided for your business.</p>
        <form className="mt-6 space-y-4" onSubmit={access}>
          <label className="block text-[11px] font-semibold text-zinc-400">Demo ID<input className={input + ' mt-2'} required autoFocus value={id} onChange={event => setId(event.target.value)} disabled={busy} pattern="[a-fA-F0-9-]{36}" autoComplete="off"/></label>
          <label className="block text-[11px] font-semibold text-zinc-400">Eight-digit code<input className={input + ' mt-2 tracking-widest'} required type="password" inputMode="numeric" maxLength={8} pattern="[0-9]{8}" value={code} onChange={event => setCode(event.target.value.replace(/[^0-9]/g, ''))} disabled={busy} autoComplete="off"/></label>
          {error && <p role="alert" className="text-[12px] text-rose-300">{error}</p>}
          <div className="flex justify-end gap-3"><button type="button" className={button} disabled={busy} onClick={clear}>Cancel</button><button type="submit" className={primary} disabled={busy}>{busy && <LoaderCircle size={14} className="animate-spin"/>}{busy ? 'Checking…' : 'Review import'}</button></div>
        </form>
      </section>
    </div>, document.body)}
    {session && createPortal(<aside aria-label="Demo import review" className="fixed bottom-[max(5rem,env(safe-area-inset-bottom))] left-3 right-3 z-[85] flex max-h-[min(75vh,680px)] flex-col overflow-hidden rounded-2xl border border-white/[0.08] bg-[#080808]/95 text-zinc-100 shadow-[0_20px_70px_rgba(0,0,0,0.65)] backdrop-blur-xl sm:bottom-24 sm:left-auto sm:right-6 sm:w-[520px]">
      <header className="flex items-center justify-between gap-3 border-b border-white/[0.06] px-4 py-3">
        <div className="flex min-w-0 items-center gap-3"><ArrowDownToLine size={17} className="shrink-0 settings-icon"/><div className="min-w-0"><h3 className="truncate text-[13px] font-semibold">{review?.prospect || 'Import from Demo'}</h3><p className="truncate text-[11px] text-zinc-500">{review?.summary ? 'Import complete' : busy ? stage : 'Review before importing'}</p></div></div>
        <div className="flex shrink-0 gap-1"><button type="button" aria-label={minimized ? 'Expand import review' : 'Minimize import review'} className="rounded-full p-2 text-zinc-400 hover:bg-white/5" onClick={() => setMinimized(!minimized)}>{minimized ? <ChevronUp size={16}/> : <ChevronDown size={16}/>}</button><button type="button" aria-label={review?.summary ? 'Close completed import' : 'Cancel import review'} title={review?.summary ? 'Close' : 'Cancel review'} disabled={busy} className="rounded-full p-2 text-zinc-400 hover:bg-white/5 disabled:opacity-40" onClick={cancel}><X size={16}/></button></div>
      </header>
      {!minimized && <><div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {busy && <p role="status" className="flex items-center gap-2 text-[12px] text-zinc-300"><LoaderCircle size={15} className="animate-spin"/>{stage}…</p>}
        {error && <p role="alert" className="rounded-xl border border-rose-300/10 bg-rose-300/5 p-3 text-[12px] text-rose-300">{error}</p>}
        {review?.summary ? <><div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{Object.entries(review.summary).map(([key, count]) =>
          <div key={key} className="rounded-xl border border-white/[0.06] bg-black/20 p-3"><p className="text-[10px] uppercase tracking-wider text-zinc-500">{key}</p><strong className="text-xl tabular-nums">{count}</strong></div>)}</div><p className="text-[12px] text-zinc-400">Business knowledge {review.knowledge || 'refresh pending'}. Imported custom receptionists are available in your hiring catalog.</p></> : review && <>
          <div className="space-y-1">{Object.entries(review.counts).map(([key, counts]) => <div key={key} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.05] bg-black/20 px-3 py-2"><span className="text-[12px] font-medium">{categories[key] || key}</span><span className="flex flex-wrap gap-2 text-[10px] text-zinc-400">{Object.entries(counts).map(([state,count]) => <span key={state} className={state === 'conflict' ? 'text-amber-200' : state === 'ready' ? 'text-emerald-200' : ''}>{count} {labels[state]}</span>)}</span></div>)}</div>
          {conflicts.length > 0 && <section className="space-y-2"><h4 className="text-[11px] font-bold uppercase tracking-widest text-zinc-400">Review conflicts</h4>{conflicts.map(item => <details key={item.id} className="rounded-xl border border-amber-300/10 bg-amber-300/[0.025] p-3" open><summary className="cursor-pointer text-[12px] font-semibold">{item.label}{item.field !== 'record' && item.field !== item.label.replaceAll(' ', '_') ? ' · ' + item.field.replaceAll('_',' ') : ''}</summary><div className="mt-3 grid gap-2 sm:grid-cols-2">{[['Existing', item.existing],['Proposed',item.proposed]].map(([label,value]) => <div key={label} className="min-w-0 rounded-lg bg-black/25 p-2"><p className="text-[10px] font-semibold text-zinc-500">{label}</p><pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-words font-sans text-[11px] text-zinc-300">{display(value)}</pre></div>)}</div><div role="group" aria-label={'Choice for ' + item.label + ' ' + item.field} className="mt-3 flex flex-wrap gap-2">{item.actions.map(choice => <button key={choice} disabled={busy} aria-pressed={(choices[item.id]?.value || 'keep') === choice} className={((choices[item.id]?.value || 'keep') === choice ? primary : button) + ' !px-3 !py-2 !text-[9px]'} onClick={() => {setChoices(prev => ({...prev,[item.id]:{value:choice,revision:item.revision}}));setConfirm(false);}}>{choiceLabels[choice]}</button>)}</div></details>)}</section>}
          {ready.length > 0 && <details className="rounded-xl border border-white/[0.06] p-3"><summary className="cursor-pointer text-[12px] font-semibold">{ready.length} ready to import</summary>{ready.map(item => <div key={item.id} className="mt-2 border-t border-white/[0.06] pt-2 text-[11px]"><p className="font-semibold">{item.label} · {item.field.replaceAll('_',' ')}</p><pre className="max-h-36 overflow-auto whitespace-pre-wrap break-words font-sans text-zinc-400">{display(item.proposed)}</pre></div>)}</details>}
          {review.skipped?.length > 0 && <details className="rounded-xl border border-white/[0.06] p-3"><summary className="cursor-pointer text-[12px] font-semibold">{review.skipped.length} skipped or need attention</summary>{review.skipped.map((item,index) => <p key={index} className="mt-2 text-[11px] text-zinc-400"><strong className="font-medium text-zinc-200">{item.label}</strong> · {item.reason}</p>)}</details>}
          <p className="text-[11px] leading-5 text-zinc-500">You can navigate to other pages, save changes, and recheck. Existing values are kept unless you choose another action.</p>
        </>}
      </div><footer className="flex flex-wrap items-center justify-end gap-2 border-t border-white/[0.06] px-4 py-3">
        {review?.summary ? <>{review.knowledge !== 'refresh requested' && <button className={button} disabled={busy} onClick={recheck}><RefreshCw size={13}/>Recheck</button>}<button className={primary} disabled={busy} onClick={clear}>Done</button></> : <>
          {confirm && <p role="status" className="w-full text-[12px] text-zinc-300">Apply all eligible records with the conflict choices shown above?</p>}
          <button className={button} disabled={busy} onClick={recheck}><RefreshCw size={13}/>Recheck</button>
          {confirm ? <button className={primary} disabled={busy} onClick={apply}>Confirm import</button> : <button className={primary} disabled={busy || !review || review.stale} onClick={() => setConfirm(true)}>Import all eligible</button>}
        </>}
      </footer></>}
    </aside>, document.body)}
  </Context.Provider>;
}

export function DemoImportEntry() {
  const context = useContext(Context);
  if (!context) return null;
  return <section className="settings-compact-card rounded-[24px] border border-white/[0.06] bg-zinc-950/50 p-5">
    <div className="settings-compact-header flex flex-wrap items-center justify-between gap-4"><div><h4 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-100"><ArrowDownToLine size={15} className="settings-icon"/>Import from Demo</h4><p className="mt-2 text-[12px] leading-5 text-zinc-500">Bring your prepared business information into this account.</p></div><button className={primary} type="button" onClick={context.open}>{context.active ? 'Open import review' : 'Import from Demo'}</button></div>
  </section>;
}
