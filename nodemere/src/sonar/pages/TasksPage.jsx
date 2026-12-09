import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { CalendarDays, Check, ChevronDown, ChevronRight, Clock, CreditCard, Database, Ellipsis, Repeat2, Search, User, X } from 'lucide-react';
import { api } from '../lib/api';
import { APPOINTMENT_STATUS_COLORS } from '../lib/appointmentSchema';
import CubePreloader from '../components/CubePreloader';
import './Scenarios/Scenarios.css';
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

function customerChoice(person) {
  const name = [person.first_name, person.last_name].filter(Boolean).join(' ');
  return { id: person.id, name: name || person.company_name || 'Unnamed customer' };
}

function pickerDateLabel(day, today) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return '';
  return day.slice(0, 4) === today.slice(0, 4)
    ? dateLabel(day)
    : dateLabel(day, { month: 'short', day: 'numeric', year: 'numeric' });
}

function appointmentChoice(appointment, today) {
  const time = new Date(`2000-01-01T${String(appointment.time).slice(0, 5)}:00Z`);
  const clock = Number.isNaN(time.getTime()) ? '' : new Intl.DateTimeFormat('en-US', {
    timeZone: 'UTC', hour: 'numeric', minute: '2-digit',
  }).format(time);
  const day = pickerDateLabel(appointment.date, today);
  return {
    id: appointment.id,
    name: appointment.service_name || 'Appointment',
    detail: [day, clock].filter(Boolean).join(' · '),
  };
}

const RECORD_TABLES = {
  people: { label: 'People', color: '#32f0d9', icon: User },
  appointments: { label: 'Appointments', singular: 'Appointment', color: '#38bdf8', icon: CalendarDays },
  payments: { label: 'Payments', singular: 'Payment', color: '#f472b6', icon: CreditCard },
  invoices: { label: 'Invoices', singular: 'Invoice', color: '#f59e0b', icon: CreditCard },
};

function moneyLabel(amount, currency) {
  if (amount == null || !/^[a-z]{3}$/i.test(currency || '')) return '';
  const formatter = new Intl.NumberFormat('en-US', { style: 'currency', currency });
  return formatter.format(amount / (10 ** formatter.resolvedOptions().maximumFractionDigits));
}

function recordChoice(kind, record, today) {
  if (kind === 'appointments') return appointmentChoice(record, today);
  const invoice = kind === 'invoices';
  const amount = moneyLabel(invoice ? record.amount_due : record.amount, record.currency);
  const created = pickerDateLabel(record.created_at?.slice(0, 10), today);
  const status = record.status?.replaceAll('_', ' ');
  return {
    id: record.id,
    name: [invoice ? 'Invoice' : 'Payment', amount].filter(Boolean).join(' · '),
    detail: [created, status].filter(Boolean).join(' · '),
  };
}

function sameAttachment(a, b) {
  return (a?.kind === b?.kind && String(a?.id) === String(b?.id));
}

function cachePickerValue(cache, key, value, limit) {
  if (cache.has(key)) cache.delete(key);
  cache.set(key, value);
  while (cache.size > limit) cache.delete(cache.keys().next().value);
}

function ScheduleRecordTable({
  kind, initialChoices, selectedIds, apiClient, onSelect, customer, onBrowse, headerRef, peopleCache,
}) {
  const [query, setQuery] = useState('');
  const [expanded, setExpanded] = useState(true);
  const [searching, setSearching] = useState(false);
  const searchButton = useRef(null);
  const toggleButton = useRef(null);
  const [people, setPeople] = useState(() => ({
    state: peopleCache?.has('') ? 'ready' : 'loading', choices: peopleCache?.get('') || [],
  }));
  const rowsId = useId();
  const isPeople = kind === 'people';
  const { label: table, color, icon: TableIcon } = RECORD_TABLES[kind];
  const trimmedQuery = query.trim();
  const { state, choices } = isPeople ? people : { state: 'ready', choices: initialChoices };
  const isSelected = (id) => selectedIds.some((value) => String(value) === String(id));
  const selectedLabels = isPeople
    ? (customer ? [customer.name] : [])
    : choices.filter(({ id }) => isSelected(id)).map(({ name, detail }) => (
      [name, detail].filter(Boolean).join(' · ')
    ));
  const visibleChoices = isPeople ? choices : choices.filter(({ name, detail }) => (
    `${name} ${detail}`.toLowerCase().includes(trimmedQuery.toLowerCase())
  ));

  useEffect(() => {
    if (!isPeople || onBrowse) return undefined;
    const cached = peopleCache.get(trimmedQuery);
    if (cached) {
      setPeople({ state: 'ready', choices: cached });
      return undefined;
    }
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const results = await apiClient.searchTaskCustomers(trimmedQuery);
        if (active) {
          const choices = results.map(customerChoice);
          cachePickerValue(peopleCache, trimmedQuery, choices, 10);
          setPeople({ state: 'ready', choices });
        }
      } catch {
        if (active) setPeople({ state: 'error', choices: [] });
      }
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [apiClient, isPeople, onBrowse, peopleCache, trimmedQuery]);

  function closeSearch() {
    setQuery('');
    setSearching(false);
    requestAnimationFrame(() => searchButton.current?.focus());
  }

  return (
    <div className="sb-vars-table-group" data-record-kind={kind}
      style={{ '--table-color': color, '--table-bg': `${color}14` }}>
      <div className={`sb-vars-table-header${searching && !onBrowse ? ' sb-vars-header-searching' : ' schedule-record-table-header'}`}>
        {searching && !onBrowse ? (
          <div className="schedule-record-search">
            <Search size={11} aria-hidden="true" />
            <input autoFocus className="sb-vars-search-input" aria-label={`Search ${table}`}
              placeholder={`Search ${table.toLowerCase()}...`} value={query}
              onChange={(event) => {
                if (isPeople) {
                  const cached = peopleCache.get(event.target.value.trim());
                  setPeople(cached
                    ? { state: 'ready', choices: cached }
                    : { state: 'loading', choices: [] });
                }
                setQuery(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter') event.preventDefault();
                if (event.key === 'Escape') {
                  event.preventDefault();
                  event.stopPropagation();
                  closeSearch();
                }
              }} />
            <button type="button" className="schedule-record-search-action" aria-label="Close search"
              onClick={closeSearch}><X size={11} /></button>
          </div>
        ) : (
          <>
            <button ref={headerRef || toggleButton} type="button" className="schedule-record-table-toggle"
              aria-label={onBrowse ? `Change customer, ${customer.name}` : undefined}
              aria-controls={onBrowse ? undefined : rowsId} aria-expanded={!onBrowse && expanded}
              onClick={onBrowse || (() => setExpanded((open) => !open))}>
              {!onBrowse && expanded ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" />}
              <span className="sb-vars-table-icon" aria-hidden="true"><TableIcon size={11} /></span>
              <span className="sb-vars-table-label">{table}</span>
              {selectedLabels.length > 0 && (
                <span className="sb-vars-table-source schedule-record-selection" title={selectedLabels.join('; ')}>
                  <span className="sb-vars-table-source-name">{selectedLabels[0]}</span>
                  {selectedLabels.length > 1 && <span>+{selectedLabels.length - 1}</span>}
                </span>
              )}
            </button>
            {!onBrowse && (
              <button ref={searchButton} type="button" className="schedule-record-search-action"
                aria-label={`Search ${table}`} onClick={() => {
                  setExpanded(true);
                  setSearching(true);
                }}><Search size={11} /></button>
            )}
          </>
        )}
      </div>
      <div id={rowsId} className="sb-vars-fields sb-vars-source-panel" hidden={Boolean(onBrowse) || !expanded}>
        {visibleChoices.map((choice) => {
          const selected = isSelected(choice.id);
          return (
            <button key={choice.id} type="button" className="sb-vars-field"
              aria-pressed={selected} onClick={() => {
                if (!selected || isPeople) {
                  setExpanded(false);
                  setSearching(false);
                  setQuery('');
                  if (!isPeople) requestAnimationFrame(() => toggleButton.current?.focus());
                }
                onSelect(choice);
              }}>
              <span className="sb-vars-field-name">{choice.name}</span>
              {choice.detail && <span className="sb-vars-field-value">{choice.detail}</span>}
              {selected && <Check size={12} aria-hidden="true" />}
            </button>
          );
        })}
        {state !== 'ready' || !visibleChoices.length ? (
          <p className="sb-vars-empty" role="status">
            {state === 'loading' ? 'Loading…' : state === 'error' ? `Could not load ${table.toLowerCase()}.`
              : `No matching ${table.toLowerCase()}.`}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function ScheduleRecordPicker({
  id, step, customer, attachments, apiClient, records, peopleCache, onCustomerChange, onChooseCustomer, onRecordSelect, onClose,
}) {
  const titleId = useId();
  const isPeople = step === 'people';
  const heading = isPeople ? 'Choose customer' : 'Customer records';
  const changeCustomer = useRef(null);
  useEffect(() => {
    if (!isPeople) changeCustomer.current?.focus();
  }, [isPeople]);

  return (
    <section id={id} className="sb-variables-pane schedule-record-picker" aria-labelledby={titleId}>
      <div className="sb-vars-header">
        <span id={titleId} className={`sb-vars-title${isPeople ? '' : ' schedule-records-title'}`}>{heading}</span>
        <span className="sb-vars-field-label">for Scheduled call</span>
        <button type="button" className="sb-vars-close" aria-label={`Close ${heading.toLowerCase()}`}
          onClick={onClose}><X size={17} /></button>
      </div>
      <div className="sb-vars-scroll">
        <ScheduleRecordTable key={step} kind="people" customer={customer}
          selectedIds={customer ? [customer.id] : []} apiClient={apiClient} onSelect={onChooseCustomer}
          onBrowse={isPeople ? undefined : onCustomerChange} headerRef={changeCustomer} peopleCache={peopleCache} />
        {!isPeople && (
          <>
            {Object.entries(records.tables).map(([table, choices]) => (
              <ScheduleRecordTable key={table} kind={table} initialChoices={choices}
                selectedIds={attachments.filter(({ kind }) => kind === table).map(({ id }) => id)}
                onSelect={(choice) => onRecordSelect({ kind: table, id: choice.id })} />
            ))}
          </>
        )}
        {!isPeople && !Object.keys(records.tables).length && (
          <p className="sb-vars-empty" role="status">
            {records.state === 'loading' ? `Loading ${customer?.name?.split(/\s+/)[0] || 'customer'}'s records…` : records.state === 'error'
              ? 'Could not load customer records.' : 'No records to attach for this customer.'}
          </p>
        )}
      </div>
      {!isPeople && (
        <footer className="schedule-call-footer">
          <button type="button" className="task-primary-button" onClick={onClose}>Done</button>
        </footer>
      )}
    </section>
  );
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
              const choice = customerChoice(person);
              return (
                <button key={person.id} type="button" className="task-option"
                  onClick={() => { onChange(choice); close(); ref.current?.querySelector('button')?.focus(); }}>
                  <span className="truncate">{choice.name}</span>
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
  const headingRef = useRef(null);
  const [requestId] = useState(() => crypto.randomUUID());
  const [customer, setCustomer] = useState(task ? { id: task.person_id, name: task.customer_name || 'Selected customer' } : null);
  const originalAttachments = task?.attachments ?? (task?.attachment ? [task.attachment] : []);
  const [attachments, setAttachments] = useState(originalAttachments);
  const [picker, setPicker] = useState(null);
  const [recordData, setRecordData] = useState(null);
  const peopleCache = useRef(new Map());
  const recordsCache = useRef(new Map());
  const pickerId = useId();
  const pickerTrigger = useRef(null);
  const closePicker = () => {
    setPicker(null);
    pickerTrigger.current?.focus();
  };

  useEffect(() => {
    const compactViewport = window.matchMedia('(max-width: 1023px)');
    const closeOnDesktop = (event) => { if (!event.matches) setPicker(null); };
    compactViewport.addEventListener('change', closeOnDesktop);
    return () => compactViewport.removeEventListener('change', closeOnDesktop);
  }, []);
  const personId = customer?.id;
  const loadRecords = picker === 'records';
  const records = recordData && recordData.personId === personId
    ? recordData : { state: 'loading', tables: {} };
  const [title, setTitle] = useState(task?.title || '');
  const [description, setDescription] = useState(task?.description || '');
  const attachedKinds = [...new Set(attachments.map((attachment) => attachment.kind))];
  const firstName = customer?.name?.trim().split(/\s+/)[0] || 'the customer';
  const hasMultipleOf = (kind) => attachments.filter((attachment) => attachment.kind === kind).length > 1;
  const promptActions = attachedKinds.length === 1 ? ({
    appointments: [{ label: 'Reschedule', prompt: `Call ${firstName} to reschedule ${hasMultipleOf('appointments') ? 'these appointments' : 'this appointment'}. Ask what date and time work best.` }],
    payments: [{ label: 'Resolve payment issue', prompt: `Call ${firstName} about ${hasMultipleOf('payments') ? 'these failed payments' : 'this failed payment issue'}. Explain what happened and ask how they’d like to resolve ${hasMultipleOf('payments') ? 'them' : 'it'}.` }],
    invoices: [{ label: 'Discuss overdue invoice', prompt: `Call ${firstName} about ${hasMultipleOf('invoices') ? 'these overdue invoices' : 'this overdue invoice'}. Confirm ${hasMultipleOf('invoices') ? 'they received them' : 'they received it'}, answer any questions, and explain how they can pay.` }],
  }[attachedKinds[0]] || []) : [];
  const promptPlaceholder = attachedKinds.length > 1
    ? 'Tell your receptionist what to accomplish on this call.'
    : attachedKinds[0] === 'appointments'
      ? `Call ${firstName} to reschedule ${hasMultipleOf('appointments') ? 'these appointments' : 'this appointment'}. Ask what date and time work best.`
      : attachedKinds[0] === 'payments'
        ? hasMultipleOf('payments')
          ? `Call ${firstName} about these failed payments. Explain what happened and ask how they’d like to resolve them.`
          : `Call ${firstName} about this failed payment issue. Explain what happened and ask how they’d like to resolve it.`
        : attachedKinds[0] === 'invoices'
          ? hasMultipleOf('invoices')
            ? `Call ${firstName} about these overdue invoices. Confirm they received them, answer any questions, and explain how they can pay.`
            : `Call ${firstName} about this overdue invoice. Confirm they received it, answer any questions, and explain how they can pay.`
          : 'Tell your receptionist what to accomplish on this call.';
  const [day, setDay] = useState(task?.wall_time?.slice(0, 10) || today);
  const [clock, setClock] = useState(task?.wall_time?.slice(11, 16) || '');
  const displayDay = day ? dateLabel(day, { month: '2-digit', day: '2-digit', year: 'numeric' }) : 'mm/dd/yyyy';
  const displayTime = clock ? new Intl.DateTimeFormat('en-US', {
    timeZone: 'UTC', hour: 'numeric', minute: '2-digit',
  }).format(new Date(`2000-01-01T${clock}:00Z`)) : '--:-- --';
  const [repeat, setRepeat] = useState(task?.repeat || 'once');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const labelId = useId();
  useLayoutEffect(() => {
    const element = dialog.current;
    element.showModal();
    headingRef.current?.focus({ preventScroll: true });
    return () => { element.close(); };
  }, []);

  useEffect(() => {
    if (!loadRecords || !personId) return undefined;
    const cacheKey = String(personId);
    const cached = recordsCache.current.get(cacheKey);
    if (cached) {
      setRecordData(cached);
      return undefined;
    }
    let active = true;
    apiClient.getTaskCustomerRecords(personId).then((result) => {
      if (!active) return;
      const tables = Object.fromEntries(Object.entries(result)
        .filter(([kind, items]) => Object.hasOwn(RECORD_TABLES, kind) && Array.isArray(items) && items.length)
        .map(([kind, items]) => [kind, items.map((item) => recordChoice(kind, item, today))]));
      const value = { personId, state: 'ready', tables };
      cachePickerValue(recordsCache.current, cacheKey, value, 20);
      setRecordData(value);
    }).catch(() => {
      if (active) setRecordData({ personId, state: 'error', tables: {} });
    });
    return () => { active = false; };
  }, [apiClient, loadRecords, personId, today]);

  function chooseCustomer(choice) {
    if (String(choice.id) !== String(personId)) setAttachments([]);
    setCustomer(choice);
  }

  async function submit(event) {
    event.preventDefault();
    if (picker || busy || !customer || !title.trim() || !description.trim() || !day || !clock) return;
    setBusy(true);
    setError('');
    const draft = { person_id: customer.id, title, description, date: day, time: clock, repeat };
    if (attachments.length !== originalAttachments.length ||
      attachments.some((choice) => !originalAttachments.some((record) => sameAttachment(choice, record)))) {
      draft.attachments = attachments;
    }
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
      data-picker-open={Boolean(picker)}
      onCancel={(event) => {
        event.preventDefault();
        if (picker) closePicker();
        else if (!busy) onClose();
      }}
      onClick={(event) => { if (event.target === dialog.current && !busy) onClose(); }}>
      <form onSubmit={submit} className="schedule-call-form">
        <div className="schedule-call-header">
          <h2 id={labelId} ref={headingRef} tabIndex={-1}>{task ? 'Edit scheduled call' : 'Schedule call'}</h2>
          <button type="button" className="task-icon-button" aria-label="Close" disabled={busy} onClick={onClose}><X size={16} /></button>
        </div>
        <div className="schedule-call-fields schedule-call-customer-fields">
          <div>
            <span className="schedule-call-label">Customer</span>
            <div className="schedule-desktop-customer">
              <CustomerPicker apiClient={apiClient} value={customer} onChange={chooseCustomer} />
            </div>
            <button ref={pickerTrigger} type="button" className="sb-mobile-insert-variable schedule-mobile-record-trigger"
              data-selected={Boolean(customer)} aria-expanded={Boolean(picker)}
              aria-controls={picker ? pickerId : undefined} disabled={busy}
              onClick={() => (picker ? closePicker() : setPicker(customer ? 'records' : 'people'))}>
              {!customer && <Database size={14} aria-hidden="true" />}
              <span className="min-w-0 truncate">{customer?.name || 'Choose customer'}</span>
              {attachments.length > 0 && (
                <span className="schedule-record-trigger-tag"
                  style={{ '--table-color': RECORD_TABLES[attachments[0].kind]?.color || '#a1a1aa' }}>
                  {attachments.length === 1 ? (
                    <>
                      {RECORD_TABLES[attachments[0].kind]?.singular || 'Record'}
                      <span className="sr-only"> attached</span>
                    </>
                  ) : `${attachments.length} attached`}
                </span>
              )}
              <ChevronDown size={13} className="schedule-record-chevron" aria-hidden="true" />
            </button>
          </div>
        </div>
        <div className="schedule-call-lower">
          <div className="schedule-call-details" aria-hidden={picker ? true : undefined}>
            <div className="schedule-call-fields schedule-call-detail-fields">
              <label className="schedule-call-label">Task title
                <input className={`${fieldStyle} schedule-call-text-input font-normal text-zinc-300`} maxLength={100} required value={title} onChange={(event) => setTitle(event.target.value)} />
              </label>
              <label className="schedule-call-label">
                <div className="schedule-call-prompt-label-row">
                  <span>Prompt</span>
                  {promptActions.length > 0 && (
                    <div className="custom-scrollbar schedule-call-prompt-presets" role="group" aria-label="Prompt suggestions">
                      {promptActions.map((action, index) => (
                        <React.Fragment key={action.label}>
                          {index > 0 && <span className="schedule-call-prompt-preset-divider" aria-hidden="true" />}
                          <button type="button" className="schedule-call-prompt-preset"
                            onClick={() => setDescription((current) => current.trim()
                              ? `${current.trim()}\n${action.prompt}` : action.prompt)}>
                            {action.label}
                          </button>
                        </React.Fragment>
                      ))}
                    </div>
                  )}
                </div>
                <textarea className={`${fieldStyle} schedule-call-text-input schedule-call-prompt-box font-normal text-zinc-300 placeholder:text-[13px] placeholder:text-zinc-700`} rows={2} maxLength={400} required value={description} placeholder={promptPlaceholder} onChange={(event) => setDescription(event.target.value)} />
              </label>
              <div className="schedule-call-when">
                <label className="schedule-call-label">Date
                  <span className="relative block schedule-call-native-field">
                    <input type="date" className={`${fieldStyle} task-date-input`} min={today}
                      required value={day} onInput={(event) => setDay(event.currentTarget.value)} />
                    <CalendarDays size={13} className="pointer-events-none absolute right-2.5 top-2.5 text-zinc-500" aria-hidden="true" />
                    <span className={`${fieldStyle} schedule-call-clock-value`} aria-hidden="true">
                      <span>{displayDay}</span><CalendarDays size={13} className="text-zinc-500" />
                    </span>
                  </span>
                </label>
                <label className="schedule-call-label">Time
                  <span className="relative block schedule-call-native-field">
                    <input type="time" className={fieldStyle} required value={clock} onInput={(event) => setClock(event.currentTarget.value)} />
                    <span className={`${fieldStyle} schedule-call-clock-value`} aria-hidden="true">
                      <span>{displayTime}</span><Clock size={13} />
                    </span>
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
          </div>
          {picker && (
            <ScheduleRecordPicker id={pickerId} step={picker} customer={customer} apiClient={apiClient} records={records}
              attachments={attachments} peopleCache={peopleCache.current} onClose={closePicker}
              onCustomerChange={() => setPicker('people')}
              onChooseCustomer={(choice) => {
                chooseCustomer(choice);
                setPicker('records');
              }}
              onRecordSelect={(choice) => setAttachments((current) => (
                current.some((record) => sameAttachment(record, choice))
                  ? current.filter((record) => !sameAttachment(record, choice))
                  : [...current, choice]
              ))} />
          )}
        </div>
      </form>
    </dialog>
  );
}

function TaskRow({ task, zone, history, enabled, busy, onAction }) {
  const [open, setOpen] = useState(false);
  const [menuPlacement, setMenuPlacement] = useState({ above: false, maxHeight: undefined });
  const close = useCallback(() => setOpen(false), []);
  const menu = useDismiss(open, close);
  const menuPanel = useRef(null);

  useLayoutEffect(() => {
    if (!open) return undefined;
    const anchor = menu.current;
    const panel = menuPanel.current;
    const scrollArea = anchor?.closest('.tasks-body');
    if (!scrollArea || !panel) return undefined;

    function placeMenu() {
      const bounds = scrollArea.getBoundingClientRect();
      const trigger = anchor.getBoundingClientRect();
      if (trigger.bottom <= bounds.top || trigger.top >= bounds.bottom) {
        close();
        return;
      }
      const edgeGap = 10; // 6px from the trigger and 4px from the scroll area edge.
      const roomAbove = Math.max(0, trigger.top - bounds.top - edgeGap);
      const roomBelow = Math.max(0, bounds.bottom - trigger.bottom - edgeGap);
      const menuHeight = panel.scrollHeight + panel.offsetHeight - panel.clientHeight;
      const above = roomBelow < menuHeight && roomAbove > roomBelow;
      setMenuPlacement({ above, maxHeight: Math.floor(above ? roomAbove : roomBelow) });
    }

    placeMenu();
    const observer = new ResizeObserver(placeMenu);
    observer.observe(scrollArea);
    scrollArea.addEventListener('scroll', placeMenu, { passive: true });
    return () => {
      observer.disconnect();
      scrollArea.removeEventListener('scroll', placeMenu);
    };
  }, [open, close, menu]);

  const instant = (history && task.history_at) || task.due_at;
  const time = new Intl.DateTimeFormat('en-US', { timeZone: zone, hour: 'numeric', minute: '2-digit' }).format(new Date(instant));
  let actions = [];
  if (task.kind === 'scenario') actions = [['edit', 'Edit'], ...(task.can_stop ? [['stop', 'Stop future runs']] : [])];
  else if (task.status === 'scheduled') actions = [['edit', 'Edit'], ['cancel', task.repeat === 'once' ? 'Cancel' : 'Cancel recurring call']];
  else if (enabled && ['failed', 'missed'].includes(task.status)) actions = [['retry', 'Retry now']];

  return (
    <li className="task-agenda-row">
      <div className="task-time-column">
        <time className="task-time" dateTime={instant}>{time}</time>
        <span className="task-time-status">{STATUS[task.status] || task.status}</span>
      </div>
      <div className="task-timeline" aria-hidden="true"><i style={{ background: STATUS_DOT_COLORS[task.status] }} /></div>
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
              <div ref={menuPanel} className="task-dropdown task-actions-menu"
                data-placement={menuPlacement.above ? 'above' : 'below'}
                style={{ maxHeight: menuPlacement.maxHeight }}>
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
  const [pending, setPending] = useState({});
  const [refresh, setRefresh] = useState(0);
  const taskCache = useRef(new Map());
  const dateTabs = useRef(null);
  const [dateIndicator, setDateIndicator] = useState({ left: 0, width: 0 });
  const [first, last] = range(today, view);
  const cacheKey = `${first}:${last}:${history}`;
  const update = () => setRefresh((version) => version + 1);

  useLayoutEffect(() => {
    const tabs = dateTabs.current;
    if (!tabs) return undefined;
    const updateIndicator = () => {
      const active = tabs.querySelector('button[aria-pressed="true"]');
      if (!active) return;
      const tabsRect = tabs.getBoundingClientRect();
      const activeRect = active.getBoundingClientRect();
      setDateIndicator({
        left: activeRect.left - tabsRect.left - tabs.clientLeft + tabs.scrollLeft,
        width: activeRect.width,
      });
    };
    updateIndicator();
    const observer = new ResizeObserver(updateIndicator);
    observer.observe(tabs);
    window.addEventListener('resize', updateIndicator);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', updateIndicator);
    };
  }, [view]);

  useEffect(() => {
    const tabs = dateTabs.current;
    const active = tabs?.querySelector('[aria-pressed="true"]');
    if (!tabs || !active) return;
    tabs.scrollLeft = Math.max(0, active.offsetLeft - (tabs.clientWidth - active.offsetWidth) / 2);
  }, [view]);

  useEffect(() => {
    if (!isActive) return undefined;
    let alive = true;
    const cached = taskCache.current.get(cacheKey);
    if (cached && refresh === 0) setData(cached);
    const load = async () => {
      try {
        const next = await apiClient.getTasks(first, last, history);
        if (!alive) return;
        const result = { ...next, first, last, history };
        taskCache.current.set(cacheKey, result);
        setData(result);
        setToday(next.today);
      } catch { }
    };
    if (!cached || refresh > 0) load();
    const timer = setInterval(load, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [apiClient, first, last, history, cacheKey, isActive, refresh]);

  const activeData = taskCache.current.get(cacheKey)
    || (data?.first === first && data?.last === last && data?.history === history ? data : null);
  const zone = activeData?.time_zone || 'UTC';
  const groups = useMemo(() => {
    const list = activeData?.tasks || [];
    const byDate = new Map();
    for (const task of history ? [...list].reverse() : list) {
      if (history ? (!task.history && (task.status === 'scheduled' || task.kind === 'scenario' && task.status === 'in_progress'))
        : (!includeCompleted && (task.history || !PENDING.has(task.status)))) continue;
      const day = calendarDay(new Date((history && task.history_at) || task.due_at), zone);
      if (!byDate.has(day)) byDate.set(day, []);
      byDate.get(day).push(task);
    }
    return [...byDate];
  }, [activeData, first, last, history, includeCompleted, zone]);

  async function act(action, task) {
    if (action === 'edit') {
      if (task.kind === 'scenario') {
        try { await onOpenScenario?.(task.scenario_id); }
        catch { }
      }
      else setModal({ task });
      return;
    }
    setPending((value) => ({ ...value, [task.id]: true }));
    try {
      if (action === 'stop') await apiClient.stopTaskScenario(task.scenario_id);
      if (action === 'cancel') await apiClient.cancelTaskCall(task.id, task.revision);
      if (action === 'retry') {
        const result = await apiClient.retryTaskCall(task.id, task.revision);
      }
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
            <span className="task-date-active-pill" aria-hidden="true"
              style={{ transform: `translateX(${dateIndicator.left}px)`, width: `${dateIndicator.width}px` }} />
            {DATE_OPTIONS.map(([id, label]) => <button key={id} type="button" aria-pressed={view === id}
              onClick={() => setView(id)}>{label}</button>)}
          </div>
        </div>
        <button type="button" className="task-schedule-button dashboard-neutral-button flex items-center gap-2 px-5 py-2.5 rounded-xl text-[11px] font-bold tracking-wider transition-all active:scale-95"
          onClick={() => setModal({ task: null })}><span>Schedule call</span></button>
      </div>
      <div className="tasks-body" role="region" aria-label="Task list" tabIndex={groups.length ? 0 : undefined}>
        {groups.map(([day, tasks]) => (
          <section key={day} className="task-day">
            <h2>
              {day === today ? 'Today · ' : day === shiftDay(today, 1) ? 'Tomorrow · ' : ''}
              <span className="task-day-date">{dateLabel(day, { month: 'long', day: 'numeric' })}</span>
            </h2>
            <ol>{tasks.map((task) => <TaskRow key={`${task.kind}:${task.id}`} task={task} zone={zone}
              history={history} enabled={activeData.dispatch_enabled} busy={pending[task.id]} onAction={act} />)}</ol>
          </section>
        ))}
        {!groups.length && <div className="tasks-empty-container" role="status">
          {!activeData
            ? <CubePreloader size={22} />
            : <p className="tasks-empty-title">{history
              ? `No tasks for ${DATE_OPTIONS.find(([id]) => id === view)?.[1].toLowerCase()}.`
              : `No upcoming tasks for ${DATE_OPTIONS.find(([id]) => id === view)?.[1].toLowerCase()}.`}</p>}
        </div>}
      </div>
      {modal && <ScheduleCallDialog task={modal.task} apiClient={apiClient} today={today}
        timeZone={zone} onClose={() => setModal(null)} onSaved={() => {
          setModal(null);
          update();
        }} />}
    </main>
  );
}
