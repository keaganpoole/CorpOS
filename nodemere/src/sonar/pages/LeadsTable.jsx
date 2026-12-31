import React, { useState, useRef, useEffect, useLayoutEffect, useCallback, useMemo } from 'react';
import MobileRecords from '../components/MobileRecords';
import MobileSheet from '../components/MobileSheet';
import useDashboardViewport from '../hooks/useDashboardViewport';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Search, Plus, ChevronUp, ChevronDown, ChevronLeft, ChevronRight, Filter, X, Building2, Check, GripVertical, Settings2, Wand2, RefreshCw,
  User, Phone, Mail, Flag, Compass, Clock, Tag, Search as SearchIcon, FileText, Activity,
  Users, MapPin, Map as MapIcon, Shield, DollarSign, Target, Navigation, Type, Hash, CalendarDays, Trash2,
  ToggleLeft, Repeat, Wrench, Briefcase, Factory, TrendingUp, Globe, Calendar, MessageSquare, Gauge,
  Star, Heart, Zap, Award, Bookmark, Layers, Database, Cpu, Settings, Package, Truck, BarChart3, PieChart, Wifi, Anchor, Aperture, Download,
} from 'lucide-react';
import toast from 'react-hot-toast';
import {
  TABLE_COLUMNS, SOURCE_OPTIONS, CONTACT_METHOD_OPTIONS,
  CALL_STATUS_OPTIONS, PAYMENT_STATUS_OPTIONS, formatTimestamp, formatCurrency,
  normalizeOptionValue, getFieldDef,
} from '../lib/leadSchema';
import {
  DEFAULT_FIELD_CONFIG, fetchBusinessFieldConfig, loadFieldConfig, migrateLegacyFieldConfig,
  saveFieldConfig, loadColorbarRules, saveColorbarRules, evaluateColorbar,
} from '../lib/fieldConfig';
import {
  CUSTOM_FIELD_TYPES, SPECIAL_FIELD_TYPES, createCustomField, fetchCustomFields, getCustomValue,
  isCustomFieldKey, setCustomFieldValue, updateCustomField, updateCustomFieldPositions, deleteCustomField,
} from '../lib/customFields';
import { api } from '../lib/api';
import FieldSettingsModal from './FieldSettingsModal';
import ColorbarConfigModal from './ColorbarConfigModal';
import CubePreloader from '../components/CubePreloader';
import PersonDocumentsModal from '../components/PersonDocumentsModal';
import ImportPeopleModal from './ImportPeopleModal';

const ICONS = {
  building: Building2, user: User, briefcase: Briefcase, factory: Factory,
  flag: Flag, compass: Compass, target: Target, 'dollar-sign': DollarSign,
  'trending-up': TrendingUp, mail: Mail, phone: Phone, globe: Globe,
  'map-pin': MapPin, map: MapIcon, calendar: Calendar, clock: Clock,
  'message-square': MessageSquare, search: SearchIcon, 'file-text': FileText, gauge: Gauge,
  star: Star, heart: Heart, zap: Zap, shield: Shield, award: Award,
  bookmark: Bookmark, tag: Tag, layers: Layers, database: Database, cpu: Cpu,
  settings: Settings, wrench: Wrench, package: Package, truck: Truck, users: Users,
  'bar-chart': BarChart3, 'pie-chart': PieChart, activity: Activity, wifi: Wifi,
  anchor: Anchor, aperture: Aperture, repeat: Repeat, navigation: Navigation,
};

const FIELD_TYPE_ICONS = {
  boolean: ToggleLeft,
  text: Type,
  number: Hash,
  date: CalendarDays,
  docs: FileText,
};

const LOCKED_SYSTEM_COLUMNS = new Set(['do_not_call']);
const ZONE_META_KEY = '__zones';
const COLUMN_ORDER_META_KEY = '__column_order';
const EMPTY_DEFAULT_ZONES = [];
const ZONE_SWATCHES = ['var(--brandGradientStart)', '#3b82f6', '#6366f1', '#8b5cf6', '#d946ef', '#f43f5e', '#f97316', '#f59e0b', '#10b981', '#14b8a6'];
const isZoneEligibleColumn = (col) => Boolean(col?.label) && col.id !== 'select' && col.id !== 'avatar';
const isColumnLocked = (column, fieldConfig = {}) => Boolean(column?.locked || LOCKED_SYSTEM_COLUMNS.has(column?.id) || fieldConfig[column?.id]?.locked);
const isColumnHidden = (column, fieldConfig = {}) => !isColumnLocked(column, fieldConfig) && Boolean(fieldConfig[column?.id]?.hidden);
const sanitizeColorbarRuleList = (rules = []) => (
  (Array.isArray(rules) ? rules : [])
    .filter((rule) => rule && typeof rule === 'object')
    .map((rule) => ({
      ...rule,
      conditions: Array.isArray(rule.conditions)
        ? rule.conditions.filter((condition) => condition && typeof condition === 'object' && condition.field)
        : [],
    }))
    .filter((rule) => rule.conditions.length > 0)
);

const getSavedZones = (config) => {
  if (!Array.isArray(config?.[ZONE_META_KEY])) return [];
  return config[ZONE_META_KEY]
    .filter((zone) => zone && typeof zone.startColumnId === 'string' && typeof zone.endColumnId === 'string')
    .map((zone) => ({
      id: zone.id || `zone_${zone.startColumnId}_${zone.endColumnId}`,
      startColumnId: zone.startColumnId,
      endColumnId: zone.endColumnId,
      color: typeof zone.color === 'string' ? zone.color : ZONE_SWATCHES[1],
    }));
};

const assignZoneLanes = (zones) => {
  const laneEnds = [];
  return zones
    .slice()
    .sort((a, b) => (a.startIndex - b.startIndex) || (a.endIndex - b.endIndex))
    .map((zone) => {
      let lane = laneEnds.findIndex((endIndex) => zone.startIndex > endIndex);
      if (lane === -1) {
        lane = laneEnds.length;
        laneEnds.push(zone.endIndex);
      } else {
        laneEnds[lane] = zone.endIndex;
      }
      return { ...zone, lane, top: 3 + (lane * 7) };
    });
};

const ZoneColorPalette = ({ position, activeColor, onPreviewColor, onClearPreview, onSelect, onDelete, onClose }) => {
  if (!position) return null;
  return createPortal(
    <div
      className="fixed z-[260]"
      style={{ left: position.left, top: position.top - 52, transform: 'translateX(-50%)', fontFamily: "'Inter', sans-serif" }}
      data-zone-palette="true"
      onClick={(event) => event.stopPropagation()}
    >
      <motion.div
        initial={{ opacity: 0, y: 6, scale: 0.96 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 6, scale: 0.96 }}
        transition={{ duration: 0.16, ease: 'easeOut' }}
        className="rounded-2xl border border-white/[0.08] bg-[#0b0b0d] p-2 shadow-[0_20px_80px_rgba(0,0,0,0.45)] backdrop-blur-xl"
      >
        <div className="flex items-center gap-1.5">
          <span className="h-5 w-5 shrink-0 opacity-0" aria-hidden="true" />
          {ZONE_SWATCHES.map((color) => {
            const isActive = color === activeColor;
            return (
              <button
                key={color}
                type="button"
                onMouseEnter={() => onPreviewColor(color)}
                onMouseLeave={onClearPreview}
                onClick={() => {
                  onSelect(color);
                  onClose();
                }}
                className={`relative h-5 w-5 rounded-full border transition-all ${isActive ? 'border-white/70 scale-105' : 'border-white/10 hover:border-white/30 hover:scale-105'}`}
                style={{ backgroundColor: color, boxShadow: isActive ? `0 0 0 1px ${color}, 0 0 18px ${color}55` : `0 0 12px ${color}22` }}
                aria-label={`Select zone color ${color}`}
              >
                {isActive && <span className="absolute inset-[4px] rounded-full border border-white/80" />}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => {
              onDelete();
              onClose();
            }}
            onMouseEnter={onClearPreview}
            className="flex h-5 w-5 items-center justify-center text-zinc-500 transition-all hover:text-rose-400"
            aria-label="Delete zone"
          >
            <Trash2 size={11} />
          </button>
        </div>
      </motion.div>
    </div>,
    document.body,
  );
};

const InlineText = ({ value, onSave, placeholder = '', className = '' }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value || '');
  const ref = useRef(null);
  const finishedRef = useRef(false);
  useEffect(() => { if (editing) ref.current?.focus(); }, [editing]);
  useEffect(() => { if (!editing) setDraft(value || ''); }, [value, editing]);
  const startEditing = () => { finishedRef.current = false; setEditing(true); };
  const save = () => {
    if (finishedRef.current) return;
    finishedRef.current = true;
    setEditing(false);
    const nextValue = draft.trim() || null;
    if (nextValue !== (value || null)) onSave(nextValue);
  };
  return editing ? (
    <input ref={ref} value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={save}
      onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') { finishedRef.current = true; setEditing(false); } }}
      onClick={(e) => e.stopPropagation()}
      className="w-full min-w-[60px] rounded-lg border border-white/[0.08] bg-white/[0.06] px-2 py-1 text-[12px] text-white transition-colors focus:border-white/[0.14] focus:!outline-none" />
  ) : (
    <span
      tabIndex={0}
      onFocus={startEditing}
      onClick={(e) => { e.stopPropagation(); startEditing(); }}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') startEditing(); }}
      className={`inline-flex w-full min-w-[60px] cursor-pointer hover:text-white transition-colors ${className}`}>
      {value || (
        placeholder
          ? <span className="text-zinc-700 italic">{placeholder}</span>
          : <span className="invisible">edit</span>
      )}
    </span>
  );
};

const TextPreview = ({ value, children, onlyTruncated = false }) => {
  const [position, setPosition] = useState(null);
  const timer = useRef(null);
  const preview = useRef(null);
  const cancel = () => clearTimeout(timer.current);
  const hide = () => { cancel(); setPosition(null); };
  const leave = () => { cancel(); timer.current = setTimeout(hide, 140); };
  const show = (event) => {
    if (event.pointerType !== 'mouse' || !value) return;
    cancel();
    const anchor = event.currentTarget;
    timer.current = setTimeout(() => {
      if (!anchor.isConnected || !anchor.matches(':hover')) return;
      const cell = anchor.firstElementChild;
      if (onlyTruncated && (!cell || cell.scrollWidth <= cell.clientWidth)) return;
      const rect = anchor.getBoundingClientRect();
      const width = Math.min(420, document.documentElement.clientWidth - 24);
      const below = window.innerHeight - rect.bottom - 18;
      const above = rect.top - 18;
      const openAbove = below < 240 && above > below;
      setPosition({
        width,
        left: Math.max(12, Math.min(rect.left, document.documentElement.clientWidth - width - 12)),
        maxHeight: Math.min(320, openAbove ? above : below),
        ...(openAbove ? { bottom: window.innerHeight - rect.top + 6 } : { top: rect.bottom + 6 }),
      });
    }, 500);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!position) return;
    const dismiss = (event) => {
      if (event.type === 'keydown' && event.key !== 'Escape') return;
      if (event.type === 'scroll' && preview.current?.contains(event.target)) return;
      clearTimeout(timer.current);
      setPosition(null);
    };
    window.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    window.addEventListener('keydown', dismiss);
    return () => {
      window.removeEventListener('scroll', dismiss, true);
      window.removeEventListener('resize', dismiss);
      window.removeEventListener('keydown', dismiss);
    };
  }, [position]);
  return <>
    <div className="w-full min-w-0" onPointerEnter={show} onPointerLeave={leave}
      onClickCapture={hide} onFocusCapture={hide}>
      {children}
    </div>
    {position && value && createPortal(
      <div ref={preview} role="tooltip" style={position} onPointerEnter={cancel} onPointerLeave={leave}
        className="custom-scrollbar fixed z-[280] overflow-auto overscroll-contain whitespace-pre-wrap rounded-xl border border-white/[0.08] bg-[#0a0a0a] px-3 py-2.5 text-[13px] leading-[1.5] text-zinc-300 shadow-[0_10px_28px_rgba(0,0,0,0.48)] [overflow-wrap:anywhere]">
        {value}
      </div>, document.body,
    )}
  </>;
};

const InlineNotes = ({ value, onSave }) => {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value || '');
  useEffect(() => { if (!open) setDraft(value || ''); }, [value, open]);
  const close = () => { setOpen(false); setDraft(value || ''); };
  const save = () => {
    setOpen(false);
    const next = draft.trim() || null;
    if (next !== (value || null)) onSave(next);
  };
  return <>
    <TextPreview value={value}>
      <button type="button" onClick={(event) => { event.stopPropagation(); setOpen(true); }}
        aria-label={value || 'Add notes'}
        className="block h-4 w-full truncate text-left text-[11px] leading-4 text-zinc-400 hover:text-zinc-200">
        {value || <span className="text-zinc-700">Add notes</span>}
      </button>
    </TextPreview>
    {open && createPortal(
      <div className="fixed inset-0 z-[320] flex items-center justify-center bg-black/70 p-4" onClick={close}>
        <section role="dialog" aria-modal="true" aria-labelledby="people-notes-title"
          className="w-full max-w-xl rounded-2xl border border-white/[0.06] bg-[#0d0d0f] p-5 shadow-[0_40px_80px_rgba(0,0,0,0.9)]"
          onClick={(event) => event.stopPropagation()}>
          <h2 id="people-notes-title" className="mb-3 text-sm font-semibold text-white">Notes</h2>
          <textarea autoFocus rows={8} value={draft} onChange={(event) => setDraft(event.target.value)}
            className="w-full resize-y rounded-xl border border-white/[0.06] bg-black/40 p-3 text-sm leading-[22px] text-white outline-none focus:border-white/[0.18]" />
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" onClick={close} className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2 text-xs text-zinc-500 hover:text-white">Cancel</button>
            <button type="button" onClick={save} className="rounded-lg bg-white px-3 py-2 text-xs font-semibold text-black hover:bg-zinc-200">Save notes</button>
          </div>
        </section>
      </div>, document.body,
    )}
  </>;
};

const InlineCurrency = ({ value, onSave }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const ref = useRef(null);
  useEffect(() => { if (editing) ref.current?.focus(); }, [editing]);
  const save = () => {
    setEditing(false);
    const num = parseFloat(String(draft).replace(/[^0-9.]/g, ''));
    onSave(draft === '' || Number.isNaN(num) ? null : num);
  };
  return editing ? (
    <div className="relative" onClick={(e) => e.stopPropagation()}>
      <span className="absolute left-2 top-1/2 -translate-y-1/2 text-[12px] font-semibold tracking-[-0.02em] text-zinc-500">$</span>
      <input ref={ref} value={draft} onChange={(e) => setDraft(e.target.value.replace(/[^0-9.]/g, ''))}
        onBlur={save} onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false); }}
        className="w-[110px] rounded-lg border border-white/[0.08] bg-white/[0.06] pl-6 pr-2 py-1 text-[12px] text-white transition-colors focus:border-white/[0.14] focus:!outline-none" />
    </div>
  ) : (
    <span onClick={(e) => { e.stopPropagation(); setEditing(true); }} className="block w-full cursor-pointer hover:text-white transition-colors tabular-nums">
      {value == null || value === '' ? '' : `$${Number(value).toLocaleString('en-US', { maximumFractionDigits: 0 })}`}
    </span>
  );
};

const InlineNumber = ({ value, onSave, min = null, max = null }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const ref = useRef(null);
  useEffect(() => {
    if (editing) setDraft(value == null ? '' : String(value));
  }, [editing, value]);
  useEffect(() => { if (editing) ref.current?.focus(); }, [editing]);
  const save = () => {
    setEditing(false);
    if (draft === '') return onSave(null);
    const num = parseInt(draft, 10);
    if (Number.isNaN(num)) return;
    const lowerBounded = Number.isFinite(min) ? Math.max(num, min) : num;
    const bounded = Number.isFinite(max) ? Math.min(lowerBounded, max) : lowerBounded;
    onSave(bounded);
  };
  return editing ? (
    <input ref={ref} value={draft} onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ''))}
      onBlur={save} onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false); }}
      onClick={(e) => e.stopPropagation()} className="w-[70px] rounded-lg border border-white/[0.08] bg-white/[0.06] px-2 py-1 text-left text-[12px] text-white transition-colors focus:border-white/[0.14] focus:!outline-none" />
  ) : (
    <span
      tabIndex={0}
      onFocus={() => { setDraft(value ?? ''); setEditing(true); }}
      onClick={(e) => { e.stopPropagation(); setDraft(value ?? ''); setEditing(true); }}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setDraft(value ?? ''); setEditing(true); } }}
      className="inline-flex w-full min-w-[60px] cursor-pointer hover:text-white transition-colors text-[12px] text-zinc-400"
    >
      {value == null || value === '' ? <span className="invisible">0</span> : value}
    </span>
  );
};

const InlineDate = ({ value, onSave }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const ref = useRef(null);
  useEffect(() => {
    if (!editing) return undefined;
    const frame = requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.showPicker?.();
    });
    return () => cancelAnimationFrame(frame);
  }, [editing]);
  const toLocal = (iso) => iso ? new Date(iso).toISOString().slice(0, 16) : '';
  const save = () => { setEditing(false); onSave(draft ? new Date(draft).toISOString() : null); };
  return (
    <div className="relative block w-full">
      <span
        onClick={(e) => { e.stopPropagation(); setDraft(toLocal(value)); setEditing(true); }}
        className="block w-full cursor-pointer hover:text-white transition-colors text-[12px] text-zinc-400"
      >
        {formatTimestamp(value)}
      </span>
      {editing && (
        <input
          ref={ref}
          type="datetime-local"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={save}
          onKeyDown={(e) => { if (e.key === 'Escape') setEditing(false); }}
          onClick={(e) => e.stopPropagation()}
          className="absolute left-0 top-full mt-1 h-px w-px opacity-0 pointer-events-none focus:outline-none [color-scheme:dark]"
          tabIndex={-1}
          aria-hidden="true"
        />
      )}
    </div>
  );
};

const InlineDateOnly = ({ value, onSave }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const ref = useRef(null);
  useEffect(() => {
    if (!editing) return undefined;
    const frame = requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.showPicker?.();
    });
    return () => cancelAnimationFrame(frame);
  }, [editing]);
  const save = () => { setEditing(false); onSave(draft || null); };
  const formatted = value
    ? new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    : '';
  return (
    <div className="relative block w-full">
      <span
        onClick={(e) => { e.stopPropagation(); setDraft(value || ''); setEditing(true); }}
        className="block w-full cursor-pointer hover:text-white transition-colors text-[12px] text-zinc-400"
      >
        {formatted || <span className="invisible">.</span>}
      </span>
      {editing && (
        <input
          ref={ref}
          autoFocus
          type="date"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={save}
          onKeyDown={(e) => { if (e.key === 'Escape') setEditing(false); }}
          onClick={(e) => e.stopPropagation()}
          className="absolute left-0 top-full mt-1 h-px w-px opacity-0 pointer-events-none focus:outline-none [color-scheme:dark]"
          tabIndex={-1}
          aria-hidden="true"
        />
      )}
    </div>
  );
};

const InlineBoolean = ({ value, onSave }) => {
  const current = value === true ? 'yes' : value === false ? 'no' : 'blank';
  const nextValue = value == null ? true : value === true ? false : null;
  const state = current === 'yes'
    ? { label: 'Yes', dot: '#10b981', className: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20' }
    : current === 'no'
      ? { label: 'No', dot: '#71717a', className: 'bg-zinc-500/10 text-zinc-400 border-zinc-500/20' }
      : { label: '', dot: 'transparent', className: 'bg-transparent text-transparent border-transparent shadow-none' };
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onSave(nextValue);
      }}
      className={`w-full inline-flex items-center justify-start gap-1.5 px-2.5 py-1 rounded-lg text-[10px] font-semibold tracking-[-0.02em] border transition-all ${state.className}`}
      title="Click to cycle Blank / Yes / No"
    >
      {current !== 'blank' ? (
        <>
          <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: state.dot }} />
          {state.label}
        </>
      ) : (
        <span className="invisible">.</span>
      )}
    </button>
  );
};

const InlineSelect = ({ value, options, onSave, type = 'select', optionColors = {}, valueTextClassName }) => {
  const [open, setOpen] = useState(false);
  const [menuPosition, setMenuPosition] = useState(null);
  const ref = useRef(null);
  const menuRef = useRef(null);
  const current = normalizeOptionValue(value);
  const currentKey = typeof current === 'string' ? current.toLowerCase() : '';
  const updateMenuPosition = useCallback(() => {
    const rect = ref.current?.getBoundingClientRect();
    if (!rect) return;
    setMenuPosition({
      left: rect.left,
      top: rect.bottom + 6,
      width: Math.max(rect.width, 170),
    });
  }, []);
  useEffect(() => {
    if (!open) return;
    updateMenuPosition();
    const handler = (e) => {
      if (ref.current?.contains(e.target) || menuRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    const update = () => updateMenuPosition();
    document.addEventListener('mousedown', handler);
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      document.removeEventListener('mousedown', handler);
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [open, updateMenuPosition]);
  const palettes = {
    emerald: { bg: 'bg-emerald-500/10', text: 'text-emerald-400', border: 'border-emerald-500/20', dot: '#10b981' },
    cyan: { bg: 'bg-white/[0.04]', text: 'text-zinc-300', border: 'border-white/[0.08]', dot: 'var(--brandGradientStart)' },
    blue: { bg: 'bg-white/[0.04]', text: 'text-zinc-300', border: 'border-white/[0.08]', dot: 'var(--brandGradientEnd)' },
    amber: { bg: 'bg-amber-500/10', text: 'text-amber-400', border: 'border-amber-500/20', dot: '#f59e0b' },
    orange: { bg: 'bg-orange-500/10', text: 'text-orange-400', border: 'border-orange-500/20', dot: '#f97316' },
    fuchsia: { bg: 'bg-fuchsia-500/10', text: 'text-fuchsia-400', border: 'border-fuchsia-500/20', dot: '#d946ef' },
    rose: { bg: 'bg-rose-500/10', text: 'text-rose-400', border: 'border-rose-500/20', dot: '#f43f5e' },
    indigo: { bg: 'bg-indigo-500/10', text: 'text-indigo-400', border: 'border-indigo-500/20', dot: '#6366f1' },
    zinc: { bg: 'bg-white/5', text: 'text-zinc-500', border: 'border-white/10', dot: '#71717a' },
  };
  const styleFor = (val) => {
    const normal = normalizeOptionValue(val);
    if (normal == null || normal === '') {
      return { bg: 'bg-transparent', text: 'text-transparent', border: 'border-transparent', dot: 'transparent' };
    }
    if (optionColors[normal]) return { bg: 'bg-white/[0.04]', text: 'text-white', border: 'border-white/[0.08]', dot: optionColors[normal] };
    if (optionColors[val]) return { bg: 'bg-white/[0.04]', text: 'text-white', border: 'border-white/[0.08]', dot: optionColors[val] };
    const color = 'blue';
    return palettes[color] || palettes.zinc;
  };
  const currentStyle = styleFor(current);
  const currentTextClassName = valueTextClassName || currentStyle.text;
  return (
    <div className="relative" ref={ref}>
      <button onClick={(e) => { e.stopPropagation(); setOpen(!open); }}
        className={`w-full min-h-[26px] inline-flex items-center justify-start gap-1.5 px-2.5 py-1 rounded-lg text-[10px] font-semibold tracking-[-0.02em] border ${currentStyle.bg} ${currentTextClassName} ${currentStyle.border}`}>
        {current ? (
          <>
            <div className="w-1.5 h-1.5 rounded-full shrink-0" style={{ backgroundColor: currentStyle.dot }} />
            <span className="whitespace-nowrap">{current}</span>
          </>
        ) : (
          <span className="invisible">.</span>
        )}
      </button>
      {createPortal(
      <AnimatePresence>
        {open && (
          <motion.div
            ref={menuRef}
            initial={{ opacity: 0, y: -4, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.96 }}
            style={{
              left: menuPosition?.left ?? 0,
              top: menuPosition?.top ?? 0,
              width: menuPosition?.width ?? 170,
            }}
            className="fixed z-[280] bg-[#0a0a0a] border border-white/[0.08] rounded-xl shadow-[0_10px_28px_rgba(0,0,0,0.48)] overflow-hidden py-1"
            onClick={(e) => e.stopPropagation()}>
            <motion.button initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0 }}
              onClick={() => { setOpen(false); onSave(null); }}
              className={`w-full text-left px-3 py-2 text-[11px] font-semibold tracking-[-0.02em] flex items-center gap-2 hover:bg-white/[0.06] ${current == null || current === '' ? 'text-white' : 'text-zinc-400'}`}>
              <div className="w-2 h-2 rounded-full bg-zinc-700" />
              <span className="invisible">.</span>
              {(current == null || current === '') && <Check size={11} className="ml-auto text-white" />}
            </motion.button>
            {options.map((opt, idx) => {
              const val = normalizeOptionValue(typeof opt === 'string' ? opt : opt.value);
              const valueKey = typeof val === 'string' ? val.toLowerCase() : '';
              const isActive = valueKey !== '' && valueKey === currentKey;
              return (
                <motion.button key={val} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: (idx + 1) * 0.02 }}
                  onClick={() => { setOpen(false); if (!isActive) onSave(val); }}
                  className={`w-full text-left px-3 py-2 text-[11px] font-semibold tracking-[-0.02em] flex items-center gap-2 hover:bg-white/[0.06] ${isActive ? 'text-white' : 'text-zinc-400'}`}>
                  <div className="w-2 h-2 rounded-full" style={{ backgroundColor: styleFor(val).dot }} />
                  {val}
                  {isActive && <Check size={11} className="ml-auto text-white" />}
                </motion.button>
              );
            })}
          </motion.div>
        )}
      </AnimatePresence>,
      document.body
      )}
    </div>
  );
};

const InlineMultiSelect = ({ value, options, onSave, optionColors = {} }) => {
  const [open, setOpen] = useState(false);
  const [hovering, setHovering] = useState(false);
  const [menuPosition, setMenuPosition] = useState(null);
  const ref = useRef(null);
  const menuRef = useRef(null);
  const tooltipRef = useRef(null);
  const selected = Array.isArray(value) ? value.map(normalizeOptionValue).filter((item) => typeof item === 'string' && item.length > 0) : [];
  const updateMenuPosition = useCallback(() => {
    const rect = ref.current?.getBoundingClientRect();
    if (!rect) return;
    setMenuPosition({
      left: rect.left,
      top: rect.bottom + 6,
      width: Math.max(rect.width, 190),
    });
  }, []);
  useEffect(() => {
    if (!open && !hovering) return;
    updateMenuPosition();
    const update = () => updateMenuPosition();
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [open, hovering, updateMenuPosition]);
  useEffect(() => {
    if (!open) return;
    const handler = (e) => {
      if (ref.current?.contains(e.target) || menuRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);
  const toggle = (val) => {
    const n = normalizeOptionValue(val);
    const normalizedKey = typeof n === 'string' ? n.toLowerCase() : '';
    if (!normalizedKey) return;
    const next = selected.some((s) => s.toLowerCase() === n.toLowerCase())
      ? selected.filter((s) => s.toLowerCase() !== n.toLowerCase())
      : [...selected, n];
    onSave(next.length ? next : null);
  };
  const color = (val) => optionColors[normalizeOptionValue(val)] || optionColors[val] || '#71717a';
  return (
    <div className="relative" ref={ref} onMouseEnter={() => setHovering(true)} onMouseLeave={() => setHovering(false)}>
      <div onClick={(e) => { e.stopPropagation(); setOpen(!open); }} className="w-full min-h-[26px] cursor-pointer flex items-center justify-start gap-1 flex-wrap">
        {selected.length === 0 ? <span className="invisible text-[12px]">&nbsp;</span> : selected.slice(0, 2).map((tag) => (
          <span key={tag} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-lg border whitespace-nowrap bg-white/[0.04] text-[9px] font-semibold tracking-[-0.02em] text-zinc-300 border-white/[0.06]">
            <div className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color(tag) }} />{tag}
          </span>
        ))}
        {selected.length > 2 && <span className="text-[9px] font-semibold tracking-[-0.02em] text-zinc-600">+{selected.length - 2}</span>}
      </div>
      {createPortal(
      <AnimatePresence>
        {!open && hovering && selected.length > 0 && (
          <motion.div
            ref={tooltipRef}
            initial={{ opacity: 0, y: 4, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 4, scale: 0.98 }}
            transition={{ duration: 0.12 }}
            style={{
              left: menuPosition?.left ?? 0,
              top: menuPosition?.top ?? 0,
              width: Math.min(Math.max(menuPosition?.width ?? 190, 190), 260),
            }}
            className="fixed z-[270] rounded-xl border border-white/[0.08] bg-[#0a0a0a] px-2 py-2 shadow-[0_10px_26px_rgba(0,0,0,0.42)]"
          >
            <div className="flex flex-wrap gap-1.5">
              {selected.map((tag) => (
                <span key={tag} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-lg border whitespace-nowrap bg-white/[0.04] text-[9px] font-semibold tracking-[-0.02em] text-zinc-300 border-white/[0.06]">
                  <div className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color(tag) }} />
                  {tag}
                </span>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>,
      document.body
      )}
      {createPortal(
      <AnimatePresence>
        {open && (
          <motion.div
            ref={menuRef}
            initial={{ opacity: 0, y: -4, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.96 }}
            style={{
              left: menuPosition?.left ?? 0,
              top: menuPosition?.top ?? 0,
              width: menuPosition?.width ?? 190,
            }}
            className="fixed z-[280] bg-[#0a0a0a] border border-white/[0.08] rounded-xl shadow-[0_10px_28px_rgba(0,0,0,0.48)] overflow-hidden py-1"
            onClick={(e) => e.stopPropagation()}>
            {options.map((opt, idx) => {
              const val = normalizeOptionValue(typeof opt === 'string' ? opt : opt.value);
              const valueKey = typeof val === 'string' ? val.toLowerCase() : '';
              const active = valueKey !== '' && selected.some((s) => s.toLowerCase() === valueKey);
              return (
                <motion.button key={val} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: idx * 0.02 }}
                  onClick={() => toggle(val)}
                  className={`w-full text-left px-3 py-2 text-[11px] font-semibold tracking-[-0.02em] flex items-center gap-2 hover:bg-white/[0.06] ${active ? 'text-white' : 'text-zinc-400'}`}>
                  <div className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color(val) }} />
                  {val}
                  {active && <Check size={11} className="ml-auto text-white" />}
                </motion.button>
              );
            })}
          </motion.div>
        )}
      </AnimatePresence>,
      document.body
      )}
    </div>
  );
};

const DraggableHeader = ({
  col, index, sortBy, sortDir, onSort, onDragStart, onDragOver, onDrop, onDragEnd, isDragging, dragOverIndex,
  fieldConfig = {}, onFieldSettings, headerRef, isZoneCandidate,
}) => {
  const displayName = fieldConfig[col.id]?.name || col.label;
  const iconName = fieldConfig[col.id]?.icon;
  const IconComp = iconName ? ICONS[iconName] : null;
  const zoneEligible = isZoneEligibleColumn(col);
  const canDrag = col.id !== 'avatar' && col.id !== 'select';
  return (
    <div ref={headerRef} draggable={canDrag} onDragStart={(e) => canDrag && onDragStart(e, index)} onDragOver={(e) => canDrag && onDragOver(e, index)}
      onDrop={(e) => canDrag && onDrop(e, index)} onDragEnd={onDragEnd}
      style={{ width: col.width, minWidth: col.width }}
      className={`shrink-0 flex items-center gap-1 transition-all duration-200 ${canDrag ? 'cursor-grab active:cursor-grabbing' : ''} relative group/header ${isDragging ? 'opacity-30' : ''} ${dragOverIndex === index && !isDragging ? 'translate-x-1' : ''} ${isZoneCandidate ? 'text-white' : ''}`}>
      {col.id !== 'select' && (
        <div className="pointer-events-none absolute -left-3 top-1/2 flex w-3 -translate-y-1/2 items-center opacity-0 transition-opacity duration-200 group-hover/header:opacity-100">
          <GripVertical size={10} className="text-zinc-800 group-hover/header:text-zinc-500 transition-colors shrink-0" />
        </div>
      )}
      {col.label ? (
        <button onClick={() => col.sortKey && onSort(col.sortKey)}
          title={displayName}
          className="ml-1 flex min-w-0 items-center gap-1.5 whitespace-nowrap text-[11px] font-semibold tracking-[-0.02em] text-zinc-500 hover:text-zinc-300 transition-colors">
          {IconComp && <IconComp size={10} className="shrink-0 text-zinc-700" />}
          <span className="min-w-0 truncate">{displayName}</span>
          {col.sortKey && sortBy === col.sortKey && (sortDir === 'asc' ? <ChevronUp size={9} className="shrink-0" /> : <ChevronDown size={9} className="shrink-0" />)}
        </button>
      ) : <div className="w-full" />}
      {col.id !== 'avatar' && col.label && <button onClick={(e) => { e.stopPropagation(); onFieldSettings(col.id); }} className="shrink-0 p-1 rounded text-zinc-800 hover:text-white hover:bg-white/5 transition-all opacity-0 group-hover/header:opacity-100"><Settings2 size={10} /></button>}
      {dragOverIndex === index && !isDragging && <div className="absolute left-0 top-0 bottom-0 w-[2px] rounded-full bg-zinc-300/70 shadow-[0_0_8px_rgba(212,212,216,0.28)]" />}
    </div>
  );
};

const PersonDocumentsCell = ({ documents = [], onOpen }) => {
  const latestDocument = documents[0];
  if (!latestDocument) return <span className="text-[12px] font-medium text-zinc-700">—</span>;
  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        onOpen?.(latestDocument);
      }}
      className="group flex max-w-full items-center gap-2 rounded-lg py-1 text-left transition-colors"
      title={`View ${latestDocument.file_name}`}
    >
      <FileText size={13} className="shrink-0 text-zinc-600 transition-colors group-hover:text-zinc-300" />
      <span className="truncate text-[12px] font-semibold tracking-[-0.02em] text-zinc-400 underline decoration-zinc-700/80 underline-offset-4 transition-colors group-hover:text-white group-hover:decoration-zinc-400">{latestDocument.file_name}</span>
      {documents.length > 1 && <span className="shrink-0 text-[9px] font-semibold text-zinc-600">+{documents.length - 1}</span>}
    </button>
  );
};

const LeadCell = ({ colId, lead, dc, autoSave, onSelect, fieldConfig = {}, customFields = [], documents = [], onOpenDocuments, selection = null }) => {
  const getConfiguredOptions = (key, fallbackOptions = []) => fieldConfig[key]?.options || fallbackOptions;
  const customField = customFields.find((field) => field.key === colId);
  if (customField) {
    const value = getCustomValue(lead.custom_fields, colId);
    const saveCustom = (nextValue) => autoSave(lead.id, 'custom_fields', { [colId]: nextValue });
    if (customField.type === 'docs') return <PersonDocumentsCell documents={documents} onOpen={(document) => onOpenDocuments?.(lead, document)} />;
    if (customField.type === 'boolean') return <InlineBoolean value={value} onSave={saveCustom} />;
    if (customField.type === 'number') return <InlineNumber value={value} onSave={saveCustom} />;
    if (customField.type === 'date') return <InlineDateOnly value={value} onSave={saveCustom} />;
    if (customField.type === 'select') return <InlineSelect value={value} options={customField.options || []} onSave={saveCustom} optionColors={fieldConfig[colId]?.optionColors || {}} />;
    if (customField.type === 'multi_select') return <InlineMultiSelect value={value} options={customField.options || []} onSave={saveCustom} optionColors={fieldConfig[colId]?.optionColors || {}} />;
    const textCell = <InlineText value={value} onSave={saveCustom} className="block truncate text-[12px] font-normal tracking-[-0.02em] text-zinc-400" placeholder="" />;
    return customField.type === 'text' ? <TextPreview value={value} onlyTruncated>{textCell}</TextPreview> : textCell;
  }

  switch (colId) {
    case 'select': {
      const anySelected = selection?.anySelected;
      const isSelected = selection?.isSelected;
      return (
        <div className="relative shrink-0 h-8 w-5 flex items-center justify-center">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              selection?.toggle?.(lead.id);
            }}
            className={`h-3.5 w-3.5 rounded-[4px] border transition-all ${isSelected ? 'border-zinc-400/70 bg-zinc-400/20 opacity-100' : 'border-white/20 bg-black/40 opacity-0 group-hover:opacity-100'} ${anySelected ? 'opacity-100' : ''}`}
            aria-label="Select record"
          >
            {isSelected && <Check size={9} className="m-auto text-zinc-200" />}
          </button>
        </div>
      );
    }
    case 'avatar': {
      return <div className="relative shrink-0 h-8 w-6 flex items-center justify-center" />;
    }
    case 'contact':
      return (
        <div className="min-w-0 overflow-hidden">
          <div className="flex items-center gap-1.5 min-w-0">
            <InlineText value={lead.first_name} onSave={(v) => autoSave(lead.id, 'first_name', v)} className="block truncate text-[12px] font-normal tracking-[-0.02em] leading-tight text-white" placeholder="First" />
            <InlineText value={lead.last_name} onSave={(v) => autoSave(lead.id, 'last_name', v)} className="block truncate text-[12px] font-normal tracking-[-0.02em] leading-tight text-white" placeholder="Last" />
          </div>
          {!lead.first_name && !lead.last_name && <span className="text-[12px] text-zinc-700 italic">Untitled Person</span>}
        </div>
      );
    case 'phone': return <InlineText value={lead.phone} onSave={(v) => autoSave(lead.id, 'phone', v)} className="block truncate text-[12px] font-normal tracking-[-0.02em] text-zinc-400" placeholder="" />;
    case 'email': return <InlineText value={lead.email} onSave={(v) => autoSave(lead.id, 'email', v)} className="block truncate text-[12px] font-normal tracking-[-0.02em] text-zinc-400" placeholder="" />;
    case 'source': return <InlineSelect value={lead.source} options={getConfiguredOptions('source', SOURCE_OPTIONS)} onSave={(v) => autoSave(lead.id, 'source', v)} optionColors={fieldConfig.source?.optionColors || {}} valueTextClassName="text-zinc-400" />;
    case 'preferred_contact_method': return <InlineSelect value={lead.preferred_contact_method} options={getConfiguredOptions('preferred_contact_method', CONTACT_METHOD_OPTIONS)} onSave={(v) => autoSave(lead.id, 'preferred_contact_method', v)} optionColors={fieldConfig.preferred_contact_method?.optionColors || {}} />;
    case 'last_call_status': return <InlineSelect value={lead.last_call_status} options={getConfiguredOptions('last_call_status', CALL_STATUS_OPTIONS)} onSave={(v) => autoSave(lead.id, 'last_call_status', v)} optionColors={fieldConfig.last_call_status?.optionColors || {}} />;
    case 'callback_due_at': return <InlineDate value={lead.callback_due_at} onSave={(v) => autoSave(lead.id, 'callback_due_at', v)} />;
    case 'payment_status': return <InlineSelect value={lead.payment_status} options={getConfiguredOptions('payment_status', PAYMENT_STATUS_OPTIONS)} onSave={(v) => autoSave(lead.id, 'payment_status', v)} optionColors={fieldConfig.payment_status?.optionColors || {}} />;
    case 'balance_due': return <InlineCurrency value={lead.balance_due} onSave={(v) => autoSave(lead.id, 'balance_due', v)} />;
    case 'notes': return <InlineNotes value={lead.notes} onSave={(v) => autoSave(lead.id, 'notes', v)} />;
    default: {
      const field = getFieldDef(colId);
      if (!field) return null;
      const value = lead[colId];
      if (field.type === 'boolean') return <InlineBoolean value={value} onSave={(v) => autoSave(lead.id, colId, v)} />;
      if (field.type === 'currency') return field.editable ? <InlineCurrency value={value} onSave={(v) => autoSave(lead.id, colId, v)} /> : <span tabIndex={0} className="text-[12px] font-normal tracking-[-0.02em] text-zinc-400 tabular-nums">{formatCurrency(value)}</span>;
      if (field.type === 'number') return field.editable ? <InlineNumber value={value} onSave={(v) => autoSave(lead.id, colId, v)} min={field.min ?? 0} max={field.max ?? 999999} /> : <span tabIndex={0} className="text-[12px] font-normal tracking-[-0.02em] text-zinc-400 tabular-nums">{value ?? ''}</span>;
      if (field.type === 'timestamp') return field.editable ? <InlineDate value={value} onSave={(v) => autoSave(lead.id, colId, v)} /> : <span tabIndex={0} className="text-[12px] font-semibold tracking-[-0.02em] text-zinc-500">{formatTimestamp(value)}</span>;
      if (field.type === 'select') return <InlineSelect value={value} options={getConfiguredOptions(colId, field.options || [])} onSave={(v) => autoSave(lead.id, colId, v)} optionColors={fieldConfig[colId]?.optionColors || {}} />;
      if (field.type === 'multi_select') return <InlineMultiSelect value={value} options={getConfiguredOptions(colId, field.options || [])} onSave={(v) => autoSave(lead.id, colId, v)} optionColors={fieldConfig[colId]?.optionColors || {}} />;
      return <InlineText value={value} onSave={(v) => autoSave(lead.id, colId, v)} className="block truncate text-[12px] font-normal tracking-[-0.02em] text-zinc-400" placeholder="" />;
    }
  }
};

const buildColumns = (customFields = [], fieldConfig = {}) => [
  { id: 'select', label: '', width: '20px', sortKey: null },
  { id: 'avatar', label: '', width: '24px', sortKey: null },
  ...TABLE_COLUMNS.filter((field) => !isColumnHidden({ id: field.key, locked: field.system }, fieldConfig)).map((field) => ({
    id: field.key,
    label: field.label,
    type: field.type,
    width: field.tableWidth || {
      text: '180px',
      email: '210px',
      phone: '150px',
      select: '140px',
      multi_select: '220px',
      boolean: '110px',
      timestamp: '150px',
      currency: '120px',
      number: '110px',
      textarea: '260px',
    }[field.type] || '160px',
    sortKey: field.key,
    locked: field.system || LOCKED_SYSTEM_COLUMNS.has(field.key),
  })),
  ...customFields.filter((field) => !fieldConfig[field.key]?.hidden).map((field) => ({
    id: field.key,
    label: field.label,
    type: field.type,
    width: field.type === 'boolean'
      ? `${Math.max(parseFloat(field.tableWidth) || 0, 140)}px`
      : field.tableWidth || {
      boolean: '110px',
      text: '180px',
      number: '120px',
      date: '150px',
      select: '140px',
      multi_select: '220px',
    }[field.type] || '160px',
    sortKey: field.type === 'docs' ? null : field.key,
    custom: true,
  })),
];

const PEOPLE_TABLE_VIEW_KEY = 'SONAR_people_table_view';

const parseColumnWidth = (width) => {
  const numeric = parseFloat(String(width || '').replace('px', ''));
  return Number.isFinite(numeric) ? numeric : 160;
};

const getColumnLabel = (column, fieldConfig = {}) => fieldConfig[column.id]?.name || column.label || column.id;

const isIntakeEnabled = (fieldConfig, key) => Boolean(fieldConfig?.[key]?.intakeEnabled);

const getIntakeTone = (count) => {
  if (count >= 7) {
    return {
      text: 'text-rose-300',
      badge: 'border-rose-500/30 bg-rose-500/12 text-rose-300',
    };
  }
  if (count >= 5) {
    return {
      text: 'text-amber-200',
      badge: 'border-amber-500/30 bg-amber-500/12 text-amber-200',
    };
  }
  return {
    text: 'text-emerald-300',
    badge: 'border-emerald-500/30 bg-emerald-500/12 text-emerald-300',
  };
};

const getAllDataColumns = (customFields = [], fieldConfig = {}) => [
  ...TABLE_COLUMNS.map((field) => ({
    id: field.key,
    label: field.label,
    width: field.tableWidth || {
      text: '180px',
      email: '210px',
      phone: '150px',
      select: '140px',
      multi_select: '220px',
      boolean: '110px',
      timestamp: '150px',
      currency: '120px',
      number: '110px',
      textarea: '260px',
    }[field.type] || '160px',
    sortKey: field.key,
  })),
  ...customFields.map((field) => ({
    id: field.key,
    label: field.label,
    type: field.type,
    width: field.type === 'boolean'
      ? `${Math.max(parseFloat(field.tableWidth) || 0, 140)}px`
      : field.tableWidth || {
      boolean: '110px',
      text: '180px',
      number: '120px',
      date: '150px',
      select: '140px',
      multi_select: '220px',
    }[field.type] || '160px',
    sortKey: null,
    custom: true,
  })),
].map((column) => ({ ...column, label: getColumnLabel(column, fieldConfig) }));

const loadPeopleTableView = () => {
  try {
    return JSON.parse(localStorage.getItem(PEOPLE_TABLE_VIEW_KEY) || '{}');
  } catch {
    return {};
  }
};

const savePeopleTableView = (view) => {
  try {
    localStorage.setItem(PEOPLE_TABLE_VIEW_KEY, JSON.stringify(view));
  } catch {}
};

const TableControlButton = React.forwardRef(({ active, children, onClick, plain = false, ariaLabel, className = '' }, ref) => (
  <button
    ref={ref}
    type="button"
    onClick={onClick}
    aria-label={ariaLabel}
    className={plain
      ? `inline-flex shrink-0 items-center gap-1 pr-[2px] text-[12px] font-semibold leading-none text-zinc-500 transition-colors duration-150 hover:text-zinc-400 ${className}`
      : `inline-flex h-8 items-center gap-2 rounded-xl border px-3 text-[11px] font-semibold tracking-[-0.02em] transition-all ${
        active
          ? 'border-white/[0.12] bg-white/[0.06] text-white'
          : 'border-white/[0.06] bg-white/[0.025] text-zinc-500 hover:border-white/[0.14] hover:bg-white/[0.05] hover:text-zinc-200'
      } ${className}`}
  >
    {children}
    {plain && <ChevronDown size={12} strokeWidth={2.75} className="translate-y-px text-current" />}
  </button>
));
TableControlButton.displayName = 'TableControlButton';

const FloatingPopover = ({ anchorRef, open, onClose, width = 280, children }) => {
  const [position, setPosition] = useState({ top: 0, left: 0 });
  const popoverRef = useRef(null);

  const updatePosition = useCallback(() => {
    const rect = anchorRef.current?.getBoundingClientRect();
    if (!rect) return;
    const left = Math.min(rect.left, window.innerWidth - width - 14);
    setPosition({ top: rect.bottom + 8, left: Math.max(14, left) });
  }, [anchorRef, width]);

  useEffect(() => {
    if (!open) return undefined;
    updatePosition();
    const close = (event) => {
      if (anchorRef.current?.contains(event.target) || popoverRef.current?.contains(event.target)) return;
      onClose();
    };
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    document.addEventListener('mousedown', close);
    return () => {
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
      document.removeEventListener('mousedown', close);
    };
  }, [anchorRef, onClose, open, updatePosition]);

  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div
          ref={popoverRef}
          initial={{ opacity: 0, y: -4, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -4, scale: 0.96 }}
          style={{ top: position.top, left: position.left, width, fontFamily: "'Inter', sans-serif" }}
          className="fixed z-[230] overflow-hidden rounded-2xl border border-white/[0.08] bg-[#0a0a0a] shadow-[0_14px_36px_rgba(0,0,0,0.66)] [&_input:focus]:!outline-none [&_input:focus-visible]:!outline-none [&_input:focus]:!ring-0 [&_input:focus]:!shadow-none"
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>,
    document.body
  );
};

const ControlPopoverHeader = ({ title, caption }) => (
  <div className="border-b border-white/[0.05] px-4 py-2.5">
    {caption && <p className="text-[10px] font-medium tracking-[-0.01em] text-zinc-600">{caption}</p>}
  </div>
);

const SortFieldPicker = ({ value, columns, fieldConfig, onChange }) => {
  const [open, setOpen] = useState(false);
  const [menuPosition, setMenuPosition] = useState(null);
  const ref = useRef(null);
  const menuRef = useRef(null);
  const selectedColumn = columns.find((column) => column.id === value);
  const selectedLabel = selectedColumn ? getColumnLabel(selectedColumn, fieldConfig) : value;
  const updateMenuPosition = useCallback(() => {
    const rect = ref.current?.getBoundingClientRect();
    if (!rect) return;
    const width = Math.max(rect.width, 170);
    setMenuPosition({
      left: Math.min(rect.left, window.innerWidth - width - 8),
      top: rect.bottom + 6,
      width,
    });
  }, []);

  useEffect(() => {
    if (!open) return;
    updateMenuPosition();
    const handlePointerDown = (event) => {
      if (ref.current?.contains(event.target) || menuRef.current?.contains(event.target)) return;
      setOpen(false);
    };
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') setOpen(false);
    };
    const update = () => updateMenuPosition();
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [open, updateMenuPosition]);

  return (
    <div className="min-w-0 flex-1" ref={ref}>
      <button type="button" onClick={(event) => { event.stopPropagation(); setOpen((current) => !current); }}
        className="w-full min-h-[30px] inline-flex items-center gap-2 rounded-lg border border-white/[0.08] bg-white/[0.04] px-2.5 py-1 text-left text-[10px] font-semibold tracking-[-0.02em] text-zinc-300 transition-colors hover:bg-white/[0.06] hover:text-white">
        <span className="min-w-0 flex-1 truncate">{selectedLabel}</span>
        <ChevronDown size={11} className="shrink-0 text-zinc-500" />
      </button>
      {createPortal(
        <AnimatePresence>
          {open && (
            <motion.div ref={menuRef} initial={{ opacity: 0, y: -4, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -4, scale: 0.96 }}
              style={{ left: menuPosition?.left ?? 0, top: menuPosition?.top ?? 0, width: menuPosition?.width ?? 170 }}
              className="fixed z-[280] overflow-hidden rounded-xl border border-white/[0.08] bg-[#0a0a0a] py-1 shadow-[0_10px_28px_rgba(0,0,0,0.48)]"
              onClick={(event) => event.stopPropagation()}>
              {columns.map((column, index) => {
                const label = getColumnLabel(column, fieldConfig);
                const active = column.id === value;
                return (
                  <motion.button key={column.id} type="button" initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: index * 0.02 }}
                    onClick={() => { setOpen(false); if (!active) onChange(column.id); }}
                    className={`flex w-full items-center gap-2 px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] transition-colors hover:bg-white/[0.06] ${active ? 'text-white' : 'text-zinc-400'}`}>
                    <span className="min-w-0 flex-1 truncate">{label}</span>
                    {active && <Check size={11} className="ml-auto shrink-0 text-white" />}
                  </motion.button>
                );
              })}
            </motion.div>
          )}
        </AnimatePresence>,
        document.body
      )}
    </div>
  );
};

const SortBuilderPopover = ({ columns, fieldConfig, rules, onChange }) => {
  const sortableColumns = columns.filter((column) => !['select', 'avatar'].includes(column.id));
  const addRule = () => {
    const first = sortableColumns[0];
    if (!first) return;
    onChange([...rules, { id: `sort_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`, field: first.id, direction: 'asc' }]);
  };
  const updateRule = (index, updates) => onChange(rules.map((rule, idx) => (idx === index ? { ...rule, ...updates } : rule)));
  const removeRule = (index) => onChange(rules.filter((_, idx) => idx !== index));
  const moveRule = (index, offset) => {
    const nextIndex = index + offset;
    if (nextIndex < 0 || nextIndex >= rules.length) return;
    const next = [...rules];
    const [moved] = next.splice(index, 1);
    next.splice(nextIndex, 0, moved);
    onChange(next);
  };

  return (
    <div>
      <div className="max-h-[320px] overflow-y-auto custom-scrollbar p-2 space-y-2">
        {rules.length === 0 && (
          <div className="rounded-xl border border-dashed border-white/[0.06] px-3 py-6 text-center">
            <p className="text-[11px] font-semibold tracking-[-0.02em] text-zinc-500">No sort rules</p>
          </div>
        )}
        {rules.map((rule, index) => (
          <div key={rule.id || index} className="flex items-center gap-2 rounded-xl px-3 py-2 text-left transition-colors hover:bg-white/[0.04]">
            <div className="flex flex-col">
              <button type="button" onClick={() => moveRule(index, -1)} className="text-zinc-700 hover:text-white disabled:opacity-20" disabled={index === 0}><ChevronUp size={11} /></button>
              <button type="button" onClick={() => moveRule(index, 1)} className="text-zinc-700 hover:text-white disabled:opacity-20" disabled={index === rules.length - 1}><ChevronDown size={11} /></button>
            </div>
            <SortFieldPicker value={rule.field} columns={sortableColumns} fieldConfig={fieldConfig} onChange={(field) => updateRule(index, { field })} />
            <button type="button" onClick={() => updateRule(index, { direction: rule.direction === 'asc' ? 'desc' : 'asc' })} className="w-[78px] rounded-xl px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] text-zinc-300 transition-colors hover:bg-white/[0.04] hover:text-white">
              {rule.direction === 'asc' ? 'Asc' : 'Desc'}
            </button>
            <button type="button" onClick={() => removeRule(index)} className="rounded-lg p-1 text-zinc-700 hover:bg-rose-500/10 hover:text-rose-400"><X size={12} /></button>
          </div>
        ))}
      </div>
      <div className="border-t border-white/[0.05] p-3">
        <button type="button" onClick={addRule} className="flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-white/[0.08] py-2 text-[11px] font-semibold tracking-[-0.02em] text-zinc-500 transition-colors hover:border-white/20 hover:text-zinc-300">
          <Plus size={12} /> Add Sort
        </button>
      </div>
    </div>
  );
};

const ColumnsVisibilityPopover = ({ columns, fieldConfig, onSetHidden, onShowAll, onHideAll }) => {
  const [query, setQuery] = useState('');
  const filtered = columns.filter((column) => (
    !isColumnLocked(column, fieldConfig)
    && getColumnLabel(column, fieldConfig).toLowerCase().includes(query.toLowerCase())
  ));
  return (
    <div>
      <ControlPopoverHeader title="Hide / Show" caption="Choose visible table columns." />
      <div className="border-b border-white/[0.05] p-3">
        <div className="relative">
          <Search size={12} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-700" />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search columns..." className="w-full rounded-xl border border-white/[0.06] bg-white/[0.025] py-2 pl-8 pr-3 text-[11px] font-semibold tracking-[-0.02em] text-zinc-300 outline-none placeholder:text-zinc-700 focus:!outline-none" />
        </div>
        <div className="mt-2 flex gap-2">
          <button type="button" onClick={onShowAll} className="flex-1 rounded-lg border border-white/[0.06] px-2 py-1.5 text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 hover:text-white">Show All</button>
          <button type="button" onClick={onHideAll} className="flex-1 rounded-lg border border-white/[0.06] px-2 py-1.5 text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 hover:text-white">Hide All</button>
        </div>
      </div>
      <div className="max-h-[320px] overflow-y-auto custom-scrollbar p-2">
        {filtered.map((column) => {
          const hidden = isColumnHidden(column, fieldConfig);
          return (
            <button key={column.id} type="button" onClick={() => onSetHidden(column.id, !hidden)} className="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors hover:bg-white/[0.04]">
              <span className="w-4">{!hidden && <Check size={12} className="text-white" />}</span>
              <span className={`min-w-0 flex-1 truncate text-[11px] font-semibold tracking-[-0.02em] ${hidden ? 'text-zinc-500' : 'text-zinc-300'}`}>{getColumnLabel(column, fieldConfig)}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
};

const IntakeFieldsPopover = ({ columns, fieldConfig, onToggleField, onEnableAll, onDisableAll }) => {
  const [query, setQuery] = useState('');
  const filtered = columns.filter((column) => getColumnLabel(column, fieldConfig).toLowerCase().includes(query.toLowerCase()));
  const enabledCount = columns.filter((column) => isIntakeEnabled(fieldConfig, column.id)).length;
  const tone = getIntakeTone(enabledCount);

  return (
    <div>
      <ControlPopoverHeader title="Intake" caption="Choose which fields the receptionist should prioritize." />
      <div className="border-b border-white/[0.05] p-3">
        <div className="intake-count-summary mb-3 flex items-center justify-between gap-3 rounded-xl border border-white/[0.06] bg-white/[0.025] px-3 py-2.5">
          <div>
            <div className="text-[10px] font-semibold tracking-[-0.02em] text-zinc-500">Enabled for intake</div>
            <div className={`mt-1 text-[18px] font-semibold tracking-[-0.04em] ${tone.text}`}>{enabledCount}</div>
          </div>
          <div className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold tracking-[-0.02em] ${tone.badge}`}>
            {enabledCount >= 7 ? 'Overloaded' : enabledCount >= 5 ? 'Caution' : 'Good'}
          </div>
        </div>
        <div className="relative">
          <Search size={12} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-700" />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search intake fields..." className="w-full rounded-xl border border-white/[0.06] bg-white/[0.025] py-2 pl-8 pr-3 text-[11px] font-semibold tracking-[-0.02em] text-zinc-300 outline-none placeholder:text-zinc-700 focus:!outline-none" />
        </div>
        <p className="mt-2 text-[10px] leading-relaxed text-zinc-500">
          Leaner intake usually performs better. Keeping this list under five fields helps the agent handle procedures.
        </p>
        <div className="mt-2 flex gap-2">
          <button type="button" onClick={onEnableAll} className="flex-1 rounded-lg border border-white/[0.06] px-2 py-1.5 text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 hover:text-white">Enable All</button>
          <button type="button" onClick={onDisableAll} className="flex-1 rounded-lg border border-white/[0.06] px-2 py-1.5 text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 hover:text-white">Clear All</button>
        </div>
      </div>
      <div
        className="custom-scrollbar p-2"
        style={filtered.length >= 8 ? { maxHeight: '256px', overflowY: 'auto' } : undefined}
      >
        {filtered.map((column) => {
          const enabled = isIntakeEnabled(fieldConfig, column.id);
          const locked = column.id === 'phone';
          return (
            <button
              key={column.id}
              type="button"
              disabled={locked}
              onClick={() => {
                if (locked) return;
                onToggleField(column.id, !enabled);
              }}
              className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors ${locked ? 'cursor-not-allowed opacity-100' : 'hover:bg-white/[0.04]'}`}
            >
              <span className="w-4">{enabled && <Check size={12} className="text-white" />}</span>
              <span className={`min-w-0 flex-1 truncate text-[11px] font-semibold tracking-[-0.02em] ${enabled ? 'text-zinc-300' : 'text-zinc-500'}`}>{getColumnLabel(column, fieldConfig)}</span>
              {locked && <span className="rounded-full border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 text-[9px] font-semibold tracking-[-0.02em] text-zinc-400">Required</span>}
            </button>
          );
        })}
      </div>
    </div>
  );
};

const ColumnOrderPopover = ({ columns, fieldConfig, onMove, onReset }) => {
  const [query, setQuery] = useState('');
  const filtered = columns.filter((column) => getColumnLabel(column, fieldConfig).toLowerCase().includes(query.toLowerCase()));
  return (
    <div>
      <ControlPopoverHeader title="Column Order" caption="Reorder visible columns." />
      <div className="border-b border-white/[0.05] p-3">
        <div className="relative">
          <Search size={12} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-700" />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search columns..." className="w-full rounded-xl border border-white/[0.06] bg-white/[0.025] py-2 pl-8 pr-3 text-[11px] font-semibold tracking-[-0.02em] text-zinc-300 outline-none placeholder:text-zinc-700 focus:!outline-none" />
        </div>
      </div>
      <div className="max-h-[320px] overflow-y-auto custom-scrollbar p-2">
        {filtered.map((column) => {
          const realIndex = columns.findIndex((item) => item.id === column.id);
          return (
            <div key={column.id} draggable onDragStart={(event) => event.dataTransfer.setData('text/plain', String(realIndex))} onDragOver={(event) => event.preventDefault()} onDrop={(event) => onMove(Number(event.dataTransfer.getData('text/plain')), realIndex)} className="flex cursor-grab items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors hover:bg-white/[0.04] active:cursor-grabbing">
              <GripVertical size={12} className="text-zinc-700" />
              <span className="min-w-0 flex-1 truncate text-[11px] font-semibold tracking-[-0.02em] text-zinc-300">{getColumnLabel(column, fieldConfig)}</span>
            </div>
          );
        })}
      </div>
      <div className="border-t border-white/[0.05] p-3">
        <button type="button" onClick={onReset} className="w-full rounded-xl border border-white/[0.06] py-2 text-[11px] font-semibold tracking-[-0.02em] text-zinc-500 transition-colors hover:text-white">Reset to Default</button>
      </div>
    </div>
  );
};

const RowHeightPopover = ({ value, onChange }) => {
  const options = [
    { key: 1, label: 'Compact' },
    { key: 3, label: 'Standard' },
    { key: 5, label: 'Comfortable' },
  ];
  return (
    <div className="p-2">
      {options.map((option) => (
        <button key={option.key} type="button" onClick={() => onChange(option.key)} className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] transition-colors hover:bg-white/[0.04] ${value === option.key ? 'text-white' : 'text-zinc-500'}`}>
          <span className="w-4">{value === option.key && <Check size={12} className="text-white" />}</span>
          {option.label}
        </button>
      ))}
    </div>
  );
};

const LeadsTable = ({
  leads,
  loading,
  loadMore,
  hasMore,
  loadingMore,
  onSortRules,
  onContactFilter,
  justAddedLeadIds = [],
  selectedId,
  onSelect,
  searchQuery,
  onSearchChange,
  sourceFilter,
  onSourceFilterChange,
  sortBy,
  sortDir,
  onSort,
  onClearSort,
  onCreateInline,
  onDeleteMany,
  totalCount,
  onUpdateLead,
  onSchemaChange,
  demoMode = false,
  demoInitialCustomFields = [],
  demoInitialFieldConfig = null,
  demoInitialColorbarRules = [],
  demoInitialViewSettings = null,
  demoDefaultZones = EMPTY_DEFAULT_ZONES,
  demoEntrance = false,
  hideTitle = false,
  searchPlaceholder = 'Search people...',
  searchFieldClassName = '',
  onRefresh,
  responsive = false,
  onCreateRecord,
  onSaveRecord,
}) => {
  const { isPhone } = useDashboardViewport();
  const phoneView = responsive && !demoMode && isPhone;
  const [mobileControl, setMobileControl] = useState(null);
  const [mobileToolbarPage, setMobileToolbarPage] = useState(0);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [viewSettings, setViewSettings] = useState(() => ({
    rowHeight: 3,
    sortRules: [],
    frozenCount: 0,
    ...(demoMode ? (demoInitialViewSettings || {}) : loadPeopleTableView()),
  }));
  const density = viewSettings.rowHeight ?? 3;
  const [businessId, setBusinessId] = useState(demoMode ? 'demo' : null);
  const [customFields, setCustomFields] = useState(() => demoMode ? demoInitialCustomFields : []);
  const [fieldConfig, setFieldConfig] = useState(() => demoMode ? { ...DEFAULT_FIELD_CONFIG, ...(demoInitialFieldConfig || {}) } : loadFieldConfig());
  const [columns, setColumns] = useState(() => buildColumns(demoMode ? demoInitialCustomFields : [], demoMode ? { ...DEFAULT_FIELD_CONFIG, ...(demoInitialFieldConfig || {}) } : DEFAULT_FIELD_CONFIG));
  const columnOrderRef = useRef(columns.map((column) => column.id));
  const [colorbarRules, setColorbarRules] = useState(() => demoMode ? sanitizeColorbarRuleList(demoInitialColorbarRules) : loadColorbarRules());
  const [settingsField, setSettingsField] = useState(null);
  const [showColorbarStudio, setShowColorbarStudio] = useState(false);
  const [showImportPeople, setShowImportPeople] = useState(false);
  const [exportingPeople, setExportingPeople] = useState(false);
  const [showColumnOptions, setShowColumnOptions] = useState(false);
  const [personDocuments, setPersonDocuments] = useState([]);
  const [documentViewer, setDocumentViewer] = useState(null);
  const [columnOptionsPosition, setColumnOptionsPosition] = useState({ top: 0, left: 0 });
  const [headerPortalTarget, setHeaderPortalTarget] = useState(null);
  const columnOptionsButtonRef = useRef(null);
  const tableScrollRef = useRef(null);
  const horizontalScrollRef = useRef(null);
  const stickyHorizontalScrollRef = useRef(null);
  const stickyHorizontalContentRef = useRef(null);
  const headerStickyRef = useRef(null);
  const headerScrollRef = useRef(null);
  const setHeaderScrollNode = useCallback((node) => {
    headerScrollRef.current = node;
    setHeaderPortalTarget(node);
  }, []);
  const headerRowRef = useRef(null);
  const zoneOverlayRef = useRef(null);
  const headerRefs = useRef({});
  const [dragIndex, setDragIndex] = useState(null);
  const [dragOverIndex, setDragOverIndex] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [contextMenu, setContextMenu] = useState(null);
  const [hoveredZoneColumnId, setHoveredZoneColumnId] = useState(null);
  const [zoneDraft, setZoneDraft] = useState(null);
  const [zonePaletteId, setZonePaletteId] = useState(null);
  const [zonePreviewColor, setZonePreviewColor] = useState(null);
  const [headerMetrics, setHeaderMetrics] = useState([]);
  const [activeControl, setActiveControl] = useState(null);
  const [isDraggingFrozenDivider, setIsDraggingFrozenDivider] = useState(false);
  const sortButtonRef = useRef(null);
  const visibilityButtonRef = useRef(null);
  const orderButtonRef = useRef(null);
  const rowHeightButtonRef = useRef(null);
  const intakeButtonRef = useRef(null);

  useEffect(() => {
    if (!loading) setHasLoadedOnce(true);
  }, [loading]);

  const showInitialLoader = loading && (!hasLoadedOnce || Boolean(loadMore));

  const column_options = CUSTOM_FIELD_TYPES;
  const specialColumnOptions = SPECIAL_FIELD_TYPES.filter((option) => !customFields.some((field) => field.type === option.type));
  const anySelected = selectedIds.length > 0;
  const zones = useMemo(() => getSavedZones(fieldConfig), [fieldConfig]);
  const allDataColumns = useMemo(() => getAllDataColumns(customFields, fieldConfig), [customFields, fieldConfig]);
  const intakeEnabledCount = useMemo(
    () => allDataColumns.filter((column) => column.type !== 'docs' && isIntakeEnabled(fieldConfig, column.id)).length,
    [allDataColumns, fieldConfig],
  );
  const personDocumentsById = useMemo(() => personDocuments.reduce((byPerson, document) => {
    const personId = String(document.person_id || '');
    if (!personId) return byPerson;
    const current = byPerson.get(personId) || [];
    current.push(document);
    byPerson.set(personId, current);
    return byPerson;
  }, new Map()), [personDocuments]);

  const refreshPersonDocuments = useCallback(async () => {
    if (demoMode) return;
    try {
      const documents = await api.getPeopleDocuments();
      setPersonDocuments(Array.isArray(documents) ? documents : []);
    } catch (error) {
      console.error("LeadsTable.jsx:event_1189");
    }
  }, [demoMode]);

  const exportPeople = useCallback(async () => {
    if (demoMode || exportingPeople) return;
    setExportingPeople(true);
    try {
      const pageSize = 500;
      const people = [];
      for (let offset = 0; ; offset += pageSize) {
        const page = await api.getPeopleForCRM(pageSize, offset);
        const rows = Array.isArray(page) ? page : [];
        people.push(...rows);
        if (rows.length < pageSize) break;
      }

      const documents = [];
      const documentPageSize = 1000;
      for (let offset = 0; ; offset += documentPageSize) {
        const page = await api.getPeopleDocuments(documentPageSize, offset);
        const rows = Array.isArray(page) ? page : [];
        documents.push(...rows);
        if (rows.length < documentPageSize) break;
      }

      const documentsWithFiles = [];
      for (const documentRecord of documents) {
        if (!documentRecord.person_id || !documentRecord.id) {
          documentsWithFiles.push(documentRecord);
          continue;
        }
        const blob = await api.getPersonDocumentBlob(documentRecord.person_id, documentRecord.id);
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let binary = '';
        const chunkSize = 0x8000;
        for (let index = 0; index < bytes.length; index += chunkSize) {
          binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize));
        }
        documentsWithFiles.push({
          ...documentRecord,
          file_encoding: 'base64',
          file_content: btoa(binary),
        });
      }

      const exportData = {
        format: 'nodemere-people-export',
        exported_at: new Date().toISOString(),
        people,
        documents: documentsWithFiles,
      };
      const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `nodemere-people-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${people.length} People records`);
    } catch (error) {
      console.error('LeadsTable.jsx:people_export_failed', error);
      toast.error('Could not export People records. Please try again.');
    } finally {
      setExportingPeople(false);
    }
  }, [demoMode, exportingPeople]);

  const updateViewSettings = useCallback((updates) => {
    setViewSettings((current) => {
      const next = { ...current, ...(typeof updates === 'function' ? updates(current) : updates) };
      if (!demoMode) savePeopleTableView(next);
      return next;
    });
  }, [demoMode]);

  const updateSortRules = (sortRules) => {
    updateViewSettings({ sortRules });
    if (sortBy && !sortRules.some((rule) => rule.field === sortBy)) onClearSort?.(sortBy);
  };

  const handleHeaderSort = (key) => {
    const rules = viewSettings.sortRules || [];
    const existingRule = rules.find((rule) => rule.field === key);
    const direction = existingRule
      ? (existingRule.direction === 'asc' ? 'desc' : 'asc')
      : sortBy === key
        ? (sortDir === 'asc' ? 'desc' : 'asc')
        : 'asc';
    updateSortRules([
      { id: existingRule?.id || `header_sort_${key}`, field: key, direction },
      ...rules.filter((rule) => rule.field !== key),
    ]);
    if (!onSortRules && !isCustomFieldKey(key)) onSort?.(key);
  };

  useEffect(() => {
    if (demoMode) return undefined;
    let active = true;
    const load = async () => {
      try {
        let snapshot;
        try { snapshot = await api.getPeopleColumns(); }
        catch (err) {
          if (!active || (err?.status && ![408, 429, 500, 502, 503, 504].includes(err.status))) throw err;
          snapshot = await api.getPeopleColumns();
        }
        if (!snapshot?.business_id || !Array.isArray(snapshot.fields)) throw new Error('People columns did not load');
        const nextBusinessId = snapshot.business_id;
        const [{ rawConfig }, nextCustomFields] = await Promise.all([
          fetchBusinessFieldConfig(nextBusinessId, snapshot),
          fetchCustomFields(nextBusinessId, snapshot),
        ]);
        let nextFieldConfig;
        try { nextFieldConfig = await migrateLegacyFieldConfig(nextBusinessId, rawConfig); }
        catch (err) {
          nextFieldConfig = { ...DEFAULT_FIELD_CONFIG, ...rawConfig };
          if (active) toast.error('Saved columns loaded, but previous display preferences could not be migrated.');
        }
        if (demoDefaultZones.length && !Object.prototype.hasOwnProperty.call(rawConfig || {}, ZONE_META_KEY)) {
          nextFieldConfig[ZONE_META_KEY] = demoDefaultZones;
        }
        if (!active) return;
        setBusinessId(nextBusinessId);
        if (Array.isArray(nextFieldConfig[COLUMN_ORDER_META_KEY])) columnOrderRef.current = nextFieldConfig[COLUMN_ORDER_META_KEY];
        setFieldConfig(nextFieldConfig);
        setCustomFields(nextCustomFields);
      } catch (err) {
        if (active) toast.error('People columns could not be loaded. Refresh to retry. Saved columns are unchanged.');
        console.warn('People column load failed', { status: err?.status || null, name: err?.name || null });
      }
    };
    load();
    return () => { active = false; };
  }, [demoMode, demoDefaultZones]);

  useEffect(() => {
    setColumns((prev) => {
      const built = buildColumns(customFields, fieldConfig);
      const allBuilt = buildColumns(customFields, {});
      const allById = new Map(allBuilt.map((column) => [column.id, column]));
      const order = columnOrderRef.current.filter((id) => allById.has(id));
      prev.forEach((column) => {
        if (allById.has(column.id) && !order.includes(column.id)) order.push(column.id);
      });
      allBuilt.forEach((column) => {
        if (!order.includes(column.id)) order.push(column.id);
      });
      columnOrderRef.current = order;
      const byId = new Map(built.map((col) => [col.id, col]));
      return order.filter((id) => byId.has(id)).map((id) => byId.get(id));
    });
  }, [customFields, fieldConfig]);

  useEffect(() => {
    if (demoMode || !customFields.some((field) => field.type === 'docs')) {
      setPersonDocuments([]);
      return undefined;
    }
    let active = true;
    refreshPersonDocuments().then(() => {
      if (!active) return;
    });
    return () => { active = false; };
  }, [customFields, demoMode, refreshPersonDocuments]);

  useEffect(() => {
    onSchemaChange?.({ columns, customFields, fieldConfig });
  }, [columns, customFields, fieldConfig, onSchemaChange]);

  const measureHeaderMetrics = useCallback(() => {
    if (!zoneOverlayRef.current) return;
    const overlayRect = zoneOverlayRef.current.getBoundingClientRect();
    const nextMetrics = columns
      .map((col, index) => {
        const el = headerRefs.current[col.id];
        if (!el || !zoneOverlayRef.current.contains(el)) return null;
        const rect = el.getBoundingClientRect();
        return {
          id: col.id,
          index,
          left: rect.left - overlayRect.left,
          right: rect.right - overlayRect.left,
          width: rect.width,
          center: rect.left - overlayRect.left + (rect.width / 2),
          eligible: isZoneEligibleColumn(col),
        };
      })
      .filter(Boolean);
    setHeaderMetrics(nextMetrics);
  }, [columns, viewSettings.frozenCount]);

  useLayoutEffect(() => {
    measureHeaderMetrics();
  }, [measureHeaderMetrics]);

  useEffect(() => {
    window.addEventListener('resize', measureHeaderMetrics);
    return () => window.removeEventListener('resize', measureHeaderMetrics);
  }, [measureHeaderMetrics]);

  useEffect(() => {
    if (!zoneOverlayRef.current || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => measureHeaderMetrics());
    observer.observe(zoneOverlayRef.current);
    columns.forEach((column) => {
      const header = headerRefs.current[column.id];
      if (header && zoneOverlayRef.current.contains(header)) observer.observe(header);
    });
    return () => observer.disconnect();
  }, [columns, measureHeaderMetrics]);

  const persistFieldConfig = async (next) => {
    try {
      if (!demoMode) await saveFieldConfig(businessId, next);
      setFieldConfig(next);
      return true;
    } catch (err) {
      toast.error('Column configuration could not be saved. Please retry.');
      return false;
    }
  };

  const handleFieldSave = async (key, config) => {
    const next = { ...fieldConfig, [key]: { ...fieldConfig[key], ...config } };
    try {
      if (isCustomFieldKey(key)) {
        const fieldMeta = customFields.find((field) => field.key === key);
        if (!demoMode) await updateCustomField(key, businessId, {
          label: config.name || key,
          config: { ...(fieldMeta?.config || {}), tableWidth: fieldMeta?.tableWidth,
            description: config.description ?? fieldMeta?.description ?? '', options: config.options ?? fieldMeta?.options ?? [] },
        });
        setCustomFields(fields => fields.map(field => field.key === key ? { ...field, label: config.name || field.label,
          description: config.description ?? field.description ?? '', options: config.options ?? field.options ?? [] } : field));
      }
      if (!await persistFieldConfig(next)) return false;
      setSettingsField(null);
      return true;
    } catch (err) {
      toast.error('Column could not be saved. Please retry.');
      return false;
    }
  };

  const handleFieldHide = async (key) => {
    if (LOCKED_SYSTEM_COLUMNS.has(key)) return false;
    const next = { ...fieldConfig, [key]: { ...fieldConfig[key], hidden: true } };
    try {
      if (isCustomFieldKey(key)) {
        const { [key]: _, ...remainingFieldConfig } = next;
        if (!demoMode) {
          const result = await deleteCustomField(key, businessId);
          setFieldConfig({ ...DEFAULT_FIELD_CONFIG, ...(result.config || {}) });
        } else setFieldConfig(remainingFieldConfig);
        columnOrderRef.current = columnOrderRef.current.filter(id => id !== key);
        setColumns(prev => prev.filter(col => col.id !== key));
        setCustomFields(prev => prev.filter(field => field.key !== key));
      } else {
        if (!await persistFieldConfig(next)) return false;
        setColumns(prev => prev.filter(col => col.id !== key));
      }
      setSettingsField(null);
      return true;
    } catch (err) {
      toast.error('Column could not be deleted. Please retry.');
      return false;
    }
  };
  const handleColorbarRulesChange = (rules) => {
    const nextRules = sanitizeColorbarRuleList(rules);
    setColorbarRules(nextRules);
    if (!demoMode) saveColorbarRules(nextRules);
  };
  const autoSave = useCallback((leadId, field, value) => onUpdateLead(leadId, { [field]: value }), [onUpdateLead]);

  const handleCreateColumn = async (type) => {
    if (!businessId) { toast.error("Business columns are still loading."); return; }
    try {
    if (type === 'docs' && customFields.some((field) => field.type === 'docs')) return;
    const countForType = customFields.filter((field) => field.type === type).length + 1;
    const tableWidth = {
      boolean: '110px',
      text: '180px',
      number: '120px',
      date: '150px',
      select: '140px',
      multi_select: '220px',
      docs: '240px',
    }[type] || '160px';
    const nextField = demoMode
      ? {
          key: `custom_${type}_${Date.now()}`,
          label: type === 'docs' ? 'Docs' : `${type.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase())} Field ${countForType}`,
          description: '',
          type,
          options: [],
          table: true,
          editable: true,
          tableWidth,
          position: customFields.length,
          config: { tableWidth, description: '', options: [] },
          id: `demo_${Date.now()}`,
          createdAt: new Date().toISOString(),
        }
      : await createCustomField(type, customFields, businessId);
    const nextFields = [...customFields, nextField];
    setCustomFields(nextFields);
    setColumns((prev) => [
      ...prev,
      {
        id: nextField.key,
        label: nextField.label,
        width: nextField.tableWidth,
        sortKey: null,
        custom: true,
      },
    ]);
    const icon = { boolean: 'shield', text: 'file-text', number: 'activity', date: 'clock', select: 'tag', multi_select: 'layers', docs: 'file-text' }[type] || 'tag';
    const next = { ...fieldConfig, [nextField.key]: { name: nextField.label, icon } };
    await persistFieldConfig(next);
    setShowColumnOptions(false);
    if (type !== 'docs') setSettingsField(nextField.key);
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const scroller = horizontalScrollRef.current;
        if (!scroller) return;
        scroller.scrollTo({ left: scroller.scrollWidth, behavior: 'smooth' });
      });
    });
    } catch (err) { toast.error('Column could not be created. Please retry.'); }
  };

  const updateColumnOptionsPosition = useCallback(() => {
    const rect = columnOptionsButtonRef.current?.getBoundingClientRect();
    if (!rect) return;
    const menuWidth = 200;
    const left = Math.min(rect.left, window.innerWidth - menuWidth - 12);
    setColumnOptionsPosition({ top: rect.bottom + 8, left: Math.max(12, left) });
  }, []);

  const toggleColumnOptions = () => {
    updateColumnOptionsPosition();
    setShowColumnOptions((open) => !open);
  };

  useEffect(() => {
    if (!showColumnOptions) return undefined;
    updateColumnOptionsPosition();
    const close = (event) => {
      if (columnOptionsButtonRef.current?.contains(event.target)) return;
      if (event.target.closest?.('[data-column-options-menu="true"]')) return;
      setShowColumnOptions(false);
    };
    window.addEventListener('resize', updateColumnOptionsPosition);
    window.addEventListener('scroll', updateColumnOptionsPosition, true);
    document.addEventListener('mousedown', close);
    return () => {
      window.removeEventListener('resize', updateColumnOptionsPosition);
      window.removeEventListener('scroll', updateColumnOptionsPosition, true);
      document.removeEventListener('mousedown', close);
    };
  }, [showColumnOptions, updateColumnOptionsPosition]);

  useEffect(() => {
    const close = () => setContextMenu(null);
    document.addEventListener('click', close);
    return () => document.removeEventListener('click', close);
  }, []);

  useEffect(() => {
    setSelectedIds((prev) => prev.filter((id) => leads.some((lead) => lead.id === id)));
  }, [leads]);

  useEffect(() => {
    if (!zonePaletteId) return undefined;
    const close = (event) => {
      if (event.target.closest?.('[data-zone-palette="true"]')) return;
      setZonePaletteId(null);
    };
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') setZonePaletteId(null);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [zonePaletteId]);

  useEffect(() => {
    if (zonePaletteId) return undefined;
    setZonePreviewColor(null);
    return undefined;
  }, [zonePaletteId]);

  useEffect(() => {
    if (zoneDraft || !zonePaletteId) return undefined;
    const update = () => measureHeaderMetrics();
    window.addEventListener('scroll', update, true);
    window.addEventListener('resize', update);
    return () => {
      window.removeEventListener('scroll', update, true);
      window.removeEventListener('resize', update);
    };
  }, [measureHeaderMetrics, zoneDraft, zonePaletteId]);

  const dc = {
    row: ['py-0', 'py-0.5', 'py-1', 'py-1.5', 'py-2', 'py-2.5', 'py-3', 'py-3.5', 'py-4'][density],
    avatar: ['w-6', 'w-6', 'w-7', 'w-7', 'w-8', 'w-8', 'w-9', 'w-9', 'w-10'][density] + ' ' + ['w-6', 'w-6', 'w-7', 'w-7', 'w-8', 'w-8', 'w-9', 'w-9', 'w-10'][density].replace('w', 'h') + ' rounded-xl',
    avatarText: ['text-[8px]', 'text-[8px]', 'text-[9px]', 'text-[9px]', 'text-[11px]', 'text-[11px]', 'text-[12px]', 'text-[12px]', 'text-[13px]'][density],
  };

  const handleDragStart = (e, index) => {
    setDragIndex(index);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', index);
  };
  const handleDragOver = (e, index) => { e.preventDefault(); if (index !== dragIndex) setDragOverIndex(index); };
  const handleDrop = (e, dropIndex) => {
    e.preventDefault();
    if (dragIndex == null || dragIndex === dropIndex) return;
    moveVisibleColumn(dragIndex, dropIndex);
    setDragIndex(null); setDragOverIndex(null);
  };

  const moveVisibleColumn = useCallback(async (fromIndex, toIndex) => {
    if (!Number.isInteger(fromIndex) || !Number.isInteger(toIndex) || fromIndex === toIndex) return;
    const next = [...columns];
    const [moved] = next.splice(fromIndex, 1);
    if (!moved) return;
    next.splice(toIndex, 0, moved);
    const previousVisibleIds = new Set(columns.map(column => column.id));
    let visibleIndex = 0;
    const reorderedAll = columnOrderRef.current.map(id => previousVisibleIds.has(id) ? next[visibleIndex++]?.id ?? id : id);
    while (visibleIndex < next.length) reorderedAll.push(next[visibleIndex++].id);
    const nextConfig = { ...fieldConfig, [COLUMN_ORDER_META_KEY]: reorderedAll };
    try {
      if (!demoMode) await updateCustomFieldPositions(businessId, reorderedAll.filter(isCustomFieldKey), reorderedAll);
      columnOrderRef.current = reorderedAll;
      setFieldConfig(nextConfig);
      setColumns(next);
    } catch (err) { toast.error('Column order could not be saved. Please retry.'); }
  }, [businessId, demoMode, columns, fieldConfig]);

  const resetColumnOrder = useCallback(async () => {
    const allColumns = buildColumns(customFields, {});
    const order = allColumns.map(column => column.id);
    try {
      if (!demoMode) await updateCustomFieldPositions(businessId, order.filter(isCustomFieldKey), order);
      columnOrderRef.current = order;
      setFieldConfig(prev => ({ ...prev, [COLUMN_ORDER_META_KEY]: order }));
      setColumns(buildColumns(customFields, fieldConfig));
    } catch (err) { toast.error('Column order could not be saved. Please retry.'); }
  }, [businessId, demoMode, customFields, fieldConfig]);

  const setColumnHidden = useCallback((key, hidden) => {
    if (LOCKED_SYSTEM_COLUMNS.has(key)) return;
    persistFieldConfig({
      ...fieldConfig,
      [key]: { ...fieldConfig[key], hidden },
    });
  }, [fieldConfig]);

  const setAllColumnsHidden = useCallback((hidden) => {
    const next = { ...fieldConfig };
    allDataColumns.forEach((column) => {
      if (isColumnLocked(column, next)) return;
      next[column.id] = { ...next[column.id], hidden };
    });
    persistFieldConfig(next);
    updateViewSettings({ frozenCount: 0 });
  }, [allDataColumns, fieldConfig, updateViewSettings]);

  const setFieldIntakeEnabled = useCallback((key, intakeEnabled) => {
    if (key === 'phone' && intakeEnabled === false) return;
    persistFieldConfig({
      ...fieldConfig,
      [key]: { ...fieldConfig[key], intakeEnabled: key === 'phone' ? true : intakeEnabled },
    });
  }, [fieldConfig]);

  const setAllFieldsIntakeEnabled = useCallback((intakeEnabled) => {
    const next = { ...fieldConfig };
    allDataColumns.forEach((column) => {
      next[column.id] = { ...next[column.id], intakeEnabled: column.id === 'phone' ? true : intakeEnabled };
    });
    persistFieldConfig(next);
  }, [allDataColumns, fieldConfig]);

  useEffect(() => {
    onSortRules?.((viewSettings.sortRules || []).filter((rule) => rule.field)
      .map(({ field, direction }) => ({ field, direction })));
  }, [viewSettings.sortRules, onSortRules]);

  const sortedLeads = useMemo(() => {
    if (onSortRules) return leads;
    const rules = (viewSettings.sortRules || []).filter((rule) => rule.field);
    if (!rules.length) return leads;
    return [...leads].sort((a, b) => {
      for (const rule of rules) {
        const aValue = isCustomFieldKey(rule.field) ? getCustomValue(a.custom_fields, rule.field) : a[rule.field];
        const bValue = isCustomFieldKey(rule.field) ? getCustomValue(b.custom_fields, rule.field) : b[rule.field];
        const emptyA = aValue == null || aValue === '';
        const emptyB = bValue == null || bValue === '';
        let result = 0;
        if (emptyA && !emptyB) result = 1;
        else if (!emptyA && emptyB) result = -1;
        else if (Array.isArray(aValue) || Array.isArray(bValue)) result = String(aValue || '').localeCompare(String(bValue || ''));
        else if (!Number.isNaN(parseFloat(aValue)) && !Number.isNaN(parseFloat(bValue))) result = parseFloat(aValue) - parseFloat(bValue);
        else result = String(aValue || '').localeCompare(String(bValue || ''), undefined, { sensitivity: 'base' });
        if (result !== 0) return rule.direction === 'desc' ? -result : result;
      }
      return 0;
    });
  }, [leads, viewSettings.sortRules, onSortRules]);

  const [viewport, setViewport] = useState({ top: 0, height: 0 });
  const [measuredHeights, setMeasuredHeights] = useState(() => new Map());
  const rowHeight = 32 + density * 4 + 1;
  // A multi-select can wrap. Both panes share measured heights and the same offsets.
  const offsets = useMemo(() => {
    const positions = [0];
    for (const row of sortedLeads) {
      positions.push(positions[positions.length - 1] + (measuredHeights.get(row.id) || rowHeight));
    }
    return positions;
  }, [sortedLeads, measuredHeights, rowHeight]);
  const indexAt = (y) => {
    let lo = 0;
    let hi = leads.length;
    while (lo < hi) {
      const middle = Math.floor((lo + hi) / 2);
      if (offsets[middle + 1] <= y) lo = middle + 1;
      else hi = middle;
    }
    return lo;
  };
  const first = loadMore ? Math.max(0, indexAt(viewport.top) - 5) : 0;
  const last = loadMore ? Math.min(leads.length, indexAt(viewport.top + viewport.height) + 7) : leads.length;
  const visibleLeads = sortedLeads.slice(first, last);
  const spacers = { paddingTop: offsets[first] };
  const remainingHeight = offsets[leads.length] - offsets[last];
  const measureViewport = useCallback(() => {
    const node = tableScrollRef.current;
    if (!loadMore || phoneView || !node?.clientHeight) return;
    const top = Math.floor(node.scrollTop / rowHeight) * rowHeight;
    const height = node.clientHeight;
    setViewport((old) => old.top === top && old.height === height ? old : { top, height });
    if (hasMore && !loading && node.scrollHeight - node.scrollTop - height < rowHeight * 15) loadMore();
  }, [phoneView, hasMore, loading, loadMore, rowHeight]);

  useLayoutEffect(() => {
    const node = tableScrollRef.current;
    if (!loadMore || !node || phoneView) return;
    measureViewport();
    const observer = new ResizeObserver(measureViewport);
    observer.observe(node);
    return () => observer.disconnect();
  }, [measureViewport, loadMore, phoneView, leads.length]);

  useLayoutEffect(() => {
    setMeasuredHeights(new Map());
  }, [density, columns, viewSettings.frozenCount, phoneView]);

  useLayoutEffect(() => {
    const node = tableScrollRef.current;
    if (!loadMore || !node || phoneView || showInitialLoader) return;
    const rows = node.querySelectorAll('[data-person-row]');
    const measure = () => {
      const heights = new Map();
      for (const row of rows) {
        const id = sortedLeads[Number(row.dataset.personRow)]?.id;
        if (id == null || !row.offsetHeight) continue;
        // Measure the intrinsic cells, not the row's own minHeight or its
        // changing first-child divider. Both panes must agree on one height.
        let contentHeight = 32;
        for (const cell of row.children) {
          if (cell.classList.contains('shrink-0')) contentHeight = Math.max(contentHeight, cell.offsetHeight);
        }
        const height = contentHeight + density * 4 + 1;
        heights.set(id, Math.max(heights.get(id) || 0, height));
      }
      setMeasuredHeights((old) => {
        if (![...heights].some(([id, height]) => (old.get(id) || rowHeight) !== height)) return old;
        const updated = new Map(old);
        for (const [id, height] of heights) {
          if (height === rowHeight) updated.delete(id);
          else updated.set(id, height);
        }
        return updated;
      });
    };
    const observer = new ResizeObserver(measure);
    rows.forEach((row) => {
      for (const cell of row.children) {
        if (cell.classList.contains('shrink-0')) observer.observe(cell);
      }
    });
    return () => observer.disconnect();
  }, [loadMore, phoneView, showInitialLoader, first, last, sortedLeads, rowHeight, columns, viewSettings.frozenCount]);

  useEffect(() => {
    if (!loadMore) return;
    if (tableScrollRef.current) tableScrollRef.current.scrollTop = 0;
    setViewport((old) => ({ ...old, top: 0 }));
  }, [searchQuery, sourceFilter, viewSettings.sortRules]);

  const frozenCount = Math.min(Math.max(viewSettings.frozenCount || 0, 0), columns.length);

  useLayoutEffect(() => {
    const source = horizontalScrollRef.current;
    const sticky = stickyHorizontalScrollRef.current;
    const content = stickyHorizontalContentRef.current;
    if (!source || !sticky || !content) return undefined;
    let proxyDrivenScrollLeft = null;
    const updateWidth = () => {
      content.style.width = `${source.scrollWidth}px`;
      sticky.scrollLeft = source.scrollLeft;
    };
    const onSourceScroll = () => {
      const wasProxyDriven = proxyDrivenScrollLeft !== null
        && Math.abs(source.scrollLeft - proxyDrivenScrollLeft) < 1;
      proxyDrivenScrollLeft = null;
      if (!wasProxyDriven) sticky.scrollLeft = source.scrollLeft;
    };
    const onStickyScroll = () => {
      proxyDrivenScrollLeft = sticky.scrollLeft;
      source.scrollLeft = sticky.scrollLeft;
    };
    const onHorizontalScroll = () => {
      if (headerScrollRef.current) headerScrollRef.current.scrollLeft = source.scrollLeft;
    };
    updateWidth();
    source.addEventListener('scroll', onSourceScroll, { passive: true });
    source.addEventListener('scroll', onHorizontalScroll, { passive: true });
    sticky.addEventListener('scroll', onStickyScroll, { passive: true });
    if (headerScrollRef.current) headerScrollRef.current.scrollLeft = source.scrollLeft;
    const observer = new ResizeObserver(updateWidth);
    observer.observe(source);
    if (source.firstElementChild) observer.observe(source.firstElementChild);
    return () => {
      source.removeEventListener('scroll', onSourceScroll);
      source.removeEventListener('scroll', onHorizontalScroll);
      sticky.removeEventListener('scroll', onStickyScroll);
      observer.disconnect();
    };
  }, [columns.length, leads.length, frozenCount, headerPortalTarget]);

  const frozenSnapTargets = useMemo(() => {
    const dataColumns = columns
      .map((column, index) => ({ column, index }))
      .filter(({ column }) => !['select', 'avatar'].includes(column.id));
    if (!dataColumns.length) return [{ count: 0, left: 0 }];

    const rowPadding = 20;
    const columnGap = 12;
    let cursor = rowPadding;
    const bounds = columns.map((column) => {
      const left = cursor;
      const width = parseColumnWidth(column.width);
      const right = left + width;
      cursor = right + columnGap;
      return { left, right, width };
    });

    const targets = [{ count: 0, left: bounds[dataColumns[0].index].left / 2 }];
    dataColumns.slice(1).forEach(({ index }) => {
      const previous = bounds[index - 1];
      const current = bounds[index];
      targets.push({ count: index, left: (previous.right + current.left) / 2 });
    });
    targets.push({ count: columns.length, left: bounds[columns.length - 1].right + 24 });
    return targets;
  }, [columns]);

  const frozenDividerLeft = useMemo(() => (
    frozenSnapTargets.find((target) => target.count === frozenCount)?.left ?? frozenSnapTargets[0]?.left ?? 0
  ), [frozenCount, frozenSnapTargets]);
  const frozenHandleLeft = frozenDividerLeft;
  const frozenColumns = useMemo(() => columns.slice(0, frozenCount), [columns, frozenCount]);
  const scrollableColumns = useMemo(() => columns.slice(frozenCount), [columns, frozenCount]);
  const frozenPaneWidth = frozenCount > 0 ? frozenDividerLeft : 0;
  const splitPaneScrollPadding = frozenCount > 0 ? 6 : 20;

  const findClosestFrozenBoundary = useCallback((clientX) => {
    const rowRect = headerRowRef.current?.getBoundingClientRect();
    if (!rowRect) return 0;
    const relativeX = clientX - rowRect.left;
    const closestTarget = frozenSnapTargets.reduce((closest, target) => (
      Math.abs(target.left - relativeX) < Math.abs(closest.left - relativeX) ? target : closest
    ), frozenSnapTargets[0] || { count: 0, left: 0 });
    return closestTarget.count;
  }, [frozenSnapTargets]);

  const handleFrozenPointerDown = useCallback((event) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDraggingFrozenDivider(true);
    const move = (moveEvent) => {
      updateViewSettings({ frozenCount: findClosestFrozenBoundary(moveEvent.clientX) });
    };
    const up = (upEvent) => {
      updateViewSettings({ frozenCount: findClosestFrozenBoundary(upEvent.clientX) });
      setIsDraggingFrozenDivider(false);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up, { once: true });
  }, [findClosestFrozenBoundary, updateViewSettings]);

  const persistZones = useCallback((nextZones) => {
    persistFieldConfig({ ...fieldConfig, [ZONE_META_KEY]: nextZones });
  }, [fieldConfig]);

  const findClosestZoneMetric = useCallback((clientX) => {
    if (!zoneOverlayRef.current || headerMetrics.length === 0) return null;
    const overlayRect = zoneOverlayRef.current.getBoundingClientRect();
    const relativeX = clientX - overlayRect.left;
    const eligibleMetrics = headerMetrics.filter((metric) => metric.eligible);
    if (!eligibleMetrics.length) return null;
    const containing = eligibleMetrics.find((metric) => relativeX >= metric.left && relativeX <= metric.right);
    if (containing) return containing;
    return eligibleMetrics.reduce((closest, metric) => (
      Math.abs(metric.center - relativeX) < Math.abs(closest.center - relativeX) ? metric : closest
    ), eligibleMetrics[0]);
  }, [headerMetrics]);

  const handleZonePointerDown = useCallback((event, startIndex) => {
    event.preventDefault();
    event.stopPropagation();
    const startMetric = headerMetrics.find((metric) => metric.index === startIndex && metric.eligible);
    if (!startMetric) return;
    setZonePaletteId(null);
    setZoneDraft({ startIndex, currentIndex: startIndex });
    const handlePointerMove = (moveEvent) => {
      const nextMetric = findClosestZoneMetric(moveEvent.clientX);
      if (!nextMetric) return;
      setZoneDraft((prev) => (prev ? { ...prev, currentIndex: nextMetric.index } : prev));
    };
    const handlePointerUp = (upEvent) => {
      const endMetric = findClosestZoneMetric(upEvent.clientX);
      setZoneDraft(null);
      if (endMetric && startIndex !== endMetric.index) {
        const startCol = columns[startIndex];
        const endCol = columns[endMetric.index];
        if (isZoneEligibleColumn(startCol) && isZoneEligibleColumn(endCol)) {
          const proposedStartIndex = Math.min(startIndex, endMetric.index);
          const proposedEndIndex = Math.max(startIndex, endMetric.index);
          const metricsById = new Map(headerMetrics.map((metric) => [metric.id, metric]));
          const existingZoneRanges = zones
            .map((zone) => {
              const start = metricsById.get(zone.startColumnId);
              const end = metricsById.get(zone.endColumnId);
              if (!start || !end) return null;
              return {
                startIndex: Math.min(start.index, end.index),
                endIndex: Math.max(start.index, end.index),
              };
            })
            .filter(Boolean);
          const wouldExceedOverlapLimit = Array.from(
            { length: proposedEndIndex - proposedStartIndex + 1 },
            (_, offset) => proposedStartIndex + offset,
          ).some((columnIndex) => {
            const overlappingCount = existingZoneRanges.filter((zone) => (
              zone.startIndex <= columnIndex && zone.endIndex >= columnIndex
            )).length;
            return overlappingCount >= 2;
          });
          if (wouldExceedOverlapLimit) {
            window.removeEventListener('pointermove', handlePointerMove);
            window.removeEventListener('pointerup', handlePointerUp);
            return;
          }
          const nextZone = {
            id: `zone_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
            startColumnId: startCol.id,
            endColumnId: endCol.id,
            color: ZONE_SWATCHES[1],
          };
          persistZones([...zones, nextZone]);
          setZonePaletteId(nextZone.id);
        }
      }
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
    };
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp, { once: true });
  }, [columns, findClosestZoneMetric, headerMetrics, persistZones, zones]);

  const toggleSelectedId = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((current) => current !== id) : [...prev, id]));
  };

  const handleContextMenu = (event, leadId) => {
    event.preventDefault();
    setContextMenu({
      leadId,
      x: event.clientX,
      y: event.clientY,
    });
  };

  const handleDeleteRecords = async (ids) => {
    if (!ids.length) return;
    try {
      await onDeleteMany(ids);
      setSelectedIds((prev) => prev.filter((id) => !ids.includes(id)));
    } catch (err) {
      // The page displays the save error and restores any row that could not be deleted.
    } finally {
      setContextMenu(null);
    }
  };

  const zoneLayouts = useMemo(() => {
    const metricsById = new Map(headerMetrics.map((metric) => [metric.id, metric]));
    const prepared = zones
      .map((zone) => {
        const startMetric = metricsById.get(zone.startColumnId);
        const endMetric = metricsById.get(zone.endColumnId);
        if (!startMetric || !endMetric || !startMetric.eligible || !endMetric.eligible) return null;
        const startIndex = Math.min(startMetric.index, endMetric.index);
        const endIndex = Math.max(startMetric.index, endMetric.index);
        const left = Math.min(startMetric.left, endMetric.left);
        const right = Math.max(startMetric.right, endMetric.right);
        return {
          ...zone,
          displayColor: zonePaletteId === zone.id && zonePreviewColor ? zonePreviewColor : zone.color,
          startIndex,
          endIndex,
          left,
          right,
          width: right - left,
          center: left + ((right - left) / 2),
        };
      })
      .filter(Boolean);
    return assignZoneLanes(prepared);
  }, [headerMetrics, zonePaletteId, zonePreviewColor, zones]);

  const draftSpan = useMemo(() => {
    if (!zoneDraft) return null;
    const startIndex = Math.min(zoneDraft.startIndex, zoneDraft.currentIndex);
    const endIndex = Math.max(zoneDraft.startIndex, zoneDraft.currentIndex);
    const metrics = headerMetrics.filter((metric) => metric.eligible && metric.index >= startIndex && metric.index <= endIndex);
    if (!metrics.length) return null;
    const left = metrics[0].left;
    const right = metrics[metrics.length - 1].right;
    return {
      startIndex,
      endIndex,
      metrics,
      left,
      right,
      width: right - left,
      center: left + ((right - left) / 2),
      top: 3,
    };
  }, [headerMetrics, zoneDraft]);

  const hoveredZoneMetric = useMemo(() => (
    hoveredZoneColumnId ? headerMetrics.find((metric) => metric.id === hoveredZoneColumnId && metric.eligible) || null : null
  ), [headerMetrics, hoveredZoneColumnId]);

  const zonePalette = useMemo(() => zoneLayouts.find((zone) => zone.id === zonePaletteId) || null, [zoneLayouts, zonePaletteId]);
  const zonePalettePosition = zonePalette && zoneOverlayRef.current && headerStickyRef.current
    ? {
        left: zoneOverlayRef.current.getBoundingClientRect().left + zonePalette.center,
        top: headerStickyRef.current.getBoundingClientRect().top,
      }
    : null;

  const zoneCandidateRange = draftSpan ? new Set(draftSpan.metrics.map((metric) => metric.id)) : null;
  const renderHeaderColumn = (col, index) => (
    <DraggableHeader
      key={col.id}
      col={col}
      index={index}
      sortBy={viewSettings.sortRules?.[0]?.field || null}
      sortDir={viewSettings.sortRules?.[0]?.direction || null}
      onSort={handleHeaderSort}
      onDragStart={handleDragStart}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
      onDragEnd={() => { setDragIndex(null); setDragOverIndex(null); }}
      isDragging={dragIndex === index}
      dragOverIndex={dragOverIndex}
      fieldConfig={fieldConfig}
      onFieldSettings={setSettingsField}
      headerRef={(node) => {
        if (node) headerRefs.current[col.id] = node;
        else delete headerRefs.current[col.id];
      }}
      isZoneCandidate={zoneCandidateRange?.has(col.id)}
    />
  );

  const columnValuePadding = (col) => {
    if (col.id === 'avatar' || col.id === 'select') return 'shrink-0';
    return ICONS[fieldConfig[col.id]?.icon] ? 'shrink-0 pl-5' : 'shrink-0 pl-1';
  };

  const renderLeadColumn = (col, lead) => (
    <div
      key={col.id}
      style={{
        width: col.width,
        minWidth: col.width,
        ...(demoEntrance ? { '--crm-cell-index': columns.findIndex((column) => column.id === col.id) } : {}),
      }}
      className={`${columnValuePadding(col)} ${demoEntrance ? 'crm-demo-entrance-cell' : ''}`}
    >
      <LeadCell colId={col.id} lead={lead} dc={dc} autoSave={autoSave} onSelect={onSelect} fieldConfig={fieldConfig} customFields={customFields} documents={personDocumentsById.get(String(lead.id)) || []} onOpenDocuments={(person, initialDocument) => setDocumentViewer({ person, initialDocument })} selection={{ anySelected, isSelected: selectedIds.includes(lead.id), toggle: toggleSelectedId }} />
    </div>
  );
  const renderCreateColumn = (col, index) => (
    <div
      key={col.id}
      style={{ width: col.width, minWidth: col.width }}
      className={`${columnValuePadding(col)} ${index <= 1 ? 'flex items-center text-zinc-700' : ''}`}
    >
      <span className="text-transparent select-none">.</span>
    </div>
  );

  const renderColorbar = (lead) => {
    const matchedRule = evaluateColorbar(lead, colorbarRules);
    if (!matchedRule) return null;
    const colors = matchedRule.colors || ['#6366f1'];
    const animation = matchedRule.animation || 'none';
    const solidColor = colors[0];
    return (
      <div className="absolute left-0 top-0 bottom-0 w-[3px] pointer-events-none" style={{ top: '10%', bottom: '10%' }}>
        <span
          className="absolute pointer-events-none"
          style={{
            inset: '-40% -55%',
            left: '1px',
            top: '0%',
            width: '2px',
            height: '100%',
            transform: animation === 'sweep' ? 'translateX(-115%) skewX(-16deg)' : 'none',
            background: animation === 'pulse'
              ? `linear-gradient(180deg, ${solidColor}00 0%, ${solidColor}32 18%, ${solidColor}66 50%, ${solidColor}32 82%, ${solidColor}00 100%)`
              : animation === 'sweep'
                ? `linear-gradient(110deg, transparent 34%, ${colors[0]}04 42%, ${colors[0]}12 47%, ${colors[0]}20 50%, ${colors[colors.length - 1]}2a 52%, ${colors[0]}20 55%, ${colors[0]}12 60%, ${colors[0]}04 66%, transparent 74%)`
                : `linear-gradient(180deg, ${solidColor}00 0%, ${solidColor}18 12%, ${solidColor}30 50%, ${solidColor}18 88%, ${solidColor}00 100%)`,
            backgroundSize: animation === 'sweep' ? '260% 100%' : '100% 100%',
            animation: animation === 'sweep'
              ? 'colorbarSweep 1.55s cubic-bezier(0.22, 1, 0.36, 1) infinite'
              : animation === 'pulse'
                ? 'colorbarPulse 1.8s ease-in-out infinite'
                : 'none',
            mixBlendMode: animation === 'sweep' ? 'screen' : 'normal',
            filter: animation === 'sweep' ? 'blur(0.8px)' : 'blur(9px)',
            opacity: animation === 'sweep' ? 0.7 : 0.3,
          }}
        />
        <span
          className="absolute inset-y-0 left-[1px] w-px rounded-full"
          style={{
            background: colors.length > 1
              ? `linear-gradient(180deg, ${colors[0]}AA 0%, ${colors[0]} 12%, ${colors[colors.length - 1]} 88%, ${colors[colors.length - 1]}AA 100%)`
              : `linear-gradient(180deg, ${solidColor}AA 0%, ${solidColor} 12%, ${solidColor} 88%, ${solidColor}AA 100%)`,
            backgroundSize: animation === 'sweep' ? '100% 360%' : '100% 100%',
            opacity: animation === 'pulse' ? 0.85 : 1,
            boxShadow: animation === 'pulse'
              ? `0 0 0 1px ${solidColor}44, 0 0 18px ${solidColor}55`
              : animation === 'sweep'
                ? `0 0 14px ${solidColor}45`
                : `0 0 12px ${solidColor}35`,
            animation: animation === 'sweep'
              ? 'colorbarSweep 1.8s linear infinite'
              : animation === 'pulse'
                ? 'colorbarPulse 1.8s ease-in-out infinite'
                : 'none',
          }}
        />
      </div>
    );
  };

  const renderNewRecordEmptyState = () => (
    <div className="absolute inset-0 z-30 flex items-center justify-center px-6">
      <button
        type="button"
        onClick={onCreateInline}
        aria-label="Add your first record"
        className="group flex max-w-[340px] flex-col items-center text-center focus:outline-none"
      >
        <span className="flex h-28 w-28 items-center justify-center rounded-full bg-white text-slate-950 shadow-2xl transition-all duration-300 group-hover:-translate-y-1 group-hover:scale-[1.03] group-hover:shadow-white/25 group-active:scale-95">
          <Plus className="h-12 w-12 transition-transform duration-500" strokeWidth={2.5} />
        </span>
        <span className="mt-5 text-lg font-semibold leading-6 tracking-[-0.035em] text-zinc-300 transition-colors duration-300 group-hover:text-white">
          Add your first record
        </span>
        <span className="mt-2 max-w-[280px] text-xs leading-5 text-zinc-500">
          Create a customer record your receptionist can recognize and assist.
        </span>
      </button>
    </div>
  );

  const renderPeopleLoader = () => (
    <div className="dashboard-mobile-viewport-loader absolute inset-0 z-30 flex items-center justify-center px-6">
      <CubePreloader size={22} />
    </div>
  );

  const renderSplitTable = () => (
    <div ref={tableScrollRef} onScroll={loadMore ? measureViewport : undefined} style={loadMore ? { overflowAnchor: 'none' } : undefined} className="relative flex-1 overflow-y-auto overflow-x-hidden custom-scrollbar">
      <div className="sticky top-0 z-20 flex min-w-0 border-b border-white/[0.04] bg-[#0a0a0a]/95 backdrop-blur-sm">
        <div
          className="shrink-0 overflow-hidden border-r border-white/[0.04]"
          style={{ width: frozenPaneWidth, minWidth: frozenPaneWidth }}
        >
          {frozenCount > 0 && (
            <div className="flex items-center gap-3 py-2 pl-5 pr-0 group" style={{ paddingTop: '15px' }}>
              {frozenColumns.map((col) => renderHeaderColumn(col, columns.findIndex((column) => column.id === col.id)))}
            </div>
          )}
        </div>
        <div ref={setHeaderScrollNode} className="min-w-0 flex-1 overflow-hidden" />
      </div>
      <div ref={headerRowRef} className="relative flex min-w-0">
        <div
          className="shrink-0 overflow-hidden border-r border-white/[0.04] bg-[#0a0a0a]"
          style={{ width: frozenPaneWidth, minWidth: frozenPaneWidth }}
        >
          <div className="divide-y divide-white/[0.02]" style={spacers}>
            {!showInitialLoader && frozenCount > 0 && visibleLeads.map((lead, idx) => {
              const isJustAdded = justAddedLeadIds.includes(lead.id);
              const isRowSelected = selectedId === lead.id;
              const isRowBulkSelected = selectedIds.includes(lead.id);
              return (
                <motion.div
                  key={`frozen-${lead._clientKey || lead.id}`}
                  data-person-row={loadMore ? first + idx : undefined}
                  initial={loadMore ? false : { opacity: 0, y: 3 }}
                  animate={loadMore ? undefined : { opacity: 1, y: 0 }}
                  transition={loadMore ? undefined : { delay: Math.min(idx * 0.012, 0.35) }}
                  onContextMenu={(event) => handleContextMenu(event, lead.id)}
                  className={`group pl-5 pr-0 ${dc.row} flex items-center gap-3 transition-colors duration-150 relative ${demoEntrance ? 'crm-demo-entrance-row' : ''} ${isRowSelected ? 'bg-white/[0.02]' : 'hover:bg-white/[0.02]'} ${isRowBulkSelected ? 'bg-white/[0.02]' : ''}`}
                  style={{
                    ...(demoEntrance ? { '--crm-row-index': idx } : {}),
                    minHeight: loadMore ? offsets[first + idx + 1] - offsets[first + idx] - (idx === 0 ? 1 : 0) : undefined,
                  }}
                >
                  {isJustAdded && (
                    <motion.div
                      initial={{ opacity: 0, backgroundPosition: '-140% 0%' }}
                      animate={{ opacity: [0, 0.6, 0], backgroundPosition: ['-140% 0%', '140% 0%'] }}
                      transition={{ duration: 0.72, ease: [0.22, 1, 0.36, 1] }}
                      className="pointer-events-none absolute inset-0 z-10"
                      style={{
                        backgroundImage: 'linear-gradient(102deg, rgba(255,255,255,0) 0%, rgba(255,255,255,0) 32%, rgba(255,255,255,0.028) 44%, rgba(255,255,255,0.09) 50%, rgba(255,255,255,0.028) 56%, rgba(255,255,255,0) 68%, rgba(255,255,255,0) 100%)',
                        backgroundRepeat: 'no-repeat',
                        backgroundSize: '42% 100%',
                        filter: 'blur(10px)',
                        mixBlendMode: 'screen',
                      }}
                    />
                  )}
                  {renderColorbar(lead, 'cb-frozen')}
                  {frozenColumns.map((col) => renderLeadColumn(col, lead))}
                </motion.div>
              );
            })}
            {!showInitialLoader && leads.length > 0 && frozenCount > 0 && (
              <button
                type="button"
                onClick={onCreateInline}
                style={{ marginTop: remainingHeight }}
                className={`w-full pl-5 pr-0 ${dc.row} flex items-center gap-3 text-left transition-colors duration-150 hover:bg-white/[0.02]`}
              >
                {frozenColumns.map((col) => renderCreateColumn(col, columns.findIndex((column) => column.id === col.id)))}
              </button>
            )}
          </div>
        </div>
        {!demoMode && (
          <div
            className="pointer-events-none absolute top-0 z-[80] h-0 w-0"
            style={{ left: frozenCount > 0 ? frozenPaneWidth : frozenHandleLeft }}
          >
            {isDraggingFrozenDivider && (
              <div className="absolute top-0 h-[calc(100vh-220px)] border-l border-dotted border-zinc-300/35" />
            )}
            <button
              type="button"
              onPointerDown={handleFrozenPointerDown}
              className="pointer-events-auto absolute -left-[10px] top-[18px] flex h-5 w-5 -translate-y-1/2 cursor-ew-resize items-center justify-center rounded-full border border-white/[0.08] bg-[#101010]/95 text-zinc-500 transition-colors hover:border-white/20 hover:text-white"
              aria-label="Drag frozen column divider"
            >
              <GripVertical size={10} />
            </button>
          </div>
        )}
        <div ref={horizontalScrollRef} className="crm-horizontal-scroll min-w-0 flex-1 overflow-x-auto overflow-y-visible custom-scrollbar">
          <div className="min-w-max">
            {headerPortalTarget && createPortal(
            <div ref={headerStickyRef} className="min-w-max border-b border-white/[0.04] bg-[#0a0a0a]/95 backdrop-blur-sm overflow-visible">
              <div ref={zoneOverlayRef} className="relative">
                <div className="hidden" style={{ left: frozenCount > 0 ? 0 : frozenHandleLeft }}>
                  {isDraggingFrozenDivider && <div className="absolute top-0 h-[calc(100vh-220px)] border-l border-dotted border-zinc-300/35" />}
                </div>
                <div className="hidden" style={{ left: frozenCount > 0 ? 0 : frozenHandleLeft }}>
                  <button
                    type="button"
                    onPointerDown={handleFrozenPointerDown}
                    className="pointer-events-auto absolute -left-[10px] top-[18px] flex h-5 w-5 -translate-y-1/2 cursor-ew-resize items-center justify-center rounded-full border border-white/[0.08] bg-[#101010]/95 text-zinc-500 transition-colors hover:border-white/20 hover:text-white"
                    aria-label="Drag frozen column divider"
                  >
                    <GripVertical size={10} />
                  </button>
                </div>
                <div className="absolute inset-x-0 top-0 h-6">
                  {headerMetrics.filter((metric) => metric.eligible).map((metric) => (
                    <button
                      key={`zone-hit-${metric.id}`}
                      type="button"
                      onPointerDown={(event) => handleZonePointerDown(event, metric.index)}
                      onMouseEnter={() => setHoveredZoneColumnId(metric.id)}
                      onMouseLeave={() => setHoveredZoneColumnId((current) => (current === metric.id ? null : current))}
                      className="absolute top-[1px] h-4 z-20"
                      style={{ left: metric.left + 4, width: Math.max(metric.width - 8, 0) }}
                      aria-label={`Create zone from ${fieldConfig[metric.id]?.name || columns[metric.index]?.label || metric.id}`}
                    />
                  ))}
                  {draftSpan?.metrics.map((metric) => (
                    <motion.div
                      key={`draft-glow-${metric.id}`}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="pointer-events-none absolute top-0 bottom-1 rounded-b-xl"
                      style={{
                        left: metric.left + 2,
                        width: Math.max(metric.width - 4, 0),
                        background: 'linear-gradient(180deg, rgba(125,211,252,0.14), rgba(125,211,252,0.04) 55%, transparent 100%)',
                      }}
                    />
                  ))}
                  {zoneLayouts.map((zone) => (
                    <button
                      key={zone.id}
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        setZonePaletteId(zone.id);
                      }}
                      onMouseEnter={() => setZonePaletteId(zone.id)}
                      className="absolute z-10 rounded-full pointer-events-auto"
                      style={{ left: zone.left, width: zone.width, top: Math.max(zone.top - 10, 0), height: 22 }}
                      aria-label="Edit zone color"
                    >
                      <span
                        className={`absolute blur-[9px] opacity-26 ${demoEntrance ? 'crm-demo-entrance-zone-glow' : ''}`}
                        style={{
                          left: '2%',
                          width: '96%',
                          top: zone.top - Math.max(zone.top - 6, 0) + 1,
                          height: 8,
                          background: `radial-gradient(ellipse at center top, ${zone.displayColor}14 0%, ${zone.displayColor}10 34%, ${zone.displayColor}00 78%), linear-gradient(90deg, transparent 0%, ${zone.displayColor}14 10%, ${zone.displayColor}30 50%, ${zone.displayColor}14 90%, transparent 100%)`,
                        }}
                      />
                      <span
                        className={`absolute inset-x-0 h-px rounded-full ${demoEntrance ? 'crm-demo-entrance-zone-line' : ''}`}
                        style={{
                          top: zone.top - Math.max(zone.top - 6, 0),
                          background: `linear-gradient(90deg, ${zone.displayColor}AA 0%, ${zone.displayColor} 12%, ${zone.displayColor} 88%, ${zone.displayColor}AA 100%)`,
                          boxShadow: zonePaletteId === zone.id ? `0 0 0 1px ${zone.displayColor}44, 0 0 18px ${zone.displayColor}55` : `0 0 12px ${zone.displayColor}35`,
                        }}
                      />
                    </button>
                  ))}
                  {draftSpan && (
                    <motion.div
                      initial={{ opacity: 0, scaleX: 0.98 }}
                      animate={{ opacity: 1, scaleX: 1 }}
                      exit={{ opacity: 0 }}
                      className="pointer-events-none absolute h-4"
                      style={{ left: draftSpan.left, width: draftSpan.width, top: 0 }}
                    >
                      <span
                        className="absolute h-[8px] blur-[9px]"
                        style={{
                          left: '2%',
                          top: '3px',
                          width: '96%',
                          background: 'radial-gradient(ellipse at center top, rgba(125,211,252,0.12) 0%, rgba(125,211,252,0.09) 34%, rgba(125,211,252,0) 78%), linear-gradient(90deg, transparent 0%, rgba(125,211,252,0.1) 10%, rgba(125,211,252,0.22) 50%, rgba(125,211,252,0.1) 90%, transparent 100%)',
                        }}
                      />
                      <span className="absolute inset-x-0 top-[3px] h-px rounded-full bg-cyan-200 shadow-[0_0_16px_rgba(125,211,252,0.55)]" />
                    </motion.div>
                  )}
                  {!zoneDraft && hoveredZoneMetric && (
                    <motion.div
                      initial={{ opacity: 0, scaleX: 0.94 }}
                      animate={{ opacity: 1, scaleX: 1 }}
                      exit={{ opacity: 0, scaleX: 0.94 }}
                      className="pointer-events-none absolute h-4"
                      style={{ left: hoveredZoneMetric.left, width: hoveredZoneMetric.width, top: 0 }}
                    >
                      <span className="absolute left-1/2 -top-5 z-30 -translate-x-1/2 whitespace-nowrap rounded-md border border-white/[0.04] bg-white/[0.02] px-2 py-1 text-[10px] font-medium leading-none text-zinc-500 shadow-[0_8px_20px_rgba(0,0,0,0.2)]">
                        click and drag to create zone
                      </span>
                      <span className="absolute inset-x-1 top-[3px] h-px rounded-full bg-white/20 shadow-[0_0_10px_rgba(255,255,255,0.08)]" />
                    </motion.div>
                  )}
                </div>
                <div className="flex items-center gap-3 py-2 pr-5 group" style={{ paddingTop: '15px', paddingLeft: splitPaneScrollPadding }}>
                  {scrollableColumns.map((col) => renderHeaderColumn(col, columns.findIndex((column) => column.id === col.id)))}
                  <div className="shrink-0 pl-1">
                    <button
                      ref={columnOptionsButtonRef}
                      type="button"
                      onClick={toggleColumnOptions}
                      className="group flex h-7 w-7 items-center justify-center rounded-xl bg-white/[0.025] text-zinc-600 transition-all duration-300 hover:bg-white/[0.05] hover:text-white"
                      aria-label="Add column"
                    >
                      <Plus size={13} className="transition-transform duration-300 ease-out group-hover:[transform:rotateY(180deg)]" />
                    </button>
                  </div>
                  {showColumnOptions && <div className="w-[190px] shrink-0" />}
                </div>
              </div>
            </div>, headerPortalTarget)}

            <div className="divide-y divide-white/[0.02]" style={spacers}>
              {showInitialLoader ? null : leads.length === 0 ? null : (
                <>
                  {visibleLeads.map((lead, idx) => {
                    const isJustAdded = justAddedLeadIds.includes(lead.id);
                    const isRowSelected = selectedId === lead.id;
                    const isRowBulkSelected = selectedIds.includes(lead.id);
                    return (
                      <motion.div
                        key={lead._clientKey || lead.id}
                        data-person-row={loadMore ? first + idx : undefined}
                        initial={loadMore ? false : { opacity: 0, y: 3 }}
                        animate={loadMore ? undefined : { opacity: 1, y: 0 }}
                        transition={loadMore ? undefined : { delay: Math.min(idx * 0.012, 0.35) }}
                        onContextMenu={(event) => handleContextMenu(event, lead.id)}
                        className={`group pr-5 ${dc.row} flex items-center gap-3 min-w-max transition-all duration-150 relative ${demoEntrance ? 'crm-demo-entrance-row' : ''} ${isRowSelected ? 'bg-white/[0.02]' : 'hover:bg-white/[0.02]'} ${isRowBulkSelected ? 'bg-white/[0.02]' : ''}`}
                        style={{
                          paddingLeft: splitPaneScrollPadding,
                          minHeight: loadMore ? offsets[first + idx + 1] - offsets[first + idx] - (idx === 0 ? 1 : 0) : undefined,
                          ...(demoEntrance ? { '--crm-row-index': idx } : {}),
                        }}
                      >
                        {isJustAdded && (
                          <motion.div
                            initial={{ opacity: 0, backgroundPosition: '-140% 0%' }}
                            animate={{ opacity: [0, 0.6, 0], backgroundPosition: ['-140% 0%', '140% 0%'] }}
                            transition={{ duration: 0.72, ease: [0.22, 1, 0.36, 1] }}
                            className="pointer-events-none absolute inset-0 z-10"
                            style={{
                              backgroundImage: 'linear-gradient(102deg, rgba(255,255,255,0) 0%, rgba(255,255,255,0) 32%, rgba(255,255,255,0.028) 44%, rgba(255,255,255,0.09) 50%, rgba(255,255,255,0.028) 56%, rgba(255,255,255,0) 68%, rgba(255,255,255,0) 100%)',
                              backgroundRepeat: 'no-repeat',
                              backgroundSize: '42% 100%',
                              filter: 'blur(10px)',
                              mixBlendMode: 'screen',
                            }}
                          />
                        )}
                        {frozenCount === 0 && renderColorbar(lead)}
                        {scrollableColumns.map((col) => renderLeadColumn(col, lead))}
                      </motion.div>
                    );
                  })}
                  <button
                    type="button"
                    onClick={onCreateInline}
                    className={`w-full pr-5 ${dc.row} flex items-center gap-3 min-w-max text-left transition-colors duration-150 hover:bg-white/[0.02]`}
                    style={{ paddingLeft: splitPaneScrollPadding, marginTop: remainingHeight }}
                  >
                    {scrollableColumns.map((col) => renderCreateColumn(col, columns.findIndex((column) => column.id === col.id)))}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
      <div
        ref={stickyHorizontalScrollRef}
        className="crm-sticky-horizontal-scroll sticky bottom-0 z-30 h-[14px] overflow-x-auto overflow-y-hidden border-t border-white/[0.04] bg-[#090909]/95"
        onScroll={(event) => {
          if (horizontalScrollRef.current) horizontalScrollRef.current.scrollLeft = event.currentTarget.scrollLeft;
        }}
        aria-label="People table horizontal scrollbar"
      >
        <div ref={stickyHorizontalContentRef} className="h-px" />
      </div>
      {loadingMore && (
        <span role="status" className="crm-loading-more sticky bottom-4 left-5 block h-0 w-fit -translate-y-5 text-[11px] text-zinc-500">
          Loading more people…
        </span>
      )}
      {!showInitialLoader && leads.length === 0 ? renderNewRecordEmptyState() : null}
      {showInitialLoader ? renderPeopleLoader() : null}
    </div>
  );

  return (
    <div className={`dashboard-crm-table flex-1 flex flex-col min-w-0 h-full ${demoEntrance ? 'crm-demo-entrance-table' : ''}`}>
      {responsive && !demoMode && <MobileRecords active={phoneView} rowHeight={density}
        records={sortedLeads} loading={loading} totalCount={totalCount}
        onLoadMore={loadMore} loadingMore={loadingMore} onStatusFilter={onContactFilter}
        fields={[...TABLE_COLUMNS, ...customFields.map((field) => ({ ...field, custom: true }))]}
        visibleFields={columns.map((column) => column.id)} config={fieldConfig}
        search={searchQuery} onSearch={onSearchChange} onRefresh={onRefresh}
        sourceFilter={sourceFilter} onSourceFilter={onSourceFilterChange} sourceOptions={SOURCE_OPTIONS}
        onCreate={onCreateRecord} onUpdate={onSaveRecord} onDelete={onDeleteMany}
        renderColorbar={renderColorbar} onColorbar={() => setShowColorbarStudio(true)}
        renderMobileControls={({ setPanel, stateFilter, sourceFilter: mobileSourceFilter }) => <div className="crm-mobile-toolbar-strip crm-mobile-toolbar-strip--people">
          <AnimatePresence mode="wait" initial={false}>
            {mobileToolbarPage === 0 ? <motion.div key="table-controls" className="crm-mobile-toolbar-page" initial={{ x: '-100%', opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: '-100%', opacity: 0 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
              <TableControlButton plain active={mobileControl === 'sort' || (viewSettings.sortRules || []).length > 0} onClick={() => setMobileControl('sort')}>Sort</TableControlButton>
              <TableControlButton plain active={mobileControl === 'visibility'} onClick={() => setMobileControl('visibility')}>Columns</TableControlButton>
              <TableControlButton plain active={mobileControl === 'order'} onClick={() => setMobileControl('order')}>Order</TableControlButton>
              <TableControlButton plain active={mobileControl === 'height'} onClick={() => setMobileControl('height')}>Row Height</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-intake-wide-only" active={mobileControl === 'intake'} onClick={() => setMobileControl('intake')}>Intake</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-filter-wide-only" active={stateFilter !== 'all' || mobileSourceFilter !== 'All'} onClick={() => setPanel('Filter')}><Filter size={13} />Filter</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-colorbar-wide-only" onClick={() => setShowColorbarStudio(true)}>Colorbar</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-extra-wide-only" onClick={() => setPanel('CRM tools')}>Fields</TableControlButton>
              <button type="button" className="crm-mobile-toolbar-next" aria-label="Show more People CRM controls" title="More controls" onClick={() => setMobileToolbarPage(1)}><ChevronRight size={16} /></button>
            </motion.div> : <motion.div key="more-controls" className="crm-mobile-toolbar-page" initial={{ x: '100%', opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: '100%', opacity: 0 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
              <button type="button" className="crm-mobile-toolbar-back" aria-label="Back to People CRM table controls" title="Back" onClick={() => setMobileToolbarPage(0)}><ChevronLeft size={16} /></button>
              <TableControlButton plain className="crm-mobile-toolbar-intake-narrow-only" active={mobileControl === 'intake'} onClick={() => setMobileControl('intake')}>Intake</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-filter-narrow-only" active={stateFilter !== 'all' || mobileSourceFilter !== 'All'} onClick={() => setPanel('Filter')}><Filter size={13} />Filter</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-colorbar-narrow-only" onClick={() => setShowColorbarStudio(true)}>Colorbar</TableControlButton>
              <TableControlButton plain className="crm-mobile-toolbar-mid-only" onClick={() => setPanel('CRM tools')}>Fields</TableControlButton>
            </motion.div>}
          </AnimatePresence>
        </div>}
        addFieldContent={<div className="mobile-crm-tools"><p>Add a custom field to People.</p>{[...column_options, ...specialColumnOptions].map((option) => <button type="button" key={option.type} onClick={() => handleCreateColumn(option.type)}>{option.label}<Plus size={16} /></button>)}</div>}
        renderDocuments={(person) => <button type="button" onClick={() => setDocumentViewer({ person, initialDocument: personDocumentsById.get(String(person.id))?.[0] })} className="mobile-documents-link">{personDocumentsById.get(String(person.id))?.[0]?.file_name || 'View documents'}{(personDocumentsById.get(String(person.id))?.length || 0) > 1 ? ` +${personDocumentsById.get(String(person.id)).length - 1}` : ''}</button>}
        sortContent={<SortBuilderPopover columns={columns} fieldConfig={fieldConfig} rules={viewSettings.sortRules || []} onChange={updateSortRules} />}
        tools={<div className="mobile-crm-tools">
          <button type="button" onClick={() => setShowImportPeople(true)}>Import people</button>
          <details><summary>Intake fields</summary><IntakeFieldsPopover columns={allDataColumns} fieldConfig={fieldConfig} onToggleField={setFieldIntakeEnabled} onEnableAll={() => setAllFieldsIntakeEnabled(true)} onDisableAll={() => setAllFieldsIntakeEnabled(false)} /></details>
          <details><summary>Visible fields</summary><ColumnsVisibilityPopover columns={allDataColumns} fieldConfig={fieldConfig} onSetHidden={setColumnHidden} onShowAll={() => setAllColumnsHidden(false)} onHideAll={() => setAllColumnsHidden(true)} /></details>
          <details><summary>Field settings</summary>{allDataColumns.map((column) => <button type="button" key={column.id} onClick={() => setSettingsField(column.id)}>{getColumnLabel(column, fieldConfig)}<Settings2 size={16} /></button>)}</details>
          <details><summary>Add custom field</summary>{[...column_options, ...specialColumnOptions].map((option) => <button type="button" key={option.type} onClick={() => handleCreateColumn(option.type)}>{option.label}<Plus size={16} /></button>)}</details>
          <p>Frozen columns and zones remain available in the tablet and desktop table.</p>
        </div>}
      />}
      {phoneView && mobileControl && <MobileSheet title={{ sort: 'Sort', visibility: 'Columns', order: 'Column Order', height: 'Row Height', intake: 'Intake' }[mobileControl]} onClose={() => setMobileControl(null)}>
        {mobileControl === 'sort' ? <SortBuilderPopover columns={columns} fieldConfig={fieldConfig} rules={viewSettings.sortRules || []} onChange={updateSortRules} /> : null}
        {mobileControl === 'visibility' ? <ColumnsVisibilityPopover columns={allDataColumns} fieldConfig={fieldConfig} onSetHidden={setColumnHidden} onShowAll={() => setAllColumnsHidden(false)} onHideAll={() => setAllColumnsHidden(true)} /> : null}
        {mobileControl === 'order' ? <ColumnOrderPopover columns={columns.filter((column) => !['select', 'avatar'].includes(column.id))} fieldConfig={fieldConfig} onMove={(fromIndex, toIndex) => moveVisibleColumn(fromIndex + 2, toIndex + 2)} onReset={resetColumnOrder} /> : null}
        {mobileControl === 'height' ? <RowHeightPopover value={density} onChange={(rowHeight) => { updateViewSettings({ rowHeight }); setMobileControl(null); }} /> : null}
        {mobileControl === 'intake' ? <IntakeFieldsPopover columns={allDataColumns} fieldConfig={fieldConfig} onToggleField={setFieldIntakeEnabled} onEnableAll={() => setAllFieldsIntakeEnabled(true)} onDisableAll={() => setAllFieldsIntakeEnabled(false)} /> : null}
      </MobileSheet>}
      {!phoneView && <>
      <div className={`shrink-0 flex items-center gap-3 ${hideTitle ? 'px-6 pb-3 pt-5' : 'px-10 py-8'} ${demoEntrance ? 'crm-demo-entrance-topbar' : ''}`}>
        <div className="flex items-center gap-3">
          {!hideTitle && (
            <div className="flex flex-col gap-1">
              <h2 className="text-[1.875rem] font-semibold tracking-[-0.045em] text-white leading-none m-0">People</h2>
              <p className="text-[13px] text-zinc-500 m-0">{totalCount} People</p>
            </div>
          )}
          <button onClick={() => setShowColorbarStudio(true)} className="group/colorbar relative ml-2 flex items-center gap-2 rounded-xl px-4 py-2 text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 transition-all hover:text-white">
            <div className="absolute rounded-xl opacity-0 group-hover/colorbar:opacity-100 transition-opacity duration-300 pointer-events-none overflow-hidden" style={{ inset: '-0.7px' }}>
              <div className="absolute inset-0 animate-[colorbarFlow_3s_linear_infinite]" style={{ background: 'linear-gradient(90deg, var(--brandGradientStart), var(--brandGradientEnd), var(--brandGradientStart))', backgroundSize: '300% 100%' }} />
            </div>
            <div className="absolute rounded-[11px] bg-[#0a0a0a] pointer-events-none" style={{ inset: '0.7px' }} />
            <div className="absolute inset-0 rounded-xl border border-white/[0.06] group-hover/colorbar:opacity-0 transition-opacity duration-300 pointer-events-none" />
            <Wand2 size={12} className="relative z-10 text-zinc-400 transition-colors group-hover/colorbar:rotate-12 group-hover/colorbar:text-white duration-300" />
            <span className="relative z-10">Colorbar</span>
          </button>
        </div>
        <div className="flex-1" />
        <div className="flex items-center gap-2">
          {!demoMode && <button type="button" onClick={exportPeople} disabled={exportingPeople}
            className="inline-flex items-center gap-1.5 bg-[#0a0a0a] px-1 text-[12px] text-zinc-500 transition-colors hover:text-white disabled:cursor-wait disabled:opacity-50"
            title="Export all People records as JSON">
            <Download size={13} />{exportingPeople ? 'Exporting...' : 'Export'}
          </button>}
          {!demoMode && <button type="button" onClick={() => setShowImportPeople(true)}
            className="bg-[#0a0a0a] px-1 text-[12px] text-zinc-500 transition-colors hover:text-white">Import</button>}
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              className="flex h-[34px] w-[34px] shrink-0 items-center justify-center text-zinc-500 transition-colors hover:text-white active:scale-95"
              aria-label="Refresh people"
              title="Refresh people"
            >
              <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            </button>
          )}
          <div className={`relative w-[260px] ${searchFieldClassName}`}>
            <Search size={12} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-700" />
            <input value={searchQuery} onChange={(e) => onSearchChange(e.target.value)} placeholder={searchPlaceholder} className="w-full bg-white/[0.02] border border-white/[0.06] rounded-xl py-2 pl-9 pr-8 text-[12px] text-zinc-300 placeholder:text-zinc-700 focus:!outline-none transition-colors" />
            {searchQuery && <button onClick={() => onSearchChange('')} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-700 hover:text-white transition-colors"><X size={11} /></button>}
          </div>
        </div>
      </div>

      <div className="flex-1 px-6 pb-6 min-h-0">
        <div className="relative group/table h-full flex flex-col">
          <div className={`flex shrink-0 items-center gap-[14px] px-6 pb-4 text-[12px] text-zinc-500 ${demoEntrance ? 'crm-demo-entrance-controls' : ''}`} style={{ fontFamily: 'var(--font-family-sans)' }}>
            <TableControlButton plain ref={sortButtonRef} active={activeControl === 'sort' || (viewSettings.sortRules || []).length > 0} onClick={() => setActiveControl((current) => (current === 'sort' ? null : 'sort'))}>
              Sort
            </TableControlButton>
            <TableControlButton plain ariaLabel="Columns" ref={visibilityButtonRef} active={activeControl === 'visibility'} onClick={() => setActiveControl((current) => (current === 'visibility' ? null : 'visibility'))}>
              Columns
            </TableControlButton>
            <TableControlButton plain ariaLabel="Column Order" ref={orderButtonRef} active={activeControl === 'order'} onClick={() => setActiveControl((current) => (current === 'order' ? null : 'order'))}>
              Order
            </TableControlButton>
            <TableControlButton plain ref={rowHeightButtonRef} active={activeControl === 'height'} onClick={() => setActiveControl((current) => (current === 'height' ? null : 'height'))}>
              Row Height
            </TableControlButton>
            <TableControlButton plain ref={intakeButtonRef} active={activeControl === 'intake'} onClick={() => setActiveControl((current) => (current === 'intake' ? null : 'intake'))}>
              Intake
            </TableControlButton>
          </div>
          <div className="relative bg-[#0a0a0a]/80 backdrop-blur-xl border border-white/[0.06] rounded-[1.5rem] flex flex-col h-full overflow-hidden">
            <div className="flex-1 flex flex-col overflow-hidden">
              {renderSplitTable()}
            </div>
          </div>
        </div>
      </div>

      </>}
      <FloatingPopover anchorRef={sortButtonRef} open={!phoneView && activeControl === 'sort'} onClose={() => setActiveControl(null)} width={390}>
        <SortBuilderPopover
          columns={columns}
          fieldConfig={fieldConfig}
          rules={viewSettings.sortRules || []}
          onChange={updateSortRules}
        />
      </FloatingPopover>
      <FloatingPopover anchorRef={visibilityButtonRef} open={activeControl === 'visibility'} onClose={() => setActiveControl(null)} width={320}>
        <ColumnsVisibilityPopover
          columns={allDataColumns}
          fieldConfig={fieldConfig}
          onSetHidden={setColumnHidden}
          onShowAll={() => setAllColumnsHidden(false)}
          onHideAll={() => setAllColumnsHidden(true)}
        />
      </FloatingPopover>
      <FloatingPopover anchorRef={orderButtonRef} open={activeControl === 'order'} onClose={() => setActiveControl(null)} width={310}>
        <ColumnOrderPopover
          columns={columns.filter((column) => !['select', 'avatar'].includes(column.id))}
          fieldConfig={fieldConfig}
          onMove={(fromIndex, toIndex) => moveVisibleColumn(fromIndex + 2, toIndex + 2)}
          onReset={resetColumnOrder}
        />
      </FloatingPopover>
      <FloatingPopover anchorRef={rowHeightButtonRef} open={activeControl === 'height'} onClose={() => setActiveControl(null)} width={190}>
        <RowHeightPopover value={density} onChange={(rowHeight) => updateViewSettings({ rowHeight })} />
      </FloatingPopover>
      <FloatingPopover anchorRef={intakeButtonRef} open={activeControl === 'intake'} onClose={() => setActiveControl(null)} width={320}>
        <IntakeFieldsPopover
          columns={allDataColumns}
          fieldConfig={fieldConfig}
          onToggleField={setFieldIntakeEnabled}
          onEnableAll={() => setAllFieldsIntakeEnabled(true)}
          onDisableAll={() => setAllFieldsIntakeEnabled(false)}
        />
      </FloatingPopover>

      <AnimatePresence>
        {zonePalette && (
          <ZoneColorPalette
            position={zonePalettePosition}
            activeColor={zonePreviewColor || zonePalette.color}
            onPreviewColor={setZonePreviewColor}
            onClearPreview={() => setZonePreviewColor(null)}
            onSelect={(color) => {
              setZonePreviewColor(null);
              persistZones(zones.map((zone) => (zone.id === zonePalette.id ? { ...zone, color } : zone)));
            }}
            onDelete={() => {
              setZonePreviewColor(null);
              persistZones(zones.filter((zone) => zone.id !== zonePalette.id));
            }}
            onClose={() => setZonePaletteId(null)}
          />
        )}
        {contextMenu && (
          <motion.div
            initial={{ opacity: 0, scale: 0.96, y: -4 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: -4 }}
            className="fixed z-[240] min-w-[160px] overflow-hidden rounded-xl border border-white/[0.08] bg-[#0a0a0a] shadow-[0_12px_28px_rgba(0,0,0,0.64)]"
            style={{ top: contextMenu.y, left: contextMenu.x }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => handleDeleteRecords(anySelected ? selectedIds : [contextMenu.leadId])}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] text-rose-400 opacity-100 hover:!bg-[#4a1722] hover:text-rose-300"
            >
              <Trash2 size={11} className="text-rose-400 opacity-100" />
              Delete record{(anySelected ? selectedIds : [contextMenu.leadId]).length > 1 ? 's' : ''}
            </button>
          </motion.div>
        )}
        {showColumnOptions && (
          <motion.div
            data-column-options-menu="true"
            initial={{ opacity: 0, y: -4, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.96 }}
            style={{ top: columnOptionsPosition.top, left: columnOptionsPosition.left }}
            className="fixed z-[220] w-[200px] origin-top-left overflow-hidden rounded-xl border border-white/[0.08] bg-[#0a0a0a] shadow-[0_12px_28px_rgba(0,0,0,0.64)]"
          >
            <div className="py-1">
              {column_options.map((option, idx) => {
                const IconComp = FIELD_TYPE_ICONS[option.type] || Tag;
                return (
                  <motion.button
                    key={option.type}
                    type="button"
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: idx * 0.025 }}
                    onClick={() => handleCreateColumn(option.type)}
                    className="w-full px-3 py-2 text-left transition-all hover:bg-white/[0.04] flex items-center gap-2.5 group/fieldtype"
                  >
                    <IconComp size={13} className="text-zinc-600 group-hover/fieldtype:text-zinc-300 transition-colors" />
                    <span className="text-[11px] font-semibold tracking-[-0.02em] text-zinc-400 group-hover/fieldtype:text-white transition-colors">{option.label}</span>
                  </motion.button>
                );
              })}
              {specialColumnOptions.length > 0 && (
                <div className="mx-1.5 mb-1.5 mt-2 border-t border-white/[0.06] pt-2">
                  {specialColumnOptions.map((option) => (
                    <div key={option.type} className="rounded-md bg-gradient-to-r from-[#3f3f46] via-[#71717a] to-[#3f3f46] p-px">
                      <button
                        type="button"
                        onClick={() => handleCreateColumn(option.type)}
                        className="flex w-full items-center gap-2.5 rounded-[5px] bg-[#18181b] px-3 py-2 text-left text-[11px] font-semibold tracking-[-0.02em] text-white transition-colors hover:bg-[#27272a]"
                      >
                        <FileText size={13} strokeWidth={2} />
                        <span>{option.label}</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </motion.div>
        )}
        {settingsField && (
          <FieldSettingsModal fieldKey={settingsField} fieldConfig={fieldConfig[settingsField] || {}} fieldMeta={getFieldDef(settingsField) || customFields.find((field) => field.key === settingsField)} onSave={(config) => handleFieldSave(settingsField, config)} onHide={LOCKED_SYSTEM_COLUMNS.has(settingsField) ? null : handleFieldHide} onClose={() => setSettingsField(null)} intakeEnabledCount={intakeEnabledCount} />
        )}
        {showImportPeople && !demoMode && <ImportPeopleModal onClose={() => setShowImportPeople(false)} onImported={onRefresh} />}
        {documentViewer && (
          <PersonDocumentsModal
            person={documentViewer.person}
            documents={personDocumentsById.get(String(documentViewer.person.id)) || []}
            initialDocument={documentViewer.initialDocument}
            onDocumentsChanged={refreshPersonDocuments}
            onClose={() => setDocumentViewer(null)}
          />
        )}
        {showColorbarStudio && (
          <ColorbarConfigModal
            onClose={() => setShowColorbarStudio(false)}
            onRulesChange={handleColorbarRulesChange}
            columns={columns}
            customFields={customFields}
            fieldConfig={fieldConfig}
            initialRules={demoMode ? colorbarRules : null}
            disablePersistence={demoMode}
          />
        )}
      </AnimatePresence>

      <style>{`@keyframes colorbarFlow {0% { background-position: 0% 0; }100% { background-position: 300% 0; }} @keyframes colorbarSweep {0% { background-position: 0% 0%; }100% { background-position: 0% 300%; }} @keyframes colorbarPulse {0%,100% { opacity: 0.45; } 50% { opacity: 1; }}`}</style>
    </div>
  );
};

export default LeadsTable;
