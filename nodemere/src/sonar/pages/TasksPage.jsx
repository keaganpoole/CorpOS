import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { CalendarDays, Check, ChevronDown, ChevronRight, Clock, CreditCard, Database, Ellipsis, Repeat2, Search, User, X } from 'lucide-react';
import { api } from '../lib/api';
import { APPOINTMENT_STATUS_COLORS } from '../lib/appointmentSchema';
import CubePreloader from '../components/CubePreloader';
import { useMediaQuery } from '../hooks/useDashboardViewport';
import useInstrumentTilt from '../hooks/useInstrumentTilt';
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
const SCHEDULE_PROMPT_LIMIT = 400;
const SCHEDULE_DROP_IN_PRIORITY = [
  'confirm', 'reminder', 'reschedule', 'missing-information',
  'thank-you', 'check-in', 'rebook', 'feedback', 'google-review',
];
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
    status: appointment.status,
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
    name: invoice ? ['Invoice', amount].filter(Boolean).join(' · ') : amount,
    detail: [created, status].filter(Boolean).join(' · '),
    selectedDetail: invoice ? undefined : created,
  };
}

function sameAttachment(a, b) {
  return (a?.kind === b?.kind && String(a?.id) === String(b?.id));
}

function schedulePromptActions(templates, attachments, appointments) {
  const statuses = attachments.map(({ id }) => appointments.find((item) => String(item.id) === String(id))?.status);
  if (statuses.some((status) => !status)) return [];
  return SCHEDULE_DROP_IN_PRIORITY
    .map((key) => templates.find((template) => template.key === key))
    .filter((template) => template && statuses.every((status) => template.statuses.includes(status)));
}

function appendSchedulePrompt(current, prompt) {
  return current.trim() ? `${current.trimEnd()}\n${prompt}` : prompt;
}

function SchedulePromptSuggestions({ actions, description, setDescription }) {
  const strip = useRef(null);
  const measure = useRef(null);
  const [visibleCount, setVisibleCount] = useState(0);

  useLayoutEffect(() => {
    const container = strip.current;
    const ruler = measure.current;
    const update = () => {
      let width = 0;
      let count = 0;
      for (const item of ruler.children) {
        width += item.getBoundingClientRect().width;
        if (width > container.clientWidth) break;
        count += 1;
      }
      setVisibleCount(count);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(container);
    observer.observe(ruler);
    return () => observer.disconnect();
  }, [actions]);

  const renderAction = (action, index, measuring = false) => (
    <span key={action.key} className="schedule-call-prompt-action">
      {index > 0 && <span className="schedule-call-prompt-preset-divider" aria-hidden="true" />}
      {measuring ? <span className="schedule-call-prompt-preset">{action.name}</span> : (
        <button type="button" className="schedule-call-prompt-preset"
          disabled={appendSchedulePrompt(description, action.prompt).length > SCHEDULE_PROMPT_LIMIT}
          onClick={() => setDescription((current) => {
            const next = appendSchedulePrompt(current, action.prompt);
            return next.length <= SCHEDULE_PROMPT_LIMIT ? next : current;
          })}>
          {action.name}
        </button>
      )}
    </span>
  );

  return (
    <div ref={strip} className="schedule-call-prompt-presets" role="group" aria-label="Prompt suggestions">
      <div ref={measure} className="schedule-call-prompt-measure" aria-hidden="true">
        {actions.map((action, index) => renderAction(action, index, true))}
      </div>
      {actions.slice(0, visibleCount).map((action, index) => renderAction(action, index))}
    </div>
  );
}

function cachePickerValue(cache, key, value, limit) {
  if (cache.has(key)) cache.delete(key);
  cache.set(key, value);
  while (cache.size > limit) cache.delete(cache.keys().next().value);
}

function SchedulePickerLoading({ label }) {
  return (
    <div className="schedule-picker-loading" role="status">
      <p className="sb-vars-empty">{label}</p>
      <div className="schedule-picker-loading-rows" aria-hidden="true">
        <span /><span /><span />
      </div>
    </div>
  );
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
    : choices.filter(({ id }) => isSelected(id)).map(({ name, detail, selectedDetail }) => (
      [name, selectedDetail ?? detail].filter(Boolean).join(' · ')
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
        {state === 'loading' ? <SchedulePickerLoading label="Loading…" /> : state === 'error' || !visibleChoices.length ? (
          <p className="sb-vars-empty" role="status">
            {state === 'error' ? `Could not load ${table.toLowerCase()}.`
              : `No matching ${table.toLowerCase()}.`}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function ScheduleRecordPicker({
  id, step, customer, attachments, apiClient, records, peopleCache, onCustomerChange, onChooseCustomer, onRecordSelect, onClose, isCompact,
}) {
  const titleId = useId();
  const isPeople = step === 'people';
  const heading = isPeople ? 'Choose customer' : 'Customer records';
  const changeCustomer = useRef(null);
  const paneRef = useRef(null);
  useInstrumentTilt(paneRef, !isCompact);
  useEffect(() => {
    if (!isPeople || !isCompact) changeCustomer.current?.focus();
  }, [isPeople, isCompact]);

  return (
    <section ref={paneRef} id={id} className="sb-variables-pane schedule-record-picker" aria-labelledby={titleId}>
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
        {!isPeople && !Object.keys(records.tables).length && (records.state === 'loading' ? (
          <SchedulePickerLoading label={`Loading ${customer?.name?.split(/\s+/)[0] || 'customer'}'s records…`} />
        ) : (
          <p className="sb-vars-empty" role="status">
            {records.state === 'error'
              ? 'Could not load customer records.' : 'No records to attach for this customer.'}
          </p>
        ))}
      </div>
      {!isPeople && (
        <footer className="schedule-call-footer">
          <button type="button" className="task-primary-button" onClick={onClose}>Done</button>
        </footer>
      )}
    </section>
  );
}

const REPEAT_OPTIONS = [['once', 'Once'], ['daily', 'Daily'], ['weekly', 'Weekly']];
const SCHEDULE_PICKER_DRAWER_QUERY = '(max-width: 839px), (max-width: 1023px) and (orientation: portrait), (pointer: coarse) and (orientation: portrait)';

function ScheduleRepeatPicker({ value, onChange, disabled }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const ref = useDismiss(open, close);
  const trigger = useRef(null);
  const labelId = useId();
  const valueId = useId();
  const menuId = useId();
  const reducedMotion = useReducedMotion();
  const menuTransition = { opacity: 0, y: -4, scale: 0.96 };

  useLayoutEffect(() => {
    if (open) ref.current?.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true });
  }, [open, ref]);

  function moveFocus(event) {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    const options = Array.from(event.currentTarget.querySelectorAll('[role="option"]'));
    const index = options.indexOf(event.target);
    if (index < 0) return;
    event.preventDefault();
    const last = options.length - 1;
    if (event.key === 'Home') options[0].focus();
    else if (event.key === 'End') options[last].focus();
    else if (event.key === 'ArrowDown') options[index === last ? 0 : index + 1].focus();
    else options[index === 0 ? last : index - 1].focus();
  }

  return (
    <div ref={ref} className="relative" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) close();
    }}>
      <span id={labelId} className="schedule-call-label mb-[5px]">Repeat</span>
      <div className="relative">
        <button ref={trigger} type="button" disabled={disabled} aria-haspopup="listbox"
          aria-expanded={open} aria-controls={open ? menuId : undefined}
          aria-labelledby={`${labelId} ${valueId}`}
          className="schedule-repeat-trigger w-full inline-flex min-h-[34px] items-center justify-between gap-1.5 rounded-lg border border-white/[0.08] bg-[#ffffff0a] px-2.5 py-1 text-[10px] font-semibold tracking-[-0.02em] text-zinc-300"
          onClick={() => setOpen(!open)}
          onKeyDown={(event) => {
            if (!open && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
              event.preventDefault();
              setOpen(true);
            }
          }}>
          <span id={valueId}>{REPEAT_OPTIONS.find(([option]) => option === value)?.[1] || 'Once'}</span>
          <ChevronDown size={13} className="text-zinc-500" aria-hidden="true" />
        </button>
        <AnimatePresence>
          {open && (
            <motion.div id={menuId} role="listbox" aria-labelledby={labelId} onKeyDown={moveFocus}
              initial={reducedMotion ? false : menuTransition}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={reducedMotion ? undefined : menuTransition}
              className="absolute inset-x-0 bottom-[calc(100%_+_6px)] z-20 overflow-hidden rounded-xl border border-white/[0.08] bg-[var(--schedule-call-background)] py-1 shadow-[0_10px_28px_rgba(0,0,0,0.48)]">
              {REPEAT_OPTIONS.map(([option, label], index) => (
                <motion.button key={option} type="button" role="option" tabIndex={-1} aria-selected={option === value}
                  initial={reducedMotion ? false : { opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={reducedMotion ? undefined : { delay: (index + 1) * 0.02 }}
                  onClick={() => {
                    onChange(option);
                    close();
                    trigger.current?.focus({ preventScroll: true });
                  }}
                  className={`flex w-full items-center gap-2 px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] hover:bg-white/[0.06] focus-visible:bg-white/[0.06] ${option === value ? 'text-white' : 'text-zinc-400'}`}>
                  {label}
                  {option === value && <Check size={11} className="ml-auto text-white" aria-hidden="true" />}
                </motion.button>
              ))}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

function ScheduleCallDialog({ task, onClose, onSaved, apiClient, today, timeZone }) {
  const isCompact = useMediaQuery(SCHEDULE_PICKER_DRAWER_QUERY);
  const dialog = useRef(null);
  const headingRef = useRef(null);
  const [requestId] = useState(() => crypto.randomUUID());
  const [customer, setCustomer] = useState(task ? { id: task.person_id, name: task.customer_name || 'Selected customer' } : null);
  const originalAttachments = task?.attachments ?? (task?.attachment ? [task.attachment] : []);
  const [attachments, setAttachments] = useState(originalAttachments);
  const [picker, setPicker] = useState(null);
  const [recordData, setRecordData] = useState(null);
  const [dropInTemplates, setDropInTemplates] = useState(null);
  const peopleCache = useRef(new Map());
  const recordsCache = useRef(new Map());
  const pickerId = useId();
  const pickerTrigger = useRef(null);
  const closePicker = () => {
    setPicker(null);
    pickerTrigger.current?.focus();
  };

  const personId = customer?.id;
  const attachedKinds = [...new Set(attachments.map((attachment) => attachment.kind))];
  const hasAppointmentAttachments = attachedKinds.length === 1 && attachedKinds[0] === 'appointments';
  const loadRecords = picker === 'records' || hasAppointmentAttachments;
  const records = recordData && recordData.personId === personId
    ? recordData : { state: 'loading', tables: {} };
  const appointmentChoices = records.tables.appointments;
  const promptActions = useMemo(() => (
    hasAppointmentAttachments && dropInTemplates?.length && appointmentChoices
      ? schedulePromptActions(dropInTemplates, attachments, appointmentChoices)
      : []
  ), [hasAppointmentAttachments, dropInTemplates, attachments, appointmentChoices]);
  const [title, setTitle] = useState(task?.title || '');
  const [description, setDescription] = useState(task?.description || '');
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
    if (!hasAppointmentAttachments || dropInTemplates !== null) return undefined;
    let active = true;
    apiClient.getDropInTemplates().then(({ items }) => {
      if (active) setDropInTemplates(items);
    }).catch(() => {
      if (active) setDropInTemplates([]);
    });
    return () => { active = false; };
  }, [apiClient, hasAppointmentAttachments, dropInTemplates]);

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

  const recordPicker = picker && (
    <ScheduleRecordPicker id={pickerId} step={picker} customer={customer} apiClient={apiClient} records={records}
      attachments={attachments} peopleCache={peopleCache.current} onClose={closePicker} isCompact={isCompact}
      onCustomerChange={() => setPicker('people')}
      onChooseCustomer={(choice) => {
        chooseCustomer(choice);
        setPicker('records');
      }}
      onRecordSelect={(choice) => setAttachments((current) => (
        current.some((record) => sameAttachment(record, choice))
          ? current.filter((record) => !sameAttachment(choice, record))
          : [...current, choice]
      ))} />
  );

  return (
    <dialog ref={dialog} aria-labelledby={labelId} className="schedule-call-dialog"
      data-picker-layout={isCompact ? 'drawer' : 'side'}
      data-picker-open={Boolean(picker)}
      onCancel={(event) => {
        event.preventDefault();
        if (picker) closePicker();
        else if (!busy) onClose();
      }}
      onClick={(event) => { if (event.target === dialog.current && !busy) onClose(); }}>
      {!isCompact && recordPicker}
      <form onSubmit={submit} className="schedule-call-form">
        <div className="schedule-call-header">
          <h2 id={labelId} ref={headingRef} tabIndex={-1}>{task ? 'Edit scheduled call' : 'Schedule call'}</h2>
          <button type="button" className="task-icon-button" aria-label="Close" disabled={busy} onClick={onClose}><X size={16} /></button>
        </div>
        <div className="schedule-call-fields schedule-call-customer-fields">
          <div>
            <span className="schedule-call-label">Customer</span>
            <button ref={pickerTrigger} type="button"
              className={isCompact ? 'sb-mobile-insert-variable schedule-mobile-record-trigger' : 'task-select-trigger schedule-desktop-record-trigger'}
              data-selected={Boolean(customer)} aria-expanded={Boolean(picker)}
              aria-controls={picker ? pickerId : undefined} disabled={busy}
              onClick={() => (picker ? closePicker() : setPicker(customer ? 'records' : 'people'))}>
              {!customer && <Database size={14} aria-hidden="true" />}
              <span className="min-w-0 truncate">{customer?.name || 'Choose customer'}</span>
              {attachments.length > 0 && (
                <span className="schedule-record-trigger-tag"
                  style={{ '--table-color': attachedKinds.length > 1 ? '#a1a1aa' : RECORD_TABLES[attachedKinds[0]]?.color || '#a1a1aa' }}>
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
          <div className="schedule-call-details" aria-hidden={isCompact && picker ? true : undefined}>
            <div className="schedule-call-fields schedule-call-detail-fields">
              <label className="schedule-call-label">Task title
                <input className={`${fieldStyle} schedule-call-text-input font-normal text-zinc-300`} maxLength={100} required value={title} onChange={(event) => setTitle(event.target.value)} />
              </label>
              <div className="schedule-call-label">
                <div className="schedule-call-prompt-label-row">
                  <label htmlFor={`${labelId}-prompt`}>Prompt</label>
                  {promptActions.length > 0 && <SchedulePromptSuggestions actions={promptActions}
                    description={description} setDescription={setDescription} />}
                </div>
                <textarea id={`${labelId}-prompt`} className={`${fieldStyle} schedule-call-text-input schedule-call-prompt-box font-normal text-zinc-300 placeholder:text-[13px] placeholder:text-zinc-700`} rows={2} maxLength={SCHEDULE_PROMPT_LIMIT} required value={description} placeholder="Tell your receptionist what to accomplish on this call." onChange={(event) => setDescription(event.target.value)} />
              </div>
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
              <ScheduleRepeatPicker value={repeat} onChange={setRepeat} disabled={busy} />
              {error && <p role="alert" className="m-0 text-[12px] text-rose-300">{error}</p>}
            </div>
            <footer className="schedule-call-footer">
              <button type="button" className="task-cancel-button" onClick={onClose} disabled={busy}>Cancel</button>
              <button type="submit" className="task-primary-button" disabled={Boolean(picker) || busy || !customer || !title.trim() || !description.trim() || !day || !clock}>
                {busy ? 'Saving…' : task ? 'Save changes' : 'Schedule call'}
              </button>
            </footer>
          </div>
          {isCompact && recordPicker}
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
