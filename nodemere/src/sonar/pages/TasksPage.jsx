import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { CalendarDays, Check, ChevronDown, Ellipsis, Plus, Repeat2, Search, X } from 'lucide-react';
import { api } from '../lib/api';
import { APPOINTMENT_STATUS_COLORS } from '../lib/appointmentSchema';
import './tasks.css';

const DATE_OPTIONS = [
  ['last_month', 'Last month'], ['last_week', 'Last week'], ['today', 'Today'],
  ['this_week', 'This week'], ['this_month', 'This month'],
];
const HISTORY_VIEWS = new Set(['last_week', 'last_month']);
const SOURCE = { intercom: 'Intercom', scenario: 'Scenario', tasks: 'Tasks' };
const STATUS = {
  scheduled: 'Scheduled', starting: 'Starting', in_progress: 'In progress', completed: 'Completed',
  unanswered: 'Unanswered', failed: 'Failed', missed: 'Missed', cancelled: 'Cancelled', unconfirmed: 'Unconfirmed',
};
const PENDING = new Set(['scheduled', 'starting', 'in_progress', 'unconfirmed']);
const STATUS_DOT_COLORS = {
  scheduled: APPOINTMENT_STATUS_COLORS.Pending,
  completed: APPOINTMENT_STATUS_COLORS.Completed,
  missed: APPOINTMENT_STATUS_COLORS.Missed,
  cancelled: APPOINTMENT_STATUS_COLORS.Cancelled,
};
const fieldStyle = 'w-full rounded-lg border border-white/[0.06] bg-white/[0.025] px-2.5 py-2 text-[12px] text-zinc-200 outline-none transition focus-visible:border-white/25';

function calendarDay(instant, zone) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(instant);
}

function shiftDay(day, amount) {
  const instant = new Date(`${day}T12:00:00Z`);
  instant.setUTCDate(instant.getUTCDate() + amount);
  return instant.toISOString().slice(0, 10);
}

function dateLabel(day, options = { month: 'short', day: 'numeric' }) {
  return new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', ...options }).format(new Date(`${day}T12:00:00Z`));
}

function range(today, view) {
  if (view === 'last_week') {
    const weekday = new Date(`${today}T12:00:00Z`).getUTCDay();
    const currentWeekStart = shiftDay(today, -((weekday + 6) % 7));
    const first = shiftDay(currentWeekStart, -7);
    return [first, shiftDay(first, 6)];
  }
  if (view === 'last_month') {
    const last = shiftDay(`${today.slice(0, 7)}-01`, -1);
    return [`${last.slice(0, 7)}-01`, last];
  }
  if (view === 'this_week') {
    const weekday = new Date(`${today}T12:00:00Z`).getUTCDay();
    const first = shiftDay(today, -((weekday + 6) % 7));
    return [first, shiftDay(first, 6)];
  }
  if (view === 'this_month') {
    const first = `${today.slice(0, 7)}-01`;
    const nextMonth = new Date(`${first}T12:00:00Z`);
    nextMonth.setUTCMonth(nextMonth.getUTCMonth() + 1);
    const last = shiftDay(nextMonth.toISOString().slice(0, 10), -1);
    return [first, last];
  }
  const first = shiftDay(today, Number(view === 'tomorrow'));
  return [first, first];
}

function useDismiss(open, close) {
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const outside = (event) => { if (!ref.current?.contains(event.target)) close(); };
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      close();
      ref.current?.querySelector('button')?.focus();
    };
    document.addEventListener('pointerdown', outside);
    ref.current?.addEventListener('keydown', onKey);
    const element = ref.current;
    return () => {
      document.removeEventListener('pointerdown', outside);
      element?.removeEventListener('keydown', onKey);
    };
  }, [open, close]);
  return ref;
}

function CustomerPicker({ value, onChange, apiClient }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [people, setPeople] = useState([]);
  const [state, setState] = useState('loading');
  const close = useCallback(() => setOpen(false), []);
  const ref = useDismiss(open, close);
  const search = useRef(null);
  const menuId = useId();
  useEffect(() => {
    if (open) search.current?.focus();
  }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setState('loading');
    const timer = setTimeout(async () => {
      try {
        const results = await apiClient.searchTaskCustomers(query.trim());
        if (!cancelled) {
          setPeople(results);
          setState('ready');
        }
      } catch {
        if (!cancelled) setState('error');
      }
    }, 180);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [apiClient, open, query]);

  return (
    <div className="relative" ref={ref}>
      <button type="button" aria-label={value ? `Customer, ${value.name}` : 'Choose customer'}
        aria-expanded={open} aria-controls={open ? menuId : undefined}
        className="task-select-trigger" onClick={() => { setQuery(''); setOpen(!open); }}>
        <span className="min-w-0 truncate">{value?.name || 'Choose a customer'}</span>
        <ChevronDown size={12} className="shrink-0 text-zinc-500" />
      </button>
      {open && (
        <div id={menuId} className="task-dropdown">
          <label className="mx-2 mb-1 flex items-center gap-2 rounded-lg bg-white/[0.04] px-2.5 text-zinc-500">
            <Search size={13} aria-hidden="true" />
            <input ref={search} className="w-full bg-transparent py-2 text-[12px] text-zinc-200 outline-none"
              aria-label="Search People" placeholder="Search People" value={query} onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault(); }} />
          </label>
          <div className="max-h-36 overflow-y-auto">
            {state === 'ready' && people.map((person) => {
              const name = [person.first_name, person.last_name].filter(Boolean).join(' ') || person.company_name || 'Unnamed customer';
              return (
                <button key={person.id} type="button" className="task-option"
                  onClick={() => { onChange({ id: person.id, name }); close(); ref.current?.querySelector('button')?.focus(); }}>
                  <span className="truncate">{name}</span>
                  {String(person.id) === String(value?.id) && <Check size={12} className="ml-auto shrink-0" />}
                </button>
              );
            })}
            {(state !== 'ready' || !people.length) && (
              <p className="m-0 px-3 py-2 text-[11px] text-zinc-500" role="status">
                {state === 'loading' ? 'Searching…' : state === 'error' ? 'Could not load People.' : 'No matching customers.'}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function ScheduleCallDialog({ task, onClose, onSaved, apiClient, today, timeZone }) {
  const dialog = useRef(null);
  const [requestId] = useState(() => crypto.randomUUID());
  const [customer, setCustomer] = useState(task ? { id: task.person_id, name: task.customer_name || 'Selected customer' } : null);
  const [title, setTitle] = useState(task?.title || '');
  const [description, setDescription] = useState(task?.description || '');
  const [day, setDay] = useState(task?.wall_time?.slice(0, 10) || today);
  const [clock, setClock] = useState(task?.wall_time?.slice(11, 16) || '');
  const [repeat, setRepeat] = useState(task?.repeat || 'once');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const labelId = useId();
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => { element.close(); };
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (busy || !customer || !title.trim() || !description.trim()) return;
    setBusy(true);
    setError('');
    const draft = { person_id: customer.id, title, description, date: day, time: clock, repeat };
    try {
      if (task) await apiClient.editTaskCall(task.id, { ...draft, revision: task.revision });
      else await apiClient.scheduleTaskCall(requestId, draft);
      onSaved();
    } catch (e) {
      setError(e.message || 'Could not save the call.');
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby={labelId} className="schedule-call-dialog"
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      onClick={(event) => { if (event.target === dialog.current && !busy) onClose(); }}>
      <form onSubmit={submit} className="schedule-call-form">
        <div className="schedule-call-header">
          <h2 id={labelId}>{task ? 'Edit scheduled call' : 'Schedule call'}</h2>
          <button type="button" className="task-icon-button" aria-label="Close" disabled={busy} onClick={onClose}><X size={16} /></button>
        </div>
        <div className="schedule-call-fields">
          <div><span className="schedule-call-label">Customer</span><CustomerPicker apiClient={apiClient} value={customer} onChange={setCustomer} /></div>
          <label className="schedule-call-label">Task title
            <input className={fieldStyle} maxLength={100} required value={title} onChange={(event) => setTitle(event.target.value)} />
          </label>
          <label className="schedule-call-label">Description
            <textarea className={fieldStyle} rows={2} maxLength={400} required value={description} onChange={(event) => setDescription(event.target.value)} />
          </label>
          <div className="schedule-call-when">
            <label className="schedule-call-label">Date
              <span className="relative block">
                <input type="date" className={`${fieldStyle} task-date-input`} min={today}
                  required value={day} onInput={(event) => setDay(event.currentTarget.value)} />
                <CalendarDays size={13} className="pointer-events-none absolute right-2.5 top-2.5 text-zinc-500" aria-hidden="true" />
              </span>
            </label>
            <label className="schedule-call-label">Time
              <span className="block">
                <input type="time" className={fieldStyle} required value={clock} onInput={(event) => setClock(event.currentTarget.value)} />
              </span>
            </label>
          </div>
          <p className="schedule-call-zone">{timeZone.replaceAll('_', ' ')}</p>
          <label className="schedule-call-label">Repeat
            <select className="task-select-trigger" value={repeat} onChange={(event) => setRepeat(event.target.value)}>
              <option value="once">Once</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
            </select>
          </label>
          {error && <p role="alert" className="m-0 text-[12px] text-rose-300">{error}</p>}
        </div>
        <footer className="schedule-call-footer">
          <button type="button" className="task-cancel-button" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" className="task-primary-button" disabled={busy || !customer || !title.trim() || !description.trim() || !day || !clock}>
            {busy ? 'Saving…' : task ? 'Save changes' : 'Schedule call'}
          </button>
        </footer>
      </form>
    </dialog>
  );
}

function TaskRow({ task, zone, history, enabled, busy, onAction }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const menu = useDismiss(open, close);
  const instant = (history && task.history_at) || task.due_at;
  const time = new Intl.DateTimeFormat('en-US', { timeZone: zone, hour: 'numeric', minute: '2-digit' }).format(new Date(instant));
  let actions = [];
  if (task.kind === 'scenario') actions = [['edit', 'Edit'], ...(task.can_stop ? [['stop', 'Stop future runs']] : [])];
  else if (task.status === 'scheduled') actions = [['edit', 'Edit'], ['cancel', task.repeat === 'once' ? 'Cancel' : 'Cancel recurring call']];
  else if (enabled && ['failed', 'missed'].includes(task.status)) actions = [['retry', 'Retry now']];

  return (
    <li className="task-agenda-row">
      <time className="task-time" dateTime={instant}>{time}</time>
      <div className="task-timeline" aria-hidden="true"><i /></div>
      <div className="task-card">
        <div className="min-w-0">
          <p className="task-title">{task.title}</p>
          <p className="task-meta">{SOURCE[task.source]}{task.description ? ` · ${task.description}` : ''}</p>
          {task.reason && <p className="task-reason">{task.reason}</p>}
        </div>
        <div className="task-row-actions">
          {task.repeat && task.repeat !== 'once' && <span title="Recurring" aria-label="Recurring"><Repeat2 size={13} /></span>}
          <span className="task-status" data-status={task.status} style={{ '--task-status-dot': STATUS_DOT_COLORS[task.status] }}>
            {STATUS[task.status] || task.status}
          </span>
          <div className="relative task-menu-anchor" ref={menu}>
            {!!actions.length && (
              <button type="button" className="task-icon-button" aria-label={`Actions for ${task.title}`}
                aria-expanded={open} onClick={() => setOpen(!open)} disabled={busy}><Ellipsis size={17} /></button>
            )}
            {open && (
              <div className="task-dropdown task-actions-menu">
                {actions.map(([action, label]) => <button key={action} type="button" className="task-option"
                  onClick={() => { close(); menu.current?.querySelector('button')?.focus(); onAction(action, task); }}>{label}</button>)}
              </div>
            )}
          </div>
        </div>
      </div>
    </li>
  );
}

export default function TasksPage({ isActive = true, onOpenScenario, apiClient = api }) {
  const [data, setData] = useState(null);
  const [today, setToday] = useState(() => calendarDay(new Date(), 'UTC'));
  const [view, setView] = useState('today');
  const history = HISTORY_VIEWS.has(view);
  const includeCompleted = view === 'this_week' || view === 'this_month';
  const [error, setError] = useState('');
  const [modal, setModal] = useState(null);
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState({});
  const [refresh, setRefresh] = useState(0);
  const dateTabs = useRef(null);
  const [first, last] = range(today, view);
  const update = () => setRefresh((version) => version + 1);

  useEffect(() => {
    const tabs = dateTabs.current;
    const active = tabs?.querySelector('[aria-pressed="true"]');
    if (!tabs || !active) return;
    tabs.scrollLeft = Math.max(0, active.offsetLeft - (tabs.clientWidth - active.offsetWidth) / 2);
  }, [view]);

  useEffect(() => {
    if (!isActive) return undefined;
    let alive = true;
    const load = async () => {
      try {
        const next = await apiClient.getTasks(first, last, history);
        if (!alive) return;
        setData({ ...next, first, last, history });
        setToday(next.today);
        setError('');
      } catch (e) {
        if (alive) setError(e.message || 'Could not load tasks.');
      }
    };
    load();
    const timer = setInterval(load, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [apiClient, first, last, history, isActive, refresh]);

  const zone = data?.time_zone || 'UTC';
  const groups = useMemo(() => {
    const list = data?.first === first && data?.last === last && data?.history === history ? data.tasks : [];
    const byDate = new Map();
    for (const task of history ? [...list].reverse() : list) {
      if (history ? (!task.history && (task.status === 'scheduled' || task.kind === 'scenario' && task.status === 'in_progress'))
        : (!includeCompleted && (task.history || !PENDING.has(task.status)))) continue;
      const day = calendarDay(new Date((history && task.history_at) || task.due_at), zone);
      if (!byDate.has(day)) byDate.set(day, []);
      byDate.get(day).push(task);
    }
    return [...byDate];
  }, [data, first, last, history, includeCompleted, zone]);

  async function act(action, task) {
    if (action === 'edit') {
      if (task.kind === 'scenario') {
        try { await onOpenScenario?.(task.scenario_id); }
        catch (e) { setNotice(e.message || 'Could not open this Scenario.'); }
      }
      else setModal({ task });
      return;
    }
    setNotice('');
    setPending((value) => ({ ...value, [task.id]: true }));
    try {
      if (action === 'stop') await apiClient.stopTaskScenario(task.scenario_id);
      if (action === 'cancel') await apiClient.cancelTaskCall(task.id, task.revision);
      if (action === 'retry') {
        const result = await apiClient.retryTaskCall(task.id, task.revision);
        setNotice(result.status === 'failed' ? (result.reason || 'The retry failed.') : 'Call attempt updated.');
      }
      if (action === 'stop') setNotice('Future Scenario runs stopped.');
      if (action === 'cancel') setNotice('Call cancelled.');
    } catch (e) {
      setNotice(e.message || 'Could not update the task.');
    } finally {
      update();
      setPending((value) => ({ ...value, [task.id]: false }));
    }
  }

  return (
    <main className="tasks-page" aria-label="Tasks agenda">
      <div className="tasks-toolbar">
        <div className="tasks-date-navigation">
          <div ref={dateTabs} className="tasks-date-tabs" aria-label="Date range">
            {DATE_OPTIONS.map(([id, label]) => <button key={id} type="button" aria-pressed={view === id}
              onClick={() => setView(id)}>{label}</button>)}
          </div>
        </div>
        <button type="button" className="task-schedule-button" disabled={!data?.dispatch_enabled}
          onClick={() => setModal({ task: null })}><Plus size={16} /><span>Schedule call</span></button>
      </div>
      {groups.length > 0 && <div className="tasks-zone">{data && zone.replaceAll('_', ' ')}</div>}
      {notice && groups.length > 0 && <p className="task-feedback" role="status">{notice}</p>}
      {error && <p className="task-feedback" role="alert">{error} <button className="task-quiet-button" onClick={update}>Reload</button></p>}
      {data && groups.length > 0 && !data.dispatch_enabled && <p className="task-feedback" role="status">Scheduled call dispatch is paused.</p>}
      {groups.map(([day, tasks]) => (
        <section key={day} className="task-day">
          <h2>{day === today ? 'Today · ' : day === shiftDay(today, 1) ? 'Tomorrow · ' : ''}{dateLabel(day)}</h2>
          <ol>{tasks.map((task) => <TaskRow key={`${task.kind}:${task.id}`} task={task} zone={zone}
            history={history} enabled={data.dispatch_enabled} busy={pending[task.id]} onAction={act} />)}</ol>
        </section>
      ))}
      {!error && !groups.length && <div className="tasks-empty-container" role="status">
        <p className="tasks-empty-title">
          {data?.first !== first || data?.last !== last || data?.history !== history
            ? 'Loading tasks…' : history ? 'No tasks for these dates.' : 'No upcoming tasks for these dates.'}
        </p>
      </div>}
      {modal && <ScheduleCallDialog task={modal.task} apiClient={apiClient} today={today}
        timeZone={zone} onClose={() => setModal(null)} onSaved={() => {
          setNotice(modal.task ? '' : 'Call scheduled.');
          setModal(null);
          update();
        }} />}
    </main>
  );
}
