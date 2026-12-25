import { DemoProvider, DemoNotification } from './components/DemoControl';
/**
 * SonarDashboard — Wraps the Sonar App component for use inside Nodemere routing.
 * Renders the full Sonar dashboard UI at /dashboard.
 */
import { useDemoRestriction } from './lib/demoRestriction';
import React, { useState, useEffect, useLayoutEffect, useRef, useCallback, useId, Component, lazy, Suspense } from 'react';
import { createPortal } from 'react-dom';
import { supabase } from './lib/supabase';
import { avatarVideoUrl } from './studio/catalogGeometry';
import {
  IdCardLanyard,
  Activity,
  BarChart3,
  Database,
  Settings,
  Plus,
  Zap,
  Shield,
  Cpu,
  Terminal,
  Clock,
  Moon,
  Pause,
  Play,
  Maximize2,
  RefreshCw,
  Eye,
  Heart,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  ChevronRight,
  GripHorizontal,
  AlertCircle,
  CircleQuestionMark,
  Repeat,
  Timer,
  Navigation,
  Search,
  Star,
  Info,
  X,
  Webhook,
  CalendarFold,
  ListTodo,
  Phone,
  Copy,
  CheckCircle2,
  Check,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Minus,
  BookUser,
  CakeSlice,
  Bed,
} from 'lucide-react';
import { motion, AnimatePresence, Reorder } from 'framer-motion';
import { useSonarState } from './hooks/useSonarState';

import { api } from './lib/api';
import LeadsPage from './pages/LeadsPage';
import ScenariosModal from './pages/ScenariosModal';
const OfficeExperience = lazy(() => import('./studio/OfficeExperience'));
const StudioExitDialog = lazy(() => import('./studio/StudioExitDialog'));
import { CommanderModal, SubtaskStatusIcon } from './pages/CommanderModal';
import ScenariosPage from './pages/Scenarios/Scenarios';
import SettingsPage from './pages/SettingsPage';
import { StaffManager } from './pages/SettingsPage';
import ReportProblemModal from './components/ReportProblemModal';
import CalendarPage from './pages/CalendarPage';
import TasksPage from './pages/TasksPage';
import CallLogsPage, { normalizeCall } from './pages/CallLogsPage';
import BusinessIntelligenceReport from './pages/BusinessIntelligenceReport';
import CubePreloader from './components/CubePreloader';
import ReceptionistActionConfirmation from './components/ReceptionistActionConfirmation';
import ReceptionistChoiceModal from './studio/ReceptionistChoiceModal';
import { preloadCatalogChoiceVideo, disposeCatalogChoiceVideo } from './studio/catalogChoiceVideo';
import PlanLimitModal from '../components/modals/PlanLimitModal';
import PlanChangePopupModal from '../components/modals/PlanChangePopupModal';
import ModalSpectrumLine, { resolveModalSpectrumVariant } from '../components/ModalSpectrumLine';
import { AudioPlayerProvider, PersistentAudioPlayer } from './contexts/AudioPlayerContext';
import { DemoImportProvider } from './components/DemoImport';
import { CallLogsProvider, useCallLogs } from './contexts/CallLogsContext';
import { NestProvider } from './nest/NestRuntime';
import NestDock from './nest/NestDock';
import { useAuth } from '../contexts/AuthContext';
import { NODEMERE_LOGO_URL } from '../constants/brand';
import useDashboardViewport from './hooks/useDashboardViewport';
import MobileNavigation from './components/MobileNavigation';
import MobileTeamCarousel from './components/MobileTeamCarousel';
import './dashboard-responsive.css';
import './dashboard-phone.css';

const DASHBOARD_ROUTE_STORAGE_KEY = 'sonar-dashboard-route';

const teamPanelVariants = {
  hidden: {
    opacity: 0,
    y: 7,
    transition: { duration: 0.14, ease: [0.4, 0, 1, 1] },
    transitionEnd: { visibility: 'hidden' },
  },
  visible: {
    opacity: 1,
    y: 0,
    visibility: 'visible',
    transition: { duration: 0.22, ease: [0.22, 1, 0.36, 1] },
  },
};

const teamGridVariants = {
  hidden: { transition: { staggerChildren: 0.02, staggerDirection: -1 } },
  visible: { transition: { staggerChildren: 0.035 } },
};

const teamCardVariants = {
  hidden: { opacity: 0, y: 10, scale: 0.992 },
  visible: { opacity: 1, y: 0, scale: 1, transition: { duration: 0.26, ease: [0.22, 1, 0.36, 1] } },
};
const DEFAULT_DASHBOARD_ROUTE = 'receptionists';
const DASHBOARD_ROUTES = ['live-monitoring', 'receptionists', 'scenarios', 'calendar', 'tasks', 'call-logs', 'pipeline', 'stats', 'settings'];
const SHOW_AUTOMATIC_DASHBOARD_POPUPS = true;

const formatPlanName = (plan) => {
  const rawPlanName = String(plan || 'Free').trim() || 'Free';
  return rawPlanName
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((part) => `${part.slice(0, 1).toUpperCase()}${part.slice(1).toLowerCase()}`)
    .join(' ') || 'Free';
};

const PLAN_SUMMARIES = {
  free: 'a simple way to start exploring your AI front desk',
  essentials: 'the core setup for a 24/7 AI front desk',
  pro: 'more automation and flexibility for busier teams',
  ultra: 'maximum scale, support, and front desk power',
};

const getPlanSummary = (plan) => {
  const key = String(plan || 'free').trim().toLowerCase().replace(/\s+/g, '_');
  return PLAN_SUMMARIES[key] || PLAN_SUMMARIES.free;
};

const POPUP_DEFINITIONS = [
  {
    id: 'tasklist_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'Getting Started',
    manualOnly: true,
    getDescription: () => 'Your new front desk needs a few things before it’s ready to go. We’ll guide you through each step and make setup simple.',
    primaryActionLabel: 'Got it',
  },
  {
    id: 'receptionists_empty_roster',
    type: 'general',
    placement: 'dashboard',
    title: 'Hire Your First Receptionist',
    emoji: '✨',
    getDescription: () => 'Your roster could use its first hire. Add an AI receptionist to answer calls, represent your business, and start taking work off your plate.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute, teamView, agentsLoading, receptionistCount }) => (
      currentRoute === 'receptionists' &&
      teamView === 'receptionists' &&
      !agentsLoading &&
      receptionistCount === 0
    ),
  },
  {
    id: 'receptionists_staff_tab',
    type: 'general',
    placement: 'dashboard',
    title: 'Add Your Staff',
    getDescription: () => 'These are the real people your AI receptionist can book with, recommend, or route calls to. Add them here so scheduling, availability, and call handling match how your team actually works.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute, teamView }) => (
      currentRoute === 'receptionists' &&
      teamView === 'staff'
    ),
  },
  {
    id: 'calendar_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'Calendar',
    getDescription: () => 'Your entire schedule, in one place. Add appointments yourself or let your receptionists book, reschedule, and manage them for you.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute }) => currentRoute === 'calendar',
  },
  {
    id: 'people_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'People CRM',
    getDescription: () => 'More than a contact list. Build a complete history around every customer, giving you a clear record and your receptionists the context to know them better.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute }) => currentRoute === 'pipeline',
  },
  {
    id: 'scenarios_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'Scenarios',
    getDescription: () => '',
    renderContent: () => (
      <div className="mt-5 text-center">
        <p className="mx-auto max-w-[620px] text-[15px] leading-7 text-zinc-300">
          Scenarios are automated workflows. Choose what starts the workflow, then add the actions Nodemere should run after it happens.
        </p>

        <div className="mx-auto mt-6 w-full max-w-[650px] overflow-hidden rounded-[22px] border border-white/[0.06] bg-black shadow-[0_8px_22px_rgba(0,0,0,0.16)]">
          <iframe
            className="aspect-video block w-full"
            src="https://www.youtube.com/embed/HfcxoUl1hks?start=1276"
            title="Scenarios overview"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
            allowFullScreen
          />
        </div>

      </div>
    ),
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute, scenariosIntroClicked }) => currentRoute === 'scenarios' && scenariosIntroClicked === true,
  },
  {
    id: 'live_monitoring_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'Live Reports',
    getDescription: () => 'See your business from the front desk out. Live reports turn calls, appointments, revenue, customers, and activity into a clear picture of how your business is running.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute }) => currentRoute === 'live-monitoring',
  },
  {
    id: 'call_logs_intro',
    type: 'general',
    placement: 'dashboard',
    title: 'Call Logs',
    getDescription: () => 'Review and play back past calls whenever you need them. See what happened, check outcomes, and keep customer context easy to find.',
    primaryActionLabel: 'Got it',
    showDontRemindMe: true,
    shouldShow: ({ currentRoute }) => currentRoute === 'call-logs',
  },
];

const getPopupState = (profilePopups, popupId) => {
  const popupState = profilePopups && typeof profilePopups === 'object' ? profilePopups[popupId] : null;
  return {
    type: popupState?.type || POPUP_DEFINITIONS.find((popup) => popup.id === popupId)?.type || 'general',
    shown: popupState?.shown === true,
    hide: popupState?.hide === true,
  };
};

const BUSINESS_BASICS_VIDEO_URL = 'https://www.youtube.com/embed/4TIA8uirPV8?list=PLNXYRvegVNok';
const RECEPTIONISTS_AND_STAFF_VIDEO_URL = 'https://www.youtube.com/embed/1KakgS9G6qQ';
const DESK_ACTIVATION_VIDEO_URL = 'https://www.youtube.com/embed/2TC2bAjLdKE';
const RECEPTIONIST_WORKFLOW_VIDEO_URL = 'https://www.youtube.com/embed/HfcxoUl1hks';

const TASKLIST_DEFINITIONS = [
  {
    id: 'business_setup',
    title: 'Set business details',
    subtasks: [
      {
        id: 'basic_info',
        title: 'Add basic info',
        videoUrl: BUSINESS_BASICS_VIDEO_URL,
        instructionTitle: 'Set Business Details',
        instruction:
          'Basic business details give your receptionist the foundation they need to understand your business and represent it with confidence.',
      },
      {
        id: 'business_hours',
        title: 'Set hours of operation',
        videoUrl: BUSINESS_BASICS_VIDEO_URL,
        instructionTitle: 'Set hours of operation',
        instruction:
          'Business hours tell your receptionist when you are available for customers, so calls, appointments, and expectations stay aligned with your real schedule.',
      },
      {
        id: 'knowledge_base',
        title: 'Set knowledge base',
        videoUrl: BUSINESS_BASICS_VIDEO_URL,
        instructionTitle: 'Set Up Your Knowledge Base',
        instruction:
          'The knowledge base gives your receptionist the important context behind your business, including what you offer, your policies, and the questions customers ask most.',
      },
    ],
  },
  {
    id: 'first_receptionist',
    title: 'Onboard your team',
    subtasks: [
      {
        id: 'hire_receptionist',
        title: 'Hire a receptionist',
        videoUrl: RECEPTIONISTS_AND_STAFF_VIDEO_URL,
        instructionTitle: 'Onboard Your Team',
        instruction:
          'Your AI receptionists handle the front desk, while your human staff are the people they work alongside. They understand each person’s role, availability, and specialties, giving them the context to connect customers, coordinate appointments, and become a natural part of your day-to-day operations.',
      },
      {
        id: 'set_role',
        title: 'Set receptionist role',
        videoUrl: RECEPTIONISTS_AND_STAFF_VIDEO_URL,
        instructionTitle: 'Set The Receptionist Role',
        instruction:
          'The receptionist role explains whether they focus on incoming calls, outgoing calls, or both, so their responsibilities match the way your business works.',
      },
      {
        id: 'add_staff_member',
        title: 'Add a staff member',
        videoUrl: RECEPTIONISTS_AND_STAFF_VIDEO_URL,
        instructionTitle: 'Add A Staff Member',
        instruction:
          'Staff members are the people your receptionist can schedule with or contact, helping calls and appointments reach the right person on your team.',
      },
      {
        id: 'staff_availability',
        title: 'Set staff availability',
        videoUrl: RECEPTIONISTS_AND_STAFF_VIDEO_URL,
        instructionTitle: 'Set Staff Availability',
        instruction:
          'Staff availability tells your receptionist which appointment times are realistic, so customers are not offered times when nobody is available.',
      },
    ],
  },
  {
    id: 'phone_setup',
    title: 'Connect a phone number',
    subtasks: [
      {
        id: 'activate_front_desk',
        title: 'Activate your front desk',
        videoUrl: DESK_ACTIVATION_VIDEO_URL,
        instructionTitle: 'Activate Your Front Desk',
        instruction:
          'Connect a phone number so your AI receptionist can answer calls and put your front desk to work.',
      },
    ],
  },
  {
    id: 'intake_fields',
    title: 'Set intake fields',
    subtasks: [
      {
        id: 'set_intake_field',
        title: 'Set an intake field',
        videoUrl: RECEPTIONIST_WORKFLOW_VIDEO_URL,
        instructionTitle: 'Set Intake Fields',
        instruction:
          'Think of intake fields as the important details your receptionist should collect during a call, such as an email address, the reason for the call, or a customer’s location. They help make sure the details that matter most are not missed.',
      },
    ],
  },
  {
    id: 'account_security',
    title: 'Secure your account',
    subtasks: [
      {
        id: 'setup_authenticator',
        title: 'Set up authenticator',
        videoUrl: null,
        instructionTitle: 'Secure Your Account',
        instruction:
          'An authenticator adds an extra layer of protection by asking for a temporary security code when you sign in.',
      },
    ],
  },
];

const hasText = (value) => String(value ?? '').trim().length > 0;

const parseJsonObject = (value) => {
  if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  if (typeof value !== 'string' || !value.trim()) return {};
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
};

const isValidTimeRange = (open, close) => {
  if (!hasText(open) || !hasText(close)) return false;
  return String(open) !== String(close);
};

const hasUsableHours = (value) => {
  const hours = parseJsonObject(value);
  if (hours.schema_version === 1 && hours.days && typeof hours.days === 'object') {
    return Object.values(hours.days).some((day) => {
      if (!day?.enabled || !day.layers || typeof day.layers !== 'object') return false;
      return Object.values(day.layers).some((layer) => {
        const start = Number(layer?.start);
        const end = Number(layer?.end);
        return layer?.enabled && Number.isFinite(start) && Number.isFinite(end) && end > start;
      });
    });
  }

  return Object.values(hours).some((day) => (
    day?.enabled === true && isValidTimeRange(day.open, day.close)
  ));
};

const normalizeDirection = (value) => {
  const direction = String(value || '').trim().toLowerCase();
  if (direction === 'incoming') return 'inbound';
  if (direction === 'outgoing') return 'outbound';
  if (direction === 'off' || direction === 'disabled') return 'none';
  return direction;
};

const isActiveReceptionist = (agent) => {
  if (!agent || agent.is_active === false) return false;
  const status = String(agent.status || '').trim().toLowerCase();
  return !['archived', 'deleted', 'terminated'].includes(status);
};

const isActiveStaff = (staff) => {
  if (!staff || staff.is_active === false) return false;
  const status = String(staff.status || '').trim().toLowerCase();
  return !['archived', 'deleted', 'terminated'].includes(status);
};

const hasStaffName = (staff) => (
  hasText(staff?.full_name) || hasText(staff?.first_name) || hasText(staff?.last_name)
);

const hasAssignedReceptionistNumber = (purchasedNumbers = []) => (
  (Array.isArray(purchasedNumbers) ? purchasedNumbers : []).some((number) => (
    number?.is_active !== false
    && String(number?.kind || 'assigned_line').toLowerCase() === 'assigned_line'
    && String(number?.status || '').toLowerCase() === 'active'
    && ['passed', 'verified'].includes(String(number?.quality_check_status || '').toLowerCase())
    && hasText(number?.phone_number)
  ))
);

const hasVerifiedForwarding = (business) => {
  const config = parseJsonObject(business?.forwarding_config);
  return Array.isArray(config.numbers)
    && config.numbers.some((entry) => String(entry?.status || '').toLowerCase() === 'verified');
};

const hasConfiguredIntakeField = (business, activeCustomFieldKeys = []) => {
  const config = parseJsonObject(business?.people_field_config);
  const activeCustomKeys = new Set(activeCustomFieldKeys.map((key) => String(key)));
  return Object.entries(config).some(([fieldKey, fieldSettings]) => {
    if (fieldKey === 'phone' || fieldSettings?.intakeEnabled !== true) return false;
    if (fieldKey.startsWith('custom_')) return activeCustomKeys.has(fieldKey);
    return true;
  });
};

const createTasklistState = ({ business = null, agents = [], staff = [], services = [], purchasedNumbers = [], activeCustomFieldKeys = [], authenticatorConfigured = false }) => {
  const activeReceptionists = (Array.isArray(agents) ? agents : []).filter(isActiveReceptionist);
  const activeStaff = (Array.isArray(staff) ? staff : []).filter(isActiveStaff);
  const completions = {
    business_setup: {
      basic_info: Boolean(
        business?.id
        && hasText(business.name)
        && [business.phone, business.email, business.address, business.city, business.state, business.zip].some(hasText)
      ),
      business_hours: Boolean(business?.id && hasUsableHours(business.business_hours)),
      knowledge_base: Boolean(
        business?.id
        && (Array.isArray(services) ? services : []).some((service) => service?.is_active !== false && hasText(service?.name))
        && [business.about_us, business.policies, business.faq].some(hasText)
      ),
    },
    first_receptionist: {
      hire_receptionist: activeReceptionists.length > 0,
      set_role: activeReceptionists.some((agent) => ['inbound', 'outbound', 'all'].includes(normalizeDirection(agent.direction))),
      add_staff_member: activeStaff.some(hasStaffName),
      staff_availability: activeStaff.some((staffRow) => hasUsableHours(staffRow.working_hours)),
    },
    account_security: {
      setup_authenticator: authenticatorConfigured === true,
    },
    phone_setup: {
      activate_front_desk: Boolean(
        business?.id
        && (hasAssignedReceptionistNumber(purchasedNumbers) || hasVerifiedForwarding(business))
      ),
    },
    intake_fields: {
      set_intake_field: Boolean(business?.id && hasConfiguredIntakeField(business, activeCustomFieldKeys)),
    },
  };

  return TASKLIST_DEFINITIONS.reduce((tasklist, task) => {
    const subtaskStates = task.subtasks.reduce((subtasks, subtask) => ({
      ...subtasks,
      [subtask.id]: {
        completed: completions[task.id]?.[subtask.id] === true,
      },
    }), {});
    return {
      ...tasklist,
      [task.id]: {
        completed: task.subtasks.every((subtask) => subtask.optional || subtaskStates[subtask.id]?.completed === true),
        subtasks: subtaskStates,
      },
    };
  }, {});
};

function getInitialDashboardRoute() {
  if (typeof window === 'undefined') return DEFAULT_DASHBOARD_ROUTE;
  const pathSegments = window.location.pathname.split('/').filter(Boolean);
  const routeFromPath = pathSegments[0] === 'stats' ? 'stats' : pathSegments[1];
  if (DASHBOARD_ROUTES.includes(routeFromPath)) return routeFromPath;
  const savedRoute = window.localStorage.getItem(DASHBOARD_ROUTE_STORAGE_KEY);
  return DASHBOARD_ROUTES.includes(savedRoute) ? savedRoute : DEFAULT_DASHBOARD_ROUTE;
}

// ═══════════════════════════════════════════════════════════════════════════
// Error Boundary
// ═══════════════════════════════════════════════════════════════════════════
class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, errorInfo: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    this.setState({ errorInfo });
    console.error("SonarDashboard.jsx:event_492");
  }

  render() {
    if (this.state.hasError) {
      const err = this.state.error;
      const info = this.state.errorInfo;
      return (
        <div className="h-full flex items-center justify-center bg-[#020202]">
          <div className="max-w-lg w-full mx-8 p-8 bg-zinc-950 border border-rose-500/20 rounded-3xl shadow-[0_0_60px_rgba(0,0,0,0.8)]">
            <div className="flex items-center gap-3 mb-6">
              <div className="p-2 bg-rose-500/10 rounded-xl border border-rose-500/20">
                <AlertTriangle size={18} className="text-rose-400" />
              </div>
              <h3 className="text-[14px] font-black text-white uppercase tracking-wider">Page Error</h3>
            </div>
            <p className="text-[12px] text-rose-400 font-medium mb-2">{err?.message || 'Unknown error'}</p>
            {info?.componentStack && (
              <pre className="text-[10px] text-zinc-600 mt-4 p-4 bg-black/60 rounded-xl overflow-auto max-h-[200px] custom-scrollbar font-mono leading-relaxed">
                {info.componentStack.slice(0, 1500)}
              </pre>
            )}
            <button
              onClick={() => this.setState({ hasError: false, error: null, errorInfo: null })}
              className="mt-6 w-full py-2.5 bg-white text-black rounded-xl text-[11px] font-black uppercase tracking-wider hover:bg-zinc-200 transition-all active:scale-[0.98]"
            >
              Retry
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const Badge = ({ children, color = 'zinc' }) => {
  const variants = {
    magenta: 'text-fuchsia-400 bg-fuchsia-500/5 border-fuchsia-500/20 shadow-[inset_0_0_10px_rgba(217,70,239,0.05)]',
    cyan: 'text-cyan-400 bg-cyan-500/5 border-cyan-500/20 shadow-[inset_0_0_10px_rgba(34,211,238,0.05)]',
    indigo: 'text-indigo-400 bg-indigo-500/5 border-indigo-500/20 shadow-[inset_0_0_10px_rgba(99,102,241,0.05)]',
    orange: 'text-amber-400 bg-amber-500/5 border-amber-500/20 shadow-[inset_0_0_10px_rgba(251,191,36,0.05)]',
    zinc: 'text-zinc-500 bg-white/5 border-white/10',
    pink: 'text-pink-400 bg-pink-500/5 border-pink-500/20 shadow-[inset_0_0_10px_rgba(236,72,153,0.05)]',
    green: 'text-emerald-400 bg-emerald-500/5 border-emerald-500/20 shadow-[inset_0_0_10px_rgba(52,211,153,0.05)]',
  };

  return (
    <span className={`px-2 py-0.5 rounded-full text-[9px] font-bold border uppercase tracking-wider ${variants[color] || variants.zinc}`}>
      {children}
    </span>
  );
};

const AVATAR_BASE = 'https://jspksetkrprvomilgtyj.supabase.co/storage/v1/object/public/Employee%20Badges';

const formatDisplayPhoneNumber = (value) => {
  const raw = String(value || '').trim();
  if (!raw) return 'Unassigned';
  const digits = raw.replace(/\D/g, '');
  if (digits.length === 11 && digits.startsWith('1')) {
    return digits.slice(1);
  }
  if (digits.length === 10) {
    return digits;
  }
  return raw.replace(/^\+/, '');
};

const formatMetricValue = (value) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return '0';
  return numeric.toLocaleString('en-US');
};

const normalizeAgentDirection = (value) => {
  const normalized = String(value || 'all').trim().toLowerCase();
  if (normalized === 'incoming') return 'inbound';
  if (normalized === 'outgoing') return 'outbound';
  if (normalized === 'off' || normalized === 'disabled') return 'none';
  return ['inbound', 'outbound', 'all', 'none'].includes(normalized) ? normalized : 'all';
};

const displayAgentDirection = (value) => {
  const normalized = normalizeAgentDirection(value);
  if (normalized === 'inbound') return 'Inbound';
  if (normalized === 'outbound') return 'Outbound';
  if (normalized === 'none') return 'Off';
  return 'All';
};

function CallLogsToolbarTitle({ active, action = null, loading: loadingOverride = null }) {
  const { calls, loading, hasMore } = useCallLogs();
  if (!active) return null;
  const isLoading = loadingOverride ?? loading;

  return (
    <div className="nest-toolbar-title absolute left-[76px] top-1/2 z-10 flex -translate-y-1/2 items-center gap-3">
      <span className="text-[13px] font-semibold tracking-[-0.02em] text-white">Call Logs</span>
      <span className="nest-toolbar-meta hidden h-4 w-px bg-white/[0.12] md:block" aria-hidden="true" />
      <span className="nest-toolbar-meta hidden text-[12px] font-medium text-zinc-500 md:inline">
        {isLoading ? 'Loading calls' : `${calls.length}${hasMore ? '+' : ''} recent calls`}
      </span>
      {action}
    </div>
  );
}

function PeopleToolbarTitle({ active, count, loading, action = null }) {
  if (!active) return null;

  return (
    <div className="nest-toolbar-title absolute left-[76px] top-1/2 z-10 flex -translate-y-1/2 items-center gap-3">
      <span className="text-[13px] font-semibold tracking-[-0.02em] text-white">People</span>
      <span className="nest-toolbar-meta hidden h-4 w-px bg-white/[0.12] md:block" aria-hidden="true" />
      <span className="nest-toolbar-meta hidden text-[12px] font-medium text-zinc-500 md:inline">
        {loading ? 'Loading people' : `${count} People`}
      </span>
      {action}
    </div>
  );
}

function StaticToolbarTitle({ active, title, description, beta = false, action = null }) {
  if (!active) return null;

  return (
    <div className="nest-toolbar-title absolute left-[76px] top-1/2 z-10 flex -translate-y-1/2 items-center gap-3">
      <span className="inline-flex items-center gap-2 text-[13px] font-semibold tracking-[-0.02em] text-white">
        {title}
        {beta && (
          <span className="brand-gradient-text text-[10px] font-bold uppercase tracking-[0.14em]">
            Beta
          </span>
        )}
      </span>
      <span className="nest-toolbar-meta hidden h-4 w-px bg-white/[0.12] md:block" aria-hidden="true" />
      <span className="nest-toolbar-meta hidden text-[12px] font-medium text-zinc-500 md:inline">{description}</span>
      {action}
    </div>
  );
}

function CalendarToolbarTitle({ active, count, loading, action = null }) {
  if (!active) return null;

  return (
    <div className="nest-toolbar-title absolute left-[76px] top-1/2 z-10 flex -translate-y-1/2 items-center gap-3">
      <span className="text-[13px] font-semibold tracking-[-0.02em] text-white">Calendar</span>
      <span className="nest-toolbar-meta hidden h-4 w-px bg-white/[0.12] md:block" aria-hidden="true" />
      <span className="nest-toolbar-meta hidden text-[12px] font-medium text-zinc-500 md:inline">
        {loading ? 'Loading appointments' : `${count} Appointments`}
      </span>
      {action}
    </div>
  );
}

const CallHandlingIcon = ({ direction }) => {
  const normalized = normalizeAgentDirection(direction);
  const Icon = normalized === 'inbound' ? ArrowDown : normalized === 'outbound' ? ArrowUp : normalized === 'none' ? Bed : ArrowUpDown;
  const gradientId = useId();
  const motionProps = normalized === 'inbound'
    ? {
        initial: { y: -5, scale: 0.9, opacity: 0.45 },
        animate: { y: 0, scale: 1, opacity: 1 },
        transition: { duration: 0.34, ease: [0.22, 1, 0.36, 1] },
      }
    : normalized === 'none'
      ? {
          initial: { scaleX: 0.55, scaleY: 0.9, opacity: 0.45 },
          animate: { scaleX: 1, scaleY: 1, opacity: 1 },
          transition: { duration: 0.3, ease: [0.22, 1, 0.36, 1] },
        }
    : {
        initial: { rotate: normalized === 'outbound' ? -14 : 14, scale: 0.84, opacity: 0.45 },
        animate: { rotate: 0, scale: 1, opacity: 1 },
        transition: { duration: 0.36, ease: [0.22, 1, 0.36, 1] },
      };

  return (
    <motion.span
      key={normalized}
      className={`${normalized === 'none' ? 'text-zinc-500' : ''} inline-flex h-[14px] w-[14px] items-center justify-center`}
      {...motionProps}
    >
      <Icon size={14} stroke={normalized === 'none' ? 'currentColor' : `url(#${gradientId})`} aria-hidden="true">
        {normalized !== 'none' && (
          <defs>
            <linearGradient id={gradientId} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="24">
              <stop offset="0%" stopColor="var(--brandGradientStart)" />
              <stop offset="100%" stopColor="var(--brandGradientEnd)" />
            </linearGradient>
          </defs>
        )}
      </Icon>
    </motion.span>
  );
};

const TeamCards = ({ phone, children }) => phone ? <MobileTeamCarousel>{children}</MobileTeamCarousel> : <motion.div className="grid grid-cols-[repeat(auto-fill,340px)] items-start justify-start gap-6" variants={teamGridVariants}>{children}</motion.div>;

const StableHoverVideo = ({ src, poster, name, onError }) => {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const [canvasReady, setCanvasReady] = useState(false);
  const [canvasFailed, setCanvasFailed] = useState(false);

  useEffect(() => {
    if (canvasFailed) return undefined;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return undefined;

    let stopped = false;
    let videoFrameId = null;
    let animationFrameId = null;
    let lastVideoTime = -1;
    let ready = false;
    const paint = () => {
      if (stopped || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return;
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.round(width * pixelRatio);
      const pixelHeight = Math.round(height * pixelRatio);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      const context = canvas.getContext('2d', { alpha: false });
      if (!context) return;
      const sourceAspect = video.videoWidth / video.videoHeight;
      const targetAspect = pixelWidth / pixelHeight;
      const sourceWidth = sourceAspect > targetAspect ? video.videoHeight * targetAspect : video.videoWidth;
      const sourceHeight = sourceAspect > targetAspect ? video.videoHeight : video.videoWidth / targetAspect;
      try {
        context.drawImage(
          video,
          (video.videoWidth - sourceWidth) / 2,
          (video.videoHeight - sourceHeight) / 2,
          sourceWidth,
          sourceHeight,
          0,
          0,
          pixelWidth,
          pixelHeight,
        );
        if (!ready) {
          ready = true;
          setCanvasReady(true);
        }
      } catch {
        setCanvasFailed(true);
      }
    };
    const nextFrame = () => {
      if (stopped) return;
      if (typeof video.requestVideoFrameCallback === 'function') {
        videoFrameId = video.requestVideoFrameCallback(() => {
          paint();
          nextFrame();
        });
      } else {
        animationFrameId = requestAnimationFrame(() => {
          if (video.currentTime !== lastVideoTime) {
            lastVideoTime = video.currentTime;
            paint();
          }
          nextFrame();
        });
      }
    };
    const resizeObserver = new ResizeObserver(paint);
    resizeObserver.observe(canvas);
    video.addEventListener('loadeddata', paint);
    paint();
    nextFrame();
    return () => {
      stopped = true;
      resizeObserver.disconnect();
      video.removeEventListener('loadeddata', paint);
      if (videoFrameId != null) video.cancelVideoFrameCallback?.(videoFrameId);
      if (animationFrameId != null) cancelAnimationFrame(animationFrameId);
    };
  }, [src, canvasFailed]);

  return (
    <>
      <video
        ref={videoRef}
        crossOrigin="anonymous"
        src={src}
        poster={poster || undefined}
        autoPlay
        muted
        loop
        playsInline
        preload="metadata"
        aria-label={name}
        className={`absolute inset-0 block h-full w-full object-cover ${canvasReady && !canvasFailed ? 'opacity-0' : canvasFailed ? 'transition-transform duration-700 group-hover:scale-105' : ''}`}
        onError={onError}
      />
      {!canvasFailed && (
        <span
          className={`pointer-events-none absolute inset-0 block overflow-hidden transition-transform duration-700 group-hover:scale-105 ${canvasReady ? 'opacity-100' : 'opacity-0'}`}
          style={{ willChange: 'transform', contain: 'paint' }}
        >
          <canvas ref={canvasRef} className="block h-full w-full" aria-hidden="true" />
        </span>
      )}
    </>
  );
};

const AgentNode = ({ agent, isActive = false, reactions = {}, pendingModel = null, onOpenMarketplace, onOpenScenarios, onUpdateDirection, onTerminate, compact = false, slim = false }) => {
  const borderClass = isActive ? 'border-[color-mix(in_srgb,var(--brandGradientStart)_14%,transparent)] shadow-[0_0_10px_color-mix(in_srgb,var(--brandGradientStart)_1.5%,transparent)]' : 'border-white/[0.04]';
  const pending = pendingModel?.agentId === agent.id ? pendingModel.model : null;
  const displayModel = pending || agent.model || 'Not set';
  const normalizedAgentStatus = String(agent.status || 'Offline').trim().toLowerCase();
  const isOnline = normalizedAgentStatus === 'online';
  const isIdle = normalizedAgentStatus === 'idle';
  const statusLabel = normalizedAgentStatus === 'online'
    ? 'Online'
    : normalizedAgentStatus === 'idle'
      ? 'Idle'
      : 'Offline';
  const inboundCalls = formatMetricValue(agent.inbound_calls_count);
  const outboundCalls = formatMetricValue(agent.outbound_calls_count);
  const failedCalls = formatMetricValue(agent.failed_calls_count);
  const missedCalls = formatMetricValue(agent.missed_calls_count);
  const directionLabel = displayAgentDirection(agent.direction);
  const assignedDirection = ['inbound', 'outbound', 'all'].includes(normalizeAgentDirection(agent.direction));
  const [videoFailed, setVideoFailed] = useState(false);
  const showCatalogVideo = assignedDirection && Boolean(agent.catalog_video) && !videoFailed;
  const cardWidthClass = compact ? 'w-[300px]' : slim ? 'w-[340px]' : 'w-[380px]';
  const imageHeightClass = compact ? 'h-[250px]' : 'h-[280px]';
  const bodyClass = compact ? 'p-4 space-y-2.5' : 'p-6 space-y-3.5';
  const nameClass = compact ? 'text-xl' : 'text-2xl';
  const metricGridClass = compact ? 'grid grid-cols-2 gap-x-5 gap-y-3' : 'grid grid-cols-2 gap-x-8 gap-y-5';
  const metricValueClass = compact ? 'text-[17px]' : 'text-[20px]';

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.98 }}
      animate={{ opacity: 1, scale: 1 }}
      className={`team-receptionist-card box-border shrink-0 bg-[#0A0A0A] border ${borderClass} rounded-[28px] ${cardWidthClass} flex flex-col hover:border-white/10 transition-colors duration-300 relative group overflow-hidden`}
    >
      <div className={`relative ${imageHeightClass} overflow-hidden rounded-t-[28px]`}>
        {showCatalogVideo ? (
          <StableHoverVideo
            src={agent.catalog_video}
            poster={agent.avatar}
            name={agent.name}
            onError={() => setVideoFailed(true)}
          />
        ) : (
          <img
            src={agent.avatar || `${AVATAR_BASE}/${agent.name.toLowerCase()}.jpg`}
            alt={agent.name}
            className="w-full h-full object-cover transition-transform duration-700 group-hover:scale-105"
            style={agent.stereotype === 'Studio Voice Design' ? { objectPosition: 'center 8%', transformOrigin: 'center top' } : undefined}
            onError={(e) => {
              e.target.style.display = 'none';
              e.target.parentElement.classList.add('bg-gradient-to-br', 'from-zinc-800', 'to-zinc-950');
            }}
          />
        )}
        <div className="absolute inset-0 bg-gradient-to-t from-[#0A0A0A] via-[#0A0A0A]/40 to-transparent" />

        <div className="team-receptionist-status absolute top-4 left-4 flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-black/60 backdrop-blur-xl border border-white/[0.06]">
          <div className={`h-1.5 w-1.5 rounded-full ${
            isOnline
              ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.6)]'
              : isIdle
                ? 'bg-zinc-500'
                : 'bg-zinc-600'
          }`}>
            {isOnline && <div className="absolute h-1.5 w-1.5 rounded-full bg-emerald-400 animate-ping opacity-40" />}
          </div>
          <span className="text-[8px] font-bold text-zinc-400 uppercase tracking-widest">{statusLabel}</span>
        </div>

        <div className="absolute top-4 right-4 flex items-center gap-2">
          <button
            onClick={(e) => { e.stopPropagation(); onTerminate && onTerminate(agent); }}
            aria-label={agent.stereotype === 'Studio Voice Design' ? 'Remove from team' : 'Delete receptionist'}
            title={agent.stereotype === 'Studio Voice Design' ? 'Remove from team' : 'Delete receptionist'}
            className="team-receptionist-remove w-7 h-7 flex items-center justify-center rounded-full bg-black/60 backdrop-blur-xl border border-rose-500/20 text-rose-500 hover:bg-rose-500/20 hover:border-rose-500/40 transition-all opacity-0 group-hover:opacity-100"
          >
            <X size={13} />
          </button>
        </div>

        <div className="absolute bottom-0 left-0 right-0 px-5 pb-4">
          <h3 className={`${nameClass} font-bold text-white tracking-tight leading-none`}>{agent.name}</h3>
          {agent.age && (
            <p className="team-receptionist-age mt-1 inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 text-[10px] font-bold tracking-wide text-white/50">
              <CakeSlice size={11} />
              <span>{agent.age} years old</span>
            </p>
          )}
        </div>
      </div>

      <div className={bodyClass}>
        <div className="px-0.5 py-1">
          <p className="mb-1.5 text-[8px] text-zinc-700 font-bold uppercase tracking-widest">Role</p>
          <div className="origin-left">
            <GradientBleed
              trigger="Calls"
              options={['Inbound', 'Outbound', 'All', 'Off']}
              variant="prism"
              icon={<CallHandlingIcon direction={agent.direction} />}
              value={directionLabel}
              showTrigger={false}
              colorSelectedValue={false}
              textClassName={compact ? 'text-[14px] leading-none tracking-tight' : 'text-[16px] leading-none tracking-tight'}
              optionTextClassName="text-[11px] leading-none tracking-tight"
              buttonPaddingClassName="px-0 py-1"
              optionsGapClassName="gap-3.5"
              optionsOpenClassName="max-w-[260px] pl-4 pr-3"
              underlineOffsetClassName="bottom-[-5px]"
              showUnderline={false}
              showSweep={false}
              onSelect={(val) => onUpdateDirection && onUpdateDirection(agent, String(val || 'All').toLowerCase())}
            />
          </div>
        </div>

        <div className="hidden">
        <div className="pt-3 border-t border-white/[0.04]">
          <p className="text-[8px] text-zinc-700 font-bold uppercase tracking-widest mb-1">Language Model</p>
          <button
            onClick={() => onOpenMarketplace && onOpenMarketplace(agent)}
            className="w-full flex items-center justify-between group/model cursor-pointer"
          >
            <div className="flex items-center gap-1.5 min-w-0">
              <span className={`text-[11px] font-bold truncate transition-colors ${pending ? 'text-amber-400/80' : 'text-zinc-400 group-hover/model:text-zinc-200'}`}>
                {displayModel?.replace(/^openrouter\//, '') || displayModel}
              </span>
              {pending ? (
                <span className="shrink-0 flex items-center gap-1 px-1.5 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/20">
                  <div className="h-1 w-1 rounded-full bg-amber-400 animate-pulse" />
                  <span className="text-[7px] font-black uppercase tracking-widest text-amber-400">Pending</span>
                </span>
              ) : (
                <span className="shrink-0 text-emerald-400">✓</span>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0 ml-2 opacity-0 group-hover/model:opacity-100 transition-opacity">
              <span className="text-[8px] font-black text-zinc-600 uppercase tracking-widest border border-white/10 px-1.5 py-0.5 rounded">Change</span>
              <Cpu size={11} className="text-zinc-500" />
            </div>
          </button>
        </div>
        </div>

        <div className={`${compact ? 'pt-2.5' : 'pt-3.5'} team-receptionist-metrics border-t border-white/[0.04]`}>
          <div className={metricGridClass}>
            <div className="min-w-0">
              <p className="text-[8px] text-zinc-700 font-bold uppercase tracking-widest mb-1.5">Inbound Calls</p>
              <div className="flex items-baseline gap-2">
                <span className={`${metricValueClass} leading-none font-black tracking-tight text-white tabular-nums`}>{inboundCalls}</span>
              </div>
            </div>
            <div className="min-w-0">
              <p className="text-[8px] text-zinc-700 font-bold uppercase tracking-widest mb-1.5">Outbound Calls</p>
              <div className="flex items-baseline gap-2">
                <span className={`${metricValueClass} leading-none font-black tracking-tight text-white tabular-nums`}>{outboundCalls}</span>
              </div>
            </div>
            <div className="min-w-0">
              <p className="text-[8px] text-zinc-700 font-bold uppercase tracking-widest mb-1.5">Failed Calls</p>
              <div className="flex items-baseline gap-2">
                <span className={`${metricValueClass} leading-none font-black tracking-tight text-white tabular-nums`}>{failedCalls}</span>
              </div>
            </div>
            <div className="min-w-0">
              <p className="text-[8px] text-zinc-700 font-bold uppercase tracking-widest mb-1.5">Missed Calls</p>
              <div className="flex items-baseline gap-2">
                <span className={`${metricValueClass} leading-none font-black tracking-tight text-white tabular-nums`}>{missedCalls}</span>
              </div>
            </div>
          </div>
        </div>

      </div>
    </motion.div>
  );
};

const GradientBleed = ({
  trigger,
  options,
  icon,
  variant,
  value,
  onSelect,
  onOpenChange,
  showTrigger = true,
  colorSelectedValue = true,
  textClassName = 'text-[11px] tracking-widest',
  optionTextClassName = null,
  buttonPaddingClassName = 'px-4 py-2',
  optionsGapClassName = 'gap-6',
  optionsOpenClassName = 'max-w-4xl pl-3',
  underlineOffsetClassName = 'bottom-0',
  showUnderline = true,
  showSweep = true,
  orientation = 'horizontal',
  prismAxis = 'horizontal',
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const [isSweeping, setIsSweeping] = useState(false);
  const isVertical = orientation === 'vertical';

  const toggleOpen = () => {
    const next = !isOpen;
    setIsOpen(next);
    if (onOpenChange) onOpenChange(next);
  };

  const colorMap = {
    'RED': '#ef4444',
    'BLUE': '#3b82f6',
    'Inbound': '#c084fc',
    'Outbound': '#22d3ee',
    'All': '#facc15',
    '7': '#f87171',
    '6': '#fb923c',
    '5': '#facc15',
    '4': '#4ade80',
    '3': '#22d3ee',
    '2': '#818cf8',
    '1': '#c084fc',
    'Code': '#6366f1',
    'Calls': '#c084fc',
    'Zone': '#6366f1',
  };

  const activeColor = value ? (colorMap[value] || '#6366f1') : (colorMap[trigger] || '#6366f1');

  const handleSelect = (option) => {
    onSelect(option);
    setIsOpen(false);
    if (onOpenChange) onOpenChange(false);
    setIsSweeping(true);
    setTimeout(() => setIsSweeping(false), 800);
  };

  const getExpansionClass = () => {
    switch (variant) {
      case 'elastic': return 'ease-[cubic-bezier(0.68,-0.6,0.32,1.6)] duration-700';
      default: return 'ease-[cubic-bezier(0.23,1,0.32,1)] duration-700';
    }
  };

  const borderBackground = variant === 'prism'
    ? `linear-gradient(to ${prismAxis === 'vertical' ? 'bottom' : 'right'}, ${activeColor}, #00ffff, #ff00ff, ${activeColor})`
    : `linear-gradient(to right, ${activeColor}, #a855f7, #ec4899)`;

  const borderStyle = {
    backgroundImage: borderBackground,
    backgroundSize: variant === 'prism' ? (prismAxis === 'vertical' ? '100% 200%' : '200% 100%') : 'auto',
  };

  const sweepBackground = `linear-gradient(to right, transparent 0%, ${activeColor}22 45%, ${activeColor}66 50%, ${activeColor}22 55%, transparent 100%)`;

  return (
    <div className={`relative inline-flex ${isVertical ? 'items-center justify-center' : 'items-center'}`}>
      <div className={`flex ${isVertical ? 'flex-col-reverse items-center' : 'items-center'}`}>
        <button
          onClick={() => toggleOpen()}
          className={`no-drag flex items-center gap-2 font-bold transition-colors duration-500 z-10 ${buttonPaddingClassName} ${textClassName} ${isOpen ? '' : 'hover:text-zinc-200'}`}
        >
          {icon}
          {showTrigger && <span className="text-white">{trigger}</span>}
          {value && (
            <span style={colorSelectedValue ? { color: activeColor } : undefined} className={`transition-colors duration-500 ${colorSelectedValue ? '' : 'text-zinc-200'}`}>{value}</span>
          )}
        </button>

        <div
          className={`flex ${isVertical ? 'flex-col-reverse' : ''} ${optionsGapClassName} items-center overflow-hidden transition-all z-10 ${getExpansionClass()} ${
            isOpen ? `${optionsOpenClassName} opacity-100` : `${isVertical ? 'max-h-0' : 'max-w-0'} opacity-0`
          }`}
          style={{
            filter: variant === 'elastic' && !isOpen ? 'blur(10px)' : 'blur(0px)',
            transitionProperty: 'all, filter',
          }}
        >
          {options.filter((o) => o !== value).map((o) => (
            <button
              key={o}
              onClick={() => handleSelect(o)}
              className={`no-drag font-black transition-all duration-500 ${optionTextClassName || textClassName} ${
                variant === 'elastic' ? '' : 'hover:scale-110'
              }`}
              style={{ color: value === o ? activeColor : undefined }}
            >
              {o}
            </button>
          ))}
        </div>
      </div>

      {showUnderline && (
        <div
          className={`absolute ${underlineOffsetClassName} transition-all z-20 ${getExpansionClass()} ${
            isVertical
              ? `right-0 top-0 w-[2px] ${isOpen ? 'h-full opacity-100' : 'h-0 opacity-0'}`
              : `left-0 h-[2px] ${isOpen ? 'w-full opacity-100' : 'w-0 opacity-0'}`
          } ${variant === 'prism' && isOpen ? (prismAxis === 'vertical' ? 'animate-skyPrismVertical' : 'animate-skyPrism') : ''}`}
          style={borderStyle}
        />
      )}

      {showSweep && isSweeping && (
        <div className="absolute inset-0 pointer-events-none overflow-hidden rounded-xl z-0">
          <div
            className="absolute inset-0 w-[200%] -skew-x-12 translate-x-[-100%] animate-skySweep"
            style={{ backgroundImage: sweepBackground }}
          />
        </div>
      )}

      <style dangerouslySetInnerHTML={{ __html: `
        @keyframes skySweep {
          0% { transform: translateX(-100%) skewX(-12deg); }
          100% { transform: translateX(100%) skewX(-12deg); }
        }
        @keyframes skyPrism {
          0% { background-position: 0% 50%; }
          100% { background-position: 200% 50%; }
        }
        @keyframes skyPrismVertical {
          0% { background-position: 50% 0%; }
          100% { background-position: 50% 200%; }
        }
        .animate-skySweep { animation: skySweep 0.8s ease-in-out forwards; }
        .animate-skyPrism { animation: skyPrism 1.25s linear infinite; }
        .animate-skyPrismVertical { animation: skyPrismVertical 1.25s linear infinite; }
      `}} />
    </div>
  );
};

const NavButton = ({ item, isActive, onClick, collapsed = false }) => {
  const [sweeping, setSweeping] = useState(false);

  const handleClick = () => {
    if (!isActive) {
      setSweeping(true);
      setTimeout(() => setSweeping(false), 1000);
    }
    onClick();
  };

  return (
    <button
      onClick={handleClick}
      aria-label={item.label}
      className={`no-drag w-full flex items-center gap-3.5 rounded-xl px-3 py-2.5 text-[13px] relative group overflow-hidden ${isActive ? 'text-zinc-100 bg-white/5' : 'text-zinc-500 hover:bg-white/5 hover:text-white'}`}
      title={collapsed ? item.label : undefined}
    >
      <span className={`relative w-5 shrink-0 ${isActive ? '' : 'text-zinc-600 group-hover:text-white'} transition-colors duration-300`}>
        <span className={`block transition-opacity duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] ${isActive ? 'opacity-0' : 'opacity-100'}`}>
          {item.icon}
        </span>
        <span
          className={`absolute inset-0 block transition-opacity duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] ${isActive ? 'opacity-100' : 'opacity-0'}`}
          style={{
            background: 'linear-gradient(90deg, var(--brandGradientStart), var(--brandGradientEnd), var(--brandGradientStart))',
            backgroundSize: '200% 100%',
            WebkitBackgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
            animation: isActive ? (sweeping ? 'navIconSweep 0.5s ease-out' : 'navIconIdle 2.4s ease-in-out infinite') : undefined,
          }}
        >
          {item.icon}
        </span>
      </span>
      <span
        className={`overflow-hidden font-bold tracking-tight whitespace-nowrap transition-[max-width,opacity,transform,margin] duration-180 ease-out ${
          collapsed ? 'ml-0 max-w-0 opacity-0 translate-x-[-4px]' : 'ml-0.5 max-w-[140px] opacity-100 translate-x-0'
        }`}
      >
        <span className="inline-flex items-center gap-2">
          {item.label}
          {item.beta && (
            <span className="brand-gradient-text text-[9px] font-bold uppercase tracking-[0.14em]">
              Beta
            </span>
          )}
        </span>
      </span>
      {isActive && (
        <motion.div
          layoutId="nav-active"
          className="absolute left-0 w-1 h-5 rounded-r-full shadow-[0_0_6px_color-mix(in_srgb,var(--brandGradientStart)_18%,transparent)]"
          style={{ background: 'linear-gradient(180deg, var(--brandGradientStart), var(--brandGradientEnd))' }}
        />
      )}
      {sweeping && (
        <div className="absolute inset-0 pointer-events-none overflow-hidden rounded-xl">
          <div
            className="absolute inset-0 w-[200%] -skew-x-12 nav-sweep"
            style={{
              background: 'linear-gradient(to right, transparent 0%, color-mix(in srgb, var(--brandGradientStart) 3%, transparent) 30%, color-mix(in srgb, var(--brandGradientEnd) 4%, transparent) 50%, color-mix(in srgb, var(--brandGradientStart) 3%, transparent) 70%, transparent 100%)',
            }}
          />
        </div>
      )}
      <style dangerouslySetInnerHTML={{ __html: `
        @keyframes navIconSweep {
          0% { background-position: 100% 0; }
          100% { background-position: -100% 0; }
        }
        @keyframes navIconIdle {
          0% { background-position: 0% 0; }
          50% { background-position: 100% 0; }
          100% { background-position: 0% 0; }
        }
        @keyframes gradientMove {
          0% { background-position: 0% 50%; }
          50% { background-position: 100% 50%; }
          100% { background-position: 0% 50%; }
        }
        .nav-sweep {
          animation: navSweep 0.42s ease-out forwards;
        }
        @keyframes navSweep {
          0% { transform: translateX(-100%) skewX(-12deg); }
          100% { transform: translateX(100%) skewX(-12deg); }
        }
      `}} />
    </button>
  );
};



const PlaceholderView = ({ title, body }) => (
  <div className="flex items-center justify-center h-full text-zinc-500 flex-col gap-4">
    <div className="p-16 border border-white/5 rounded-3xl bg-[#0A0A0A] flex flex-col items-center text-center shadow-2xl relative overflow-hidden">
      <Database size={56} className="brand-icon mb-8 drop-shadow-[0_0_5px_color-mix(in_srgb,var(--brandGradientStart)_8%,transparent)]" />
      <h3 className="text-xl font-bold text-zinc-100 tracking-tight uppercase">{title}</h3>
      <p className="text-[12px] font-bold text-zinc-600 max-w-xs mt-4 leading-relaxed uppercase tracking-widest opacity-60">{body}</p>
    </div>
  </div>
);

const PopupModal = ({ popup, profile, onClose }) => {
  const [dontRemindMe, setDontRemindMe] = useState(false);
  useEffect(() => setDontRemindMe(false), [popup?.id]);
  if (typeof document === 'undefined') return null;
  const isScenariosIntro = popup?.id === 'scenarios_intro';
  const popupState = getPopupState(profile?.popups, popup?.id);
  const spectrumVariant = resolveModalSpectrumVariant(
    popup?.spectrumVariant || popupState.type || popup?.type,
  );

  return createPortal(
    <>
      <AnimatePresence>
        {popup && (
          <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className={`responsive-dialog dashboard-guide-popup fixed inset-0 z-[1400] flex items-center justify-center bg-black/55 p-6 backdrop-blur-[2px]${isScenariosIntro ? ' is-scenarios-intro' : ''}`}
          onClick={onClose}
        >
            <motion.section
            initial={{ opacity: 0, y: 24, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 16, scale: 0.98 }}
          onClick={(event) => event.stopPropagation()}
          className={`relative flex max-h-[calc(100vh-48px)] w-full flex-col overflow-hidden rounded-[34px] border border-white/[0.08] bg-[#070707]/95 shadow-[0_28px_90px_rgba(0,0,0,0.55)] backdrop-blur-xl ${isScenariosIntro ? 'max-w-[900px]' : 'max-w-[520px]'}`}
            >
              <ModalSpectrumLine variant={spectrumVariant} />
              <div className="relative flex flex-1 flex-col p-6 sm:p-8">
            <div className={`relative flex items-start gap-5 ${isScenariosIntro ? 'mb-0 justify-center' : 'mb-6 justify-between'}`}>
              <div className={`min-w-0 flex-1 ${isScenariosIntro ? 'px-10 text-center' : 'pl-8 text-center'}`}>
                <h2 className="text-[26px] font-semibold tracking-[-0.01em] text-white sm:text-[34px]">
                  {popup.title}{popup.emoji ? ` ${popup.emoji}` : ''}
                </h2>
                {!isScenariosIntro && typeof popup.renderContent !== 'function' && (
                  <p className="mt-4 w-full max-w-none text-sm leading-[1.55] text-zinc-300 sm:text-[15px]">
                    {popup.getDescription({ profile })}
                  </p>
                )}
              </div>
              <button type="button" onClick={() => onClose(dontRemindMe)} className={`${isScenariosIntro ? 'absolute right-0 top-0' : 'shrink-0'} rounded-full p-2 text-zinc-500 transition hover:bg-white/[0.04] hover:text-white`}>
                <X size={16} />
              </button>
            </div>

            {isScenariosIntro && typeof popup.renderContent === 'function' && popup.renderContent({ profile })}
            {!isScenariosIntro && typeof popup.renderContent === 'function' && popup.renderContent({ profile })}

              {popup.showDontRemindMe && (
                <label className={`mx-auto flex items-center justify-center gap-2 text-[11px] font-normal text-zinc-500 ${isScenariosIntro ? 'mt-6' : 'mt-8'}`}>
                  <input
                    type="checkbox"
                    className="h-3.5 w-3.5 rounded border-white/[0.12] bg-white/[0.035] accent-white"
                    checked={dontRemindMe}
                    onClick={(event) => event.stopPropagation()}
                    onChange={(event) => setDontRemindMe(event.target.checked)}
                  />
                  <span>Don't remind me again</span>
                </label>
              )}
              <div className={`${popup.showDontRemindMe ? (isScenariosIntro ? 'mt-4' : 'mt-4') : 'mt-8'} flex justify-center`}>
                <button type="button" onClick={() => onClose(dontRemindMe)} className="h-12 rounded-full bg-white px-10 text-sm font-bold text-black transition hover:bg-zinc-200">
                  {popup.primaryActionLabel || 'Got it'}
                </button>
              </div>
              </div>
            </motion.section>
          </motion.div>
        )}
      </AnimatePresence>
    </>,
    document.body
  );
};

const TasklistInstructionModal = ({ subtask, onClose }) => {
  if (typeof document === 'undefined' || !subtask) return null;

  return createPortal(
    <AnimatePresence>
      {subtask && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[1500] flex items-center justify-center bg-black/55 p-6 backdrop-blur-[2px]"
          onClick={onClose}
        >
          <motion.section
            initial={{ opacity: 0, y: 24, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 16, scale: 0.98 }}
            onClick={(event) => event.stopPropagation()}
            className="relative w-full max-w-[620px] overflow-hidden rounded-[34px] border border-white/[0.08] bg-[#070707]/95 shadow-[0_28px_90px_rgba(0,0,0,0.55)] backdrop-blur-xl"
          >
            <ModalSpectrumLine variant="general" />
            <div className="flex items-start justify-between gap-5 p-6 pb-4 sm:p-8 sm:pb-5">
              <div className="min-w-0">
                <p className="text-[10px] font-bold uppercase tracking-[0.24em] text-zinc-600">Task guide</p>
                <h2 className="mt-2 text-2xl font-semibold tracking-[-0.04em] text-white sm:text-3xl">
                  {subtask.instructionTitle}
                </h2>
              </div>
              <button type="button" onClick={onClose} className="shrink-0 rounded-full p-2 text-zinc-500 transition hover:bg-white/[0.04] hover:text-white">
                <X size={16} />
              </button>
            </div>
            <div className="px-6 pb-6 sm:px-8 sm:pb-8">
              <p className="mb-5 text-sm leading-6 text-zinc-300">
                {subtask.instruction}
              </p>
              {subtask.videoUrl && (
                <div className="aspect-video overflow-hidden rounded-2xl border border-white/[0.08] bg-black">
                  <iframe
                    className="h-full w-full"
                    src={subtask.videoUrl}
                    title={subtask.instructionTitle}
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                    allowFullScreen
                  />
                </div>
              )}
            </div>
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body
  );
};

const TasklistWidget = ({ tasklistState = null, onOpenIntro = null, onHide = null }) => {
  const [open, setOpen] = useState(false);
  const widgetRef = useRef(null);
  const [activeTaskIndex, setActiveTaskIndex] = useState(0);
  const [activeInstruction, setActiveInstruction] = useState(null);
  useLayoutEffect(() => {
    const widget = widgetRef.current;
    const shell = widget?.closest('.sonar-dashboard-shell');
    if (!widget || !shell) return undefined;

    const syncHeight = () => {
      shell.style.setProperty('--mobile-team-widget-height', `${Math.ceil(widget.getBoundingClientRect().height)}px`);
    };
    syncHeight();
    const observer = new ResizeObserver(syncHeight);
    observer.observe(widget);
    return () => {
      observer.disconnect();
      shell.style.removeProperty('--mobile-team-widget-height');
    };
  }, []);
  const tasklist = tasklistState && typeof tasklistState === 'object' ? tasklistState : {};
  const activeTask = TASKLIST_DEFINITIONS[activeTaskIndex] || TASKLIST_DEFINITIONS[0];

  const isSubtaskComplete = useCallback((taskId, subtaskId) => {
    const taskState = tasklist[taskId] || {};
    const subtaskState = taskState.subtasks?.[subtaskId] || {};
    return subtaskState.completed === true;
  }, [tasklist]);

  const completedCount = TASKLIST_DEFINITIONS.reduce((count, task) => (
    count + task.subtasks.filter((subtask) => !subtask.optional && isSubtaskComplete(task.id, subtask.id)).length
  ), 0);
  const totalCount = TASKLIST_DEFINITIONS.reduce((count, task) => count + task.subtasks.filter((subtask) => !subtask.optional).length, 0);
  const overallProgress = totalCount > 0 ? (completedCount / totalCount) * 100 : 0;
  const activeTaskRequiredSubtasks = activeTask.subtasks.filter((subtask) => !subtask.optional);
  const activeTaskCompletedSubtasks = activeTaskRequiredSubtasks.filter((subtask) => isSubtaskComplete(activeTask.id, subtask.id)).length;
  const activeTaskCompletionRatio = activeTaskRequiredSubtasks.length > 0 ? activeTaskCompletedSubtasks / activeTaskRequiredSubtasks.length : 0;
  const taskRingRadius = 13;
  const taskRingCircumference = 2 * Math.PI * taskRingRadius;
  const taskRingDashOffset = taskRingCircumference - (activeTaskCompletionRatio * taskRingCircumference);
  const nextIncompleteSubtask = TASKLIST_DEFINITIONS.flatMap((task) => (
    task.subtasks.filter((subtask) => !subtask.optional).map((subtask) => ({ ...subtask, taskId: task.id }))
  )).find((subtask) => !isSubtaskComplete(subtask.taskId, subtask.id));
  const isBusinessSetupTask = activeTask.id === 'business_setup';
  const isTwoColumnTask = isBusinessSetupTask || activeTask.id === 'first_receptionist';
  const taskColumnBreak = Math.ceil(activeTask.subtasks.length / 2);

  const goToPreviousTask = () => setActiveTaskIndex((index) => Math.max(0, index - 1));
  const goToNextTask = () => setActiveTaskIndex((index) => Math.min(TASKLIST_DEFINITIONS.length - 1, index + 1));
  const activeTaskComplete = activeTaskRequiredSubtasks.every((subtask) => isSubtaskComplete(activeTask.id, subtask.id));

  return (
    <>
      <svg width="0" height="0" className="absolute">
        <defs>
          <linearGradient id="tasklistCheckGradient" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="100%" stopColor="#a1a1aa" />
          </linearGradient>
        </defs>
      </svg>
      <div ref={widgetRef} className="dashboard-setup-widget fixed bottom-6 right-6 z-[1100] flex w-[min(360px,calc(100vw-32px))] flex-col items-end">
        <AnimatePresence mode="wait" initial={false}>
          {open ? (
            <motion.div
              key="getting-started-expanded"
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 10, scale: 0.98 }}
              transition={{ duration: 0.18, ease: 'easeOut' }}
              className="w-full overflow-hidden rounded-[22px] border border-white/[0.08] bg-[#070707]/95 shadow-[0_10px_28px_rgba(0,0,0,0.34),inset_0_1px_0_rgba(255,255,255,0.025)] backdrop-blur-xl"
            >
              <div className="h-[3px] w-full overflow-hidden bg-white/[0.06]">
                <div className="transition-all duration-500" style={{ width: `${overallProgress}%` }}>
                  <ModalSpectrumLine variant="general" />
                </div>
              </div>
              <div className="px-4 py-4">
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div
                    key={activeTask.id}
                    initial={{ opacity: 0, x: 10 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: -10 }}
                    transition={{ duration: 0.16, ease: 'easeOut' }}
                  >
                    <div className="flex items-start gap-3">
                      <span className="relative flex h-8 w-8 shrink-0 items-center justify-center">
                        <svg className="absolute inset-0 h-8 w-8 -rotate-90" viewBox="0 0 32 32" aria-hidden="true">
                          <circle
                            cx="16"
                            cy="16"
                            r={taskRingRadius}
                            fill="none"
                            stroke="rgba(255,255,255,0.10)"
                            strokeWidth="1.5"
                          />
                          <circle
                            cx="16"
                            cy="16"
                            r={taskRingRadius}
                            fill="none"
                            stroke="url(#tasklistCheckGradient)"
                            strokeWidth="1.5"
                            strokeLinecap="round"
                            strokeDasharray={taskRingCircumference}
                            strokeDashoffset={taskRingDashOffset}
                            className="transition-[stroke-dashoffset] duration-500"
                          />
                        </svg>
                        <Check
                          size={14}
                          className={activeTaskComplete ? '' : 'text-white/10'}
                          style={activeTaskComplete ? { stroke: 'url(#tasklistCheckGradient)' } : undefined}
                        />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="text-[10px] font-bold uppercase tracking-[0.22em] text-zinc-600">Getting Started</p>
                        <h2 className={`mt-0.5 truncate text-[15px] font-semibold tracking-[-0.03em] ${activeTaskComplete ? 'text-zinc-600 line-through' : 'text-white'}`}>{activeTask.title}</h2>
                        <p className="mt-1 text-[11px] font-medium text-zinc-500">{completedCount}/{totalCount} completed</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => setOpen(false)}
                        className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-zinc-600 transition hover:bg-white/[0.04] hover:text-zinc-300"
                        aria-label="Collapse Getting Started"
                      >
                        <ChevronDown size={14} />
                      </button>
                    </div>
                    <div className={`mt-4 ${isTwoColumnTask ? 'grid grid-cols-2 gap-x-5' : 'space-y-0'}`}>
                      {(isTwoColumnTask
                        ? [activeTask.subtasks.slice(0, taskColumnBreak), activeTask.subtasks.slice(taskColumnBreak)]
                        : [activeTask.subtasks]
                      ).map((column, columnIndex) => (
                        <div key={`task-column-${columnIndex}`} className="min-w-0">
                          {column.map((subtask) => {
                            const complete = isSubtaskComplete(activeTask.id, subtask.id);
                            return (
                              <div key={subtask.id} className="flex items-center gap-2 rounded-xl px-1.5 py-1">
                                <button
                                  type="button"
                                  tabIndex={-1}
                                  className="flex h-4 w-4 shrink-0 cursor-default items-center justify-center rounded-full"
                                  aria-label={`${subtask.title} is ${complete ? 'complete' : 'incomplete'}`}
                                >
                                  <Check
                                    size={11}
                                    strokeWidth={3}
                                    className={complete ? '' : 'text-white/10'}
                                    style={complete ? { stroke: 'url(#tasklistCheckGradient)' } : undefined}
                                  />
                                </button>
                                <span className={`min-w-0 flex-1 truncate text-[12px] leading-5 ${complete ? 'text-zinc-600 line-through' : 'text-zinc-400'}`}>
                                  {subtask.title}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      ))}
                    </div>
                  </motion.div>
                </AnimatePresence>
                <div className="mt-4 flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={goToPreviousTask}
                    disabled={activeTaskIndex === 0}
                    className="rounded-full px-3 py-2 text-[11px] font-semibold text-zinc-500 transition hover:bg-white/[0.04] hover:text-zinc-300 disabled:pointer-events-none disabled:opacity-30"
                  >
                    Back
                  </button>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        setActiveInstruction(activeTask.subtasks[0]);
                      }}
                      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-zinc-600 transition hover:bg-white/[0.04] hover:text-zinc-300"
                      aria-label={`Open instructions for ${activeTask.title}`}
                    >
                      <CircleQuestionMark size={15} />
                    </button>
                    <button
                      type="button"
                      onClick={goToNextTask}
                      disabled={activeTaskIndex === TASKLIST_DEFINITIONS.length - 1}
                      className="rounded-full bg-white px-4 py-2 text-[11px] font-bold text-black transition hover:bg-zinc-200 disabled:pointer-events-none disabled:opacity-30"
                    >
                      Next
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          ) : (
          <motion.button
            key="getting-started-collapsed"
            type="button"
            onClick={() => {
              setOpen(true);
              onOpenIntro?.();
            }}
            initial={{ opacity: 0, y: 10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.98 }}
            transition={{ duration: 0.18, ease: 'easeOut' }}
            className="w-full overflow-hidden rounded-2xl border border-white/[0.08] bg-[#070707]/95 text-left shadow-[0_6px_18px_rgba(0,0,0,0.32),inset_0_1px_0_rgba(255,255,255,0.025)] backdrop-blur-xl transition hover:bg-white/[0.005]"
            aria-expanded={open}
          >
            <div className="flex h-9 items-center gap-3 px-3">
              <span className="min-w-0 flex-1 truncate text-[13px] font-semibold tracking-[-0.02em] text-white">Getting Started</span>
              <span
                role="button"
                tabIndex={0}
                onClick={(event) => {
                  event.stopPropagation();
                  onHide?.();
                }}
                onKeyDown={(event) => {
                  if (event.key !== 'Enter' && event.key !== ' ') return;
                  event.preventDefault();
                  event.stopPropagation();
                  onHide?.();
                }}
                className="shrink-0 text-[10px] font-medium text-zinc-600 transition hover:text-zinc-300"
              >
                Hide
              </span>
              <span className="shrink-0 text-[10px] font-medium text-zinc-500">{completedCount}/{totalCount}</span>
              <ChevronUp size={14} className="shrink-0 text-zinc-500" />
            </div>
            <div className="h-[2.75px] w-full overflow-hidden bg-white/[0.06]">
              <div className="transition-all duration-500" style={{ width: `${overallProgress}%` }}>
                <ModalSpectrumLine variant="general" />
              </div>
            </div>
            <div className="flex items-center gap-2 px-3 py-2">
              <p className="shrink-0 text-[10px] font-medium uppercase tracking-[0.16em] text-zinc-600">Next task</p>
              <p className="min-w-0 flex-1 truncate text-[12px] font-medium tracking-[-0.01em] text-zinc-400">
                {nextIncompleteSubtask?.title || 'All tasks complete'}
              </p>
            </div>
          </motion.button>
          )}
        </AnimatePresence>
      </div>
      <TasklistInstructionModal subtask={activeInstruction} onClose={() => setActiveInstruction(null)} />
    </>
  );
};

const AccountDropdown = ({ profile, usage, isOpen, onToggle, onClose, onOpenSettings, onUpgrade }) => {
  const menuRef = useRef(null);
  const buttonRef = useRef(null);
  const panelRef = useRef(null);
  const [menuPosition, setMenuPosition] = useState({ top: 56, right: 40 });
  const usedSeconds = Number(usage?.current_cycle_used_seconds ?? 0);
  const includedSeconds = Number(usage?.current_cycle_included_seconds ?? 0);
  const usedMinutes = usedSeconds / 60;
  const includedMinutes = includedSeconds / 60;
  const overageSeconds = Math.max(0, Number(usage?.current_cycle_overage_seconds ?? usage?.overage_seconds ?? 0));
  const overageUsedMinutes = overageSeconds / 60;
  const usagePercent = includedSeconds > 0 ? Math.max(0, (usedSeconds / includedSeconds) * 100) : 0;
  const cappedUsagePercent = Math.min(100, usagePercent);
  const overageEnabled = usage?.overage_enabled === true;
  const isOverage = overageEnabled && (overageSeconds > 0 || usagePercent > 100 || usage?.alert_level === 'overage');
  const isOverLimit = !overageEnabled && (overageSeconds > 0 || usagePercent >= 100 || usage?.alert_level === 'limit');
  const avatarRadius = 17;
  const avatarCircumference = 2 * Math.PI * avatarRadius;
  const avatarDashOffset = avatarCircumference - ((cappedUsagePercent / 100) * avatarCircumference);
  const avatarUrl = String(usage?.avatar || '').trim();
  const initials = String(profile?.first_name || profile?.email || 'S').trim().slice(0, 1).toUpperCase();
  const rawPlanName = String(usage?.plan || profile?.plan || 'Free').trim() || 'Free';
  const planName = rawPlanName
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((part) => `${part.slice(0, 1).toUpperCase()}${part.slice(1).toLowerCase()}`)
    .join(' ') || 'Free';
  const displayPlan = usage?.is_demo ? 'Unlimited demo access' : `${planName} plan`;
  const formatMinutes = (value) => {
    const safeValue = Number.isFinite(value) ? value : 0;
    return safeValue >= 100 ? safeValue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : safeValue.toLocaleString(undefined, { maximumFractionDigits: 1 });
  };
  const overageMinutes = Number(usage?.billable_overage_minutes ?? 0);
  const overageAmount = Number(usage?.estimated_overage_amount_cents ?? 0) / 100;
  const overageRateCents = Number(usage?.overage_price_per_minute_cents ?? 30);
  const overageCap = Number(usage?.overage_cap_cents ?? 0) / 100;
  const overageLimitReached = usage?.overage_limit_reached === true;
  const usageNeedsAttention = isOverage || isOverLimit || overageLimitReached;
  const usageAccentClass = usageNeedsAttention ? 'text-rose-300' : 'text-white';
  const usageBarBackground = usageNeedsAttention
    ? 'linear-gradient(90deg, #f43f5e, #fb7185)'
    : 'linear-gradient(90deg, var(--brandGradientStart), var(--brandGradientEnd))';
  const WarningMessage = ({ tone = 'rose', children }) => {
    const toneClasses = tone === 'amber' ? 'text-amber-200 bg-amber-400/[0.07]' : 'text-rose-200 bg-rose-400/[0.07]';
    const iconClasses = tone === 'amber' ? 'text-amber-300' : 'text-rose-300';
    return (
      <div className={`mt-4 flex items-start gap-2 rounded-xl px-3 py-2.5 text-[12px] leading-5 ${toneClasses}`}>
        <AlertTriangle size={14} className={`mt-0.5 shrink-0 ${iconClasses}`} />
        <span>{children}</span>
      </div>
    );
  };

  useEffect(() => {
    if (!isOpen) return undefined;
    const updateMenuPosition = () => {
      const rect = buttonRef.current?.getBoundingClientRect();
      if (!rect) return;
      setMenuPosition({
        top: Math.round(rect.bottom + 8),
        right: Math.max(12, Math.round(window.innerWidth - rect.right)),
      });
    };
    updateMenuPosition();

    const handlePointerDown = (event) => {
      const target = event.target;
      const clickedTrigger = menuRef.current?.contains(target);
      const clickedPanel = panelRef.current?.contains(target);
      if (!clickedTrigger && !clickedPanel) {
        onClose();
      }
    };
    window.addEventListener('resize', updateMenuPosition);
    window.addEventListener('scroll', updateMenuPosition, true);
    document.addEventListener('pointerdown', handlePointerDown);
    return () => {
      window.removeEventListener('resize', updateMenuPosition);
      window.removeEventListener('scroll', updateMenuPosition, true);
      document.removeEventListener('pointerdown', handlePointerDown);
    };
  }, [isOpen, onClose]);

  return (
    <div ref={menuRef} className="relative z-[200] no-drag">
      <button
        ref={buttonRef}
        type="button"
        onClick={onToggle}
        className="group/account relative flex h-10 w-10 items-center justify-center rounded-full text-zinc-300 transition-colors hover:text-white"
        aria-label="Open account menu"
      >
        <svg width="0" height="0" aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id="accountUsageGradient" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="var(--brandGradientStart)" />
              <stop offset="100%" stopColor="var(--brandGradientEnd)" />
            </linearGradient>
            <linearGradient id="accountOverageGradient" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#f43f5e" />
              <stop offset="100%" stopColor="#fb7185" />
            </linearGradient>
          </defs>
        </svg>
        <svg className="absolute inset-0 h-full w-full -rotate-90" viewBox="0 0 40 40" aria-hidden="true">
          <circle
            cx="20"
            cy="20"
            r={avatarRadius}
            fill="none"
            stroke={usageNeedsAttention ? 'url(#accountOverageGradient)' : 'url(#accountUsageGradient)'}
            strokeWidth="1.35"
            strokeLinecap="round"
            strokeDasharray={avatarCircumference}
            strokeDashoffset={avatarDashOffset}
          />
        </svg>
        <span className="relative flex h-7 w-7 items-center justify-center overflow-hidden rounded-full text-[11px] font-black leading-none">
          {avatarUrl ? (
            <img src={avatarUrl} alt="" className="h-full w-full object-cover transition-opacity duration-200 group-hover/account:opacity-20" />
          ) : (
            <span className="transition-opacity duration-200 group-hover/account:opacity-0">
              {initials}
            </span>
          )}
          <span className="absolute inset-0 flex items-center justify-center bg-[#050505]/85 text-[9px] font-black text-white opacity-0 transition-opacity duration-200 group-hover/account:opacity-100">
            {Math.round(usagePercent)}%
          </span>
        </span>
      </button>

      {typeof document !== 'undefined' && createPortal(
        <AnimatePresence>
          {isOpen && (
          <motion.div
            ref={panelRef}
            initial={{ opacity: 0, y: -6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
            style={{ top: menuPosition.top, right: menuPosition.right }}
            className="responsive-account-menu fixed z-[2147483647] w-[276px] overflow-hidden rounded-2xl border border-white/[0.075] bg-[#080808]/95 shadow-[0_24px_80px_rgba(0,0,0,0.85)] backdrop-blur-xl"
          >
            <div className="relative border-b border-white/[0.06] px-4 py-4">
              <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-white/20 to-transparent" />
              <div className="mb-5 flex items-center justify-between gap-3">
                <div className="flex min-w-0 items-center gap-2">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-white/[0.08] bg-white/[0.035] text-zinc-300">
                    <BarChart3 size={13} />
                  </span>
                  <span className="truncate text-[15px] font-semibold leading-none tracking-tight text-zinc-100">Call usage</span>
                </div>
                <button
                  type="button"
                  onClick={onUpgrade}
                  className="rounded-full border border-white/[0.12] bg-white/[0.92] px-3 py-1.5 text-[11px] font-semibold leading-none text-black transition-all hover:bg-white"
                >
                  Upgrade
                </button>
              </div>

              <div className="mb-5">
                <div className="mb-2 flex items-end justify-between">
                  <span className="text-[11px] font-medium uppercase tracking-[0.18em] text-zinc-600">Used</span>
                  <span className={`text-[28px] font-light leading-none tracking-tight tabular-nums ${usageAccentClass}`}>{Math.round(usagePercent)}%</span>
                </div>
                <div className="h-px overflow-hidden rounded-full bg-white/[0.08]">
                  <div
                    className="h-full rounded-full transition-[width] duration-500 ease-out"
                    style={{
                      width: `${cappedUsagePercent}%`,
                      background: usageBarBackground,
                    }}
                  />
                </div>
              </div>

              <div className="space-y-3.5 text-[13px] leading-none">
                <div className="flex items-center justify-between gap-4">
                  <span className="font-medium text-zinc-500">Total minutes</span>
                  <span className="font-semibold text-zinc-100 tabular-nums">{usage?.is_demo ? 'Unlimited' : `${formatMinutes(includedMinutes)} min`}</span>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <span className="font-medium text-zinc-500">Minutes used</span>
                  <span className={`font-semibold tabular-nums ${usageAccentClass}`}>{formatMinutes(usedMinutes)} min</span>
                </div>
                {overageEnabled ? (
                  <>
                    <div className="flex items-center justify-between gap-4">
                      <span className="font-medium text-zinc-500">Overage</span>
                      <span className={`font-semibold tabular-nums ${isOverage ? 'text-rose-300' : 'text-zinc-100'}`}>
                        {formatMinutes(Math.max(overageMinutes, overageUsedMinutes))} min
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-4">
                      <span className="font-medium text-zinc-500">Estimated overage</span>
                      <span className={`font-semibold tabular-nums ${isOverage ? 'text-rose-300' : 'text-zinc-100'}`}>
                        ${overageAmount.toFixed(2)}
                      </span>
                    </div>
                  </>
                ) : isOverLimit ? (
                  <div className="flex items-center justify-between gap-4">
                    <span className="font-medium text-zinc-500">Over limit</span>
                    <span className="font-semibold text-rose-300 tabular-nums">
                      {formatMinutes(overageUsedMinutes)} min
                    </span>
                  </div>
                ) : null}
                {overageEnabled && overageCap > 0 && (
                  <div className="flex items-center justify-between gap-4">
                    <span className="font-medium text-zinc-500">Overage limit</span>
                    <span className={`font-semibold tabular-nums ${overageLimitReached ? 'text-rose-300' : 'text-zinc-100'}`}>
                      ${overageCap.toFixed(2)}
                    </span>
                  </div>
                )}
              </div>
              {usage?.alert_level === 'warning' && (
                <WarningMessage tone="amber">
                  You have used 80% of your included minutes.
                </WarningMessage>
              )}
              {usage?.alert_level === 'limit' && !overageEnabled && (
                <WarningMessage>
                  Included minutes are exhausted. Upgrade to continue calls.
                </WarningMessage>
              )}
              {usage?.alert_level === 'overage' && overageEnabled && (
                <WarningMessage>
                  {formatMinutes(overageMinutes)} overage minute{overageMinutes === 1 ? '' : 's'} at ${(overageRateCents / 100).toFixed(2)}/min. Estimated ${overageAmount.toFixed(2)} will be added to your next Stripe invoice.
                </WarningMessage>
              )}
              {overageLimitReached && (
                <WarningMessage>
                  New calls are paused until billing is updated in Stripe Billing Portal.
                </WarningMessage>
              )}
            </div>

            <div className="border-b border-white/[0.06] bg-white/[0.025] px-4 py-4">
              <div className="text-[11px] font-medium uppercase leading-none tracking-[0.18em] text-zinc-600">Current plan</div>
              <div className="mt-4">
                <div className="min-w-0">
                  <div className="truncate text-[18px] font-semibold leading-none tracking-tight text-zinc-100">{planName}</div>
                  <div className="mt-2 truncate text-[12px] font-medium leading-none text-zinc-500">{displayPlan}</div>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={onOpenSettings}
              className="flex w-full items-center justify-between px-4 py-4 text-left text-[14px] font-semibold leading-none tracking-tight text-zinc-200 transition-colors hover:bg-white/[0.045] hover:text-white"
            >
              <span>Settings</span>
              <Settings size={15} className="text-zinc-500" />
            </button>
          </motion.div>
          )}
        </AnimatePresence>,
        document.body
      )}
    </div>
  );
};

const DemoOutboundDestinationModal = ({ tenant }) => {
  const [status, setStatus] = useState('checking');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [inboundPhone, setInboundPhone] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const generation = tenant?.demo_generation;

  const check = useCallback(async (saveError = null) => {
    setStatus('checking');
    setError('');
    try {
      const result = await api.getDemoOutboundDestination();
      if (result?.enabled && result.generation !== generation) {
        setStatus('error');
        setError('This demo session has changed. Refresh the dashboard.');
        return;
      }
      setInboundPhone(result?.inbound_phone || null);
      const required = result?.enabled && !result?.complete;
      setStatus(required ? 'required' : 'closed');
      if (required && saveError) setError(saveError);
    } catch (e) {
      setError(e?.message || 'Could not verify this demo workspace. Try again.');
      setStatus('error');
    }
  }, [generation]);

  useEffect(() => {
    setPhone('');
    setEmail('');
    if (!tenant?.is_demo) { setStatus('closed'); return undefined; }
    void check();
    return undefined;
  }, [tenant?.is_demo, generation, check]);

  const submit = async (event) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      await api.saveDemoOutboundDestination({ phone, email: email.trim(), generation });
      setStatus('closed');
    } catch (e) {
      if (e?.status === 503 || e?.message?.includes('Request timed out')) {
        await check('Contact details were not confirmed. Check your entries and try again.');
      } else {
        setError(e?.message || 'Could not save contact details. Check them and try again.');
      }
    } finally {
      setSaving(false);
    }
  };

  if (status === 'closed' || !tenant?.is_demo) return null;
  return createPortal(
    <div className="fixed inset-0 z-[1800] flex items-center justify-center bg-black/70 p-5 backdrop-blur-sm" role="presentation">
      <motion.section initial={{ opacity: 0, y: 16, scale: 0.985 }} animate={{ opacity: 1, y: 0, scale: 1 }}
        className="relative w-full max-w-[480px] overflow-hidden rounded-[28px] border border-white/[0.09] bg-[#090909] shadow-[0_28px_90px_rgba(0,0,0,0.65)]"
        role="dialog" aria-modal="true" aria-labelledby="demo-outbound-title">
        <ModalSpectrumLine variant="general" />
        <div className="p-7 sm:p-9">
          {status === 'checking' ? <>
            <h2 className="text-xl font-semibold text-white">Checking demo readiness</h2>
            <p className="mt-3 text-sm text-zinc-400">Verifying the prepared demo before it can be used.</p>
          </> : status === 'error' ? <>
            <h2 className="text-xl font-semibold text-white">Demo destination required</h2>
            <p className="mt-3 text-sm text-zinc-400">We couldn’t verify this prepared demo yet. Retry to continue safely.</p>
            {error && <p className="mt-4 text-sm text-rose-300" role="alert">{error}</p>}
            <button type="button" onClick={() => check()} className="mt-6 h-11 rounded-full bg-white px-6 text-sm font-semibold text-black">Retry</button>
          </> : <>
            <h2 id="demo-outbound-title" className="text-[25px] font-semibold tracking-tight text-white">Demo contact details</h2>
            <p className="mt-3 text-sm leading-6 text-zinc-300">Use a phone number and email address you control. All demo contacts will use these details for outbound calls and emails.</p>
            <form className="mt-6" onSubmit={submit}>
              <label htmlFor="demo-inbound-phone" className="mb-2 block text-xs font-medium text-zinc-400">Inbound calls</label>
              <div className="mb-4 flex items-center gap-3 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4">
                <input id="demo-inbound-phone" readOnly value={inboundPhone || 'No assigned number'}
                  className="h-12 min-w-0 flex-1 bg-transparent text-white outline-none" />
                {inboundPhone && <Check size={18} className="text-emerald-400" aria-label="Assigned" />}
              </div>
              <label htmlFor="demo-outbound-phone" className="mb-2 block text-xs font-medium text-zinc-400">Outbound calls</label>
              <input id="demo-outbound-phone" type="tel" autoComplete="tel" inputMode="tel" required
                value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="(207) 555-0123"
                aria-describedby="demo-outbound-format" className="h-12 w-full rounded-xl border border-white/10 bg-white/[0.04] px-4 text-base text-white outline-none transition placeholder:text-zinc-700 focus:border-white/30" />
              <p id="demo-outbound-format" className="mt-2 text-xs text-zinc-500">Enter 10 digits, including the area code.</p>
              <label htmlFor="demo-contact-email" className="mb-2 mt-4 block text-xs font-medium text-zinc-400">Email</label>
              <input id="demo-contact-email" type="email" autoComplete="email" required
                value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com"
                className="h-12 w-full rounded-xl border border-white/10 bg-white/[0.04] px-4 text-base text-white outline-none transition placeholder:text-zinc-700 focus:border-white/30" />
              {error && <p className="mt-3 text-sm text-rose-300" role="alert">{error}</p>}
              <button type="submit" disabled={saving || !phone.trim() || !email.trim()} className="mt-6 h-12 w-full rounded-full bg-white text-sm font-semibold text-black transition hover:bg-zinc-200 disabled:cursor-not-allowed disabled:opacity-50">
                {saving ? 'Saving destination…' : 'Save and continue'}
              </button>
            </form>
          </>}
        </div>
      </motion.section>
    </div>, document.body,
  );
};

const SonarDashboard = () => {
  const restrictDemo = useDemoRestriction();
  const { isPhone, isCompact } = useDashboardViewport();
  const { session: authSession, profile, refreshProfile, workforce } = useAuth();
  const [currentRoute, setCurrentRoute] = useState(getInitialDashboardRoute);
  const [scenarioFromTasks, setScenarioFromTasks] = useState(null);
  const clearScenarioFromTasks = useCallback(() => setScenarioFromTasks(null), []);
  const responsiveEnabled = currentRoute !== 'scenarios' || isPhone;
  const tabletNavigation = responsiveEnabled && isCompact && !isPhone;
  useEffect(() => {
    if (responsiveEnabled && isCompact) document.body.dataset.nodemereResponsive = 'true';
    else delete document.body.dataset.nodemereResponsive;
    return () => { delete document.body.dataset.nodemereResponsive; };
  }, [responsiveEnabled, isCompact]);
  const [mountedRoutes, setMountedRoutes] = useState([currentRoute]);
  const [currentTime, setCurrentTime] = useState(new Date());
  const [marketplaceAgent, setMarketplaceAgent] = useState(null);
  const [pendingModel, setPendingModel] = useState(null);
  const [receptionistsAgent, setReceptionistsAgent] = useState(null);
  const [teamExperience, setTeamExperience] = useState('team');
  const [studioLaunchDestination, setStudioLaunchDestination] = useState('create');
  const [showReceptionistChoice, setShowReceptionistChoice] = useState(false);
  const [catalogVideoById, setCatalogVideoById] = useState({});
  useEffect(() => () => disposeCatalogChoiceVideo(), []);
  useEffect(() => {
    if (currentRoute !== 'receptionists') return;
    // Begin asynchronously on Teams load; the page-session promise retains one
    // random source and its media element across every modal opening.
    void preloadCatalogChoiceVideo();
  }, [currentRoute]);
  useEffect(() => {
    if (currentRoute !== 'receptionists') return undefined;
    let cancelled = false;
    api.getReceptionistCatalog().then((rows) => {
      if (cancelled || !Array.isArray(rows)) return;
      const videos = {};
      rows.forEach((row) => {
        if (row?.id != null && row.avatar_video) videos[String(row.id)] = avatarVideoUrl(row.avatar_video);
      });
      setCatalogVideoById(videos);
    }).catch(() => {
      if (!cancelled) setCatalogVideoById({});
    });
    return () => { cancelled = true; };
  }, [currentRoute]);

  const studioDirty = useRef(false);
  const pendingStudioExit = useRef(null);
  const [showStudioExit, setShowStudioExit] = useState(false);
  const cancelStudioExit = useCallback(() => { pendingStudioExit.current = null; setShowStudioExit(false); }, []);
  const updateStudioDirty = useCallback(value => { studioDirty.current = value; }, []);
  const requestStudioExit = useCallback(action => {
    if (studioDirty.current) { pendingStudioExit.current = action; setShowStudioExit(true); return false; }
    action();
    return true;
  }, []);
  const leaveStudio = useCallback(() => requestStudioExit(() => { studioDirty.current = false; setTeamExperience('team'); }), [requestStudioExit]);
  const leaveStudioToChoices = useCallback(() => requestStudioExit(() => { studioDirty.current = false; setTeamExperience('team'); setShowReceptionistChoice(true); }), [requestStudioExit]);
  const navigateDashboard = route => {
    const resume = () => requestStudioExit(() => { studioDirty.current = false; setTeamExperience('team'); setCurrentRoute(route); });
    if (isPhone && route !== currentRoute && !window.dispatchEvent(new CustomEvent('sonar:before-navigate', { cancelable: true, detail: { resume } }))) return;
    resume();
  };
  const openTaskScenario = async (id) => {
    const scenarios = await api.getScenarios();
    const scenario = scenarios?.find((item) => String(item.id) === String(id));
    if (!scenario) throw new Error('Could not open this Scenario.');
    setScenarioFromTasks(scenario);
    navigateDashboard('scenarios');
  };
  useEffect(() => {
    if (teamExperience !== 'studio') return;
    const warn = event => { if (studioDirty.current) { event.preventDefault(); event.returnValue = ''; } };
    const link = event => {
      const anchor = event.target.closest?.('a[href]');
      if (!anchor || anchor.target === '_blank' || anchor.getAttribute('href')?.startsWith('#')) return;
      if (studioDirty.current) {
        event.preventDefault(); event.stopPropagation();
        requestStudioExit(() => { studioDirty.current = false; window.location.assign(anchor.href); });
      }
    };
    // A same-URL history entry makes browser Back return to Team first.
    if (!window.history.state?.nodemereStudio) window.history.pushState({ ...window.history.state, nodemereStudio: true }, '', window.location.href);
    const back = event => {
      event.stopImmediatePropagation();
      if (!leaveStudio()) window.history.pushState({ ...window.history.state, nodemereStudio: true }, '', window.location.href);
    };
    window.addEventListener('beforeunload', warn);
    window.addEventListener('popstate', back, true);
    document.addEventListener('click', link, true);
    return () => {
      window.removeEventListener('beforeunload', warn);
      window.removeEventListener('popstate', back, true);
      document.removeEventListener('click', link, true);
    };
  }, [teamExperience, leaveStudio, requestStudioExit]);
  const [showCommander, setShowCommander] = useState(false);
  const [logoHover, setLogoHover] = useState(false);
  const [terminateAgent, setTerminateAgent] = useState(null);
  const [teamActionError, setTeamActionError] = useState('');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true);
  const railCollapsed = sidebarCollapsed || (responsiveEnabled && isCompact);
  const [staffBusinessId, setStaffBusinessId] = useState(null);
  const [businessUsage, setBusinessUsage] = useState(null);
  const [mobileBusiness, setMobileBusiness] = useState(null);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [reportProblemOpen, setReportProblemOpen] = useState(false);
  const [teamView, setTeamView] = useState('receptionists');
  const [peopleToolbarMeta, setPeopleToolbarMeta] = useState({ count: 0, loading: true });
  const [calendarToolbarMeta, setCalendarToolbarMeta] = useState({ count: 0, loading: true, hasAppointmentWithPerson: false });
  const [scenariosToolbarMeta, setScenariosToolbarMeta] = useState({ count: 0, loading: true });
  const [scenariosIntroClicked, setScenariosIntroClicked] = useState(false);
  const [callLogsToolbarMeta, setCallLogsToolbarMeta] = useState({ count: 0, loading: true });
  const [terminateAgentHasAppointments, setTerminateAgentHasAppointments] = useState(false);
  const [archivedAgents, setArchivedAgents] = useState([]);
  const [archivedAgentsLoading, setArchivedAgentsLoading] = useState(false);
  const [teamStaffLoading, setTeamStaffLoading] = useState(true);
  const [teamHasLoaded, setTeamHasLoaded] = useState(false);
  const [dismissedPopupIds, setDismissedPopupIds] = useState([]);
  const [manualPopupId, setManualPopupId] = useState(null);
  const [backendTasklistState, setBackendTasklistState] = useState(null);
  const [showSetupGuide, setShowSetupGuide] = useState(true);
  const [planLimitDetail, setPlanLimitDetail] = useState(null);
  const [showPlanChangePopup, setShowPlanChangePopup] = useState(false);
  const [nestStageExpanded, setNestStageExpanded] = useState(false);
  const [nestToolsContainer, setNestToolsContainer] = useState(null);
  const tasklistPersistRef = useRef('');
  const userId = authSession?.user?.id || profile?.id || null;

  useEffect(() => {
    const handleScenarioIntroClicked = () => setScenariosIntroClicked(true);
    window.addEventListener('sonar:scenario-intro-clicked', handleScenarioIntroClicked);
    return () => window.removeEventListener('sonar:scenario-intro-clicked', handleScenarioIntroClicked);
  }, []);

  useEffect(() => {
    const handlePlanLimit = (event) => setPlanLimitDetail(event.detail || null);
    window.addEventListener('nodemere:plan-limit', handlePlanLimit);
    return () => window.removeEventListener('nodemere:plan-limit', handlePlanLimit);
  }, []);

  useEffect(() => {
    if (!SHOW_AUTOMATIC_DASHBOARD_POPUPS || workforce?.tenant?.is_demo) {
      setShowPlanChangePopup(false);
      return;
    }
    const welcomePopupDismissed = profile?.popups?.plan_change_popup?.shown === true;
    setShowPlanChangePopup(Boolean(profile?.plan) && !welcomePopupDismissed);
  }, [profile?.plan, profile?.popups, workforce?.tenant?.is_demo]);

  const handleClosePlanChangePopup = useCallback(async () => {
    setShowPlanChangePopup(false);
    if (!userId) return;

    const currentPopups = profile?.popups && typeof profile.popups === 'object' ? profile.popups : {};
    const { error } = await supabase
      .from('users')
      .update({
        popups: {
          ...currentPopups,
          plan_change_popup: {
            ...(currentPopups.plan_change_popup || {}),
            type: 'gasp',
            shown: true,
          },
        },
      })
      .eq('id', userId);
    if (error) {
      console.error("SonarDashboard.jsx:event_1793");
      return;
    }
    refreshProfile?.();
  }, [profile?.popups, refreshProfile, userId]);

  const dismissPopup = useCallback(async (popup, dontRemindMe = false) => {
    if (!popup) return;
    setManualPopupId((currentId) => (currentId === popup.id ? null : currentId));
    const nextDismissedPopupIds = dismissedPopupIds.includes(popup.id)
      ? dismissedPopupIds
      : [...dismissedPopupIds, popup.id];
    setDismissedPopupIds(nextDismissedPopupIds);

    const persistDismissal = dontRemindMe || popup.id === 'tasklist_intro';
    if (!persistDismissal || !userId) return;

    const currentPopups = profile?.popups && typeof profile.popups === 'object' ? profile.popups : {};
    const currentPopupState = getPopupState(currentPopups, popup.id);
    const nextPopups = {
      ...currentPopups,
      [popup.id]: {
        ...currentPopupState,
        type: popup.type || currentPopupState.type,
        shown: true,
        hide: true,
      },
    };

    const { error } = await supabase
      .from('users')
      .update({ popups: nextPopups })
      .eq('id', userId);

    if (error) {
      console.error("SonarDashboard.jsx:event_1829");
      return;
    }

    refreshProfile?.();
  }, [dismissedPopupIds, profile?.popups, refreshProfile, userId]);

  useEffect(() => {
    setDismissedPopupIds([]);
    setManualPopupId(null);
  }, [currentRoute]);

  useEffect(() => {
    setDismissedPopupIds([]);
    setManualPopupId(null);
    setBackendTasklistState(null);
    setShowSetupGuide(true);
    tasklistPersistRef.current = '';
  }, [userId]);

  const saveShowSetupGuidePreference = useCallback(async (value) => {
    setShowSetupGuide(value);
    if (!userId) return;

    try {
      const { data: existingSettings, error: existingSettingsError } = await supabase
        .from('account_settings')
        .select('id,preferences,business_id')
        .eq('user_id', userId)
        .limit(1)
        .maybeSingle();
      if (existingSettingsError && existingSettingsError.code !== 'PGRST116') throw existingSettingsError;

      const nextPreferences = {
        ...(existingSettings?.preferences || {}),
        general: {
          ...((existingSettings?.preferences || {}).general || {}),
          show_setup_guide: value,
        },
      };

      if (existingSettings?.id) {
        const { error } = await supabase
          .from('account_settings')
          .update({ preferences: nextPreferences })
          .eq('id', existingSettings.id)
          .eq('user_id', userId);
        if (error) throw error;
      } else {
        const { error } = await supabase
          .from('account_settings')
          .insert({ user_id: userId, business_id: staffBusinessId || null, preferences: nextPreferences });
        if (error) throw error;
      }

      window.dispatchEvent(new CustomEvent('sonar:preferences-updated', {
        detail: { preferences: nextPreferences },
      }));
    } catch (error) {
      console.error("SonarDashboard.jsx:event_1883");
    }
  }, [staffBusinessId, userId]);

  useEffect(() => {
    if (!userId) return undefined;
    let cancelled = false;
    supabase
      .from('account_settings')
      .select('preferences')
      .eq('user_id', userId)
      .limit(1)
      .maybeSingle()
      .then(({ data, error }) => {
        if (cancelled) return;
        if (error && error.code !== 'PGRST116') {
          console.error("SonarDashboard.jsx:event_1899");
          return;
        }
        setShowSetupGuide(data?.preferences?.general?.show_setup_guide !== false);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  useEffect(() => {
    const handlePreferencesUpdated = (event) => {
      const nextValue = event.detail?.preferences?.general?.show_setup_guide;
      if (typeof nextValue === 'boolean') setShowSetupGuide(nextValue);
    };
    window.addEventListener('sonar:preferences-updated', handlePreferencesUpdated);
    return () => window.removeEventListener('sonar:preferences-updated', handlePreferencesUpdated);
  }, []);

  useEffect(() => {
    if (!userId) return;
    supabase.from('businesses').select('id,avatar,current_cycle_used_seconds,current_cycle_included_seconds,current_cycle_overage_seconds,current_cycle_started_at,current_cycle_ends_at').eq('user_id', userId).limit(1).maybeSingle()
      .then(({ data, error }) => {
        if (error) console.error("SonarDashboard.jsx:event_1922");
        if (data?.id) {
          setStaffBusinessId(data.id);
          setBusinessUsage(data);
        }
      });
    api.getBillingUsage().then((data) => {
      if (data) setBusinessUsage((current) => ({ ...(current || {}), ...data }));
    });
  }, [userId]);

  useEffect(() => {
    if (!isPhone || !userId) return;
    let active = true;
    api.getBusinessProfile().then((data) => { if (active) setMobileBusiness(data); }).catch(() => {});
    return () => { active = false; };
  }, [isPhone, userId]);

  useEffect(() => {
    if (!isPhone) return undefined;
    const refreshMobileBusiness = (event) => {
      if (event.detail?.business) {
        setMobileBusiness(event.detail.business);
        return;
      }
      api.getBusinessProfile().then((data) => setMobileBusiness(data)).catch(() => {});
    };
    window.addEventListener('sonar:business-profile-updated', refreshMobileBusiness);
    return () => window.removeEventListener('sonar:business-profile-updated', refreshMobileBusiness);
  }, [isPhone]);

  useEffect(() => {
    if (!staffBusinessId) return undefined;
    const channel = supabase
      .channel(`business-usage-${staffBusinessId}`)
      .on(
        'postgres_changes',
        { event: 'UPDATE', schema: 'public', table: 'businesses', filter: `id=eq.${staffBusinessId}` },
        (payload) => {
          setBusinessUsage((current) => ({ ...(current || {}), ...(payload.new || {}) }));
          api.getBillingUsage().then((data) => {
            if (data) setBusinessUsage((current) => ({ ...(current || {}), ...data }));
          });
        }
      )
      .subscribe();
    return () => {
      supabase.removeChannel(channel);
    };
  }, [staffBusinessId]);

  const ensureStaffBusiness = async ({ createIfMissing = false } = {}) => {
    if (staffBusinessId) return { id: staffBusinessId };
    if (!userId) throw new Error('User not found');
    const { data, error } = await supabase.from('businesses').select('id').eq('user_id', userId).limit(1).maybeSingle();
    if (error) throw error;
    if (data?.id) {
      setStaffBusinessId(data.id);
      return data;
    }
    if (!createIfMissing) return null;
    const { data: created, error: createError } = await supabase.from('businesses').insert({ user_id: userId }).select('id').single();
    if (createError) throw createError;
    setStaffBusinessId(created.id);
    return created;
  };

  const [agentScenarios, setAgentScenarios] = useState({});

  useEffect(() => {
    window.localStorage.setItem(DASHBOARD_ROUTE_STORAGE_KEY, currentRoute);
    setMountedRoutes((routes) => (
      routes.includes(currentRoute) ? routes : [...routes, currentRoute]
    ));
  }, [currentRoute]);

  const loadAgentScenarios = async () => {
    try {
      if (!userId) {
        setAgentScenarios({});
        return;
      }

      const data = await api.getScenarios();

      const map = {};
      if (Array.isArray(data)) {
        data.forEach(s => {
          if (s.assigned_to && s.assigned_to.trim()) {
            map[s.assigned_to.trim().toLowerCase()] = s;
          }
        });
      }
      setAgentScenarios(map);
    } catch (err) { console.error("SonarDashboard.jsx:event_1998"); }
  };

  useEffect(() => {
    if (currentRoute === 'receptionists') loadAgentScenarios();
  }, [currentRoute, userId]);

  const loadArchivedAgents = useCallback(async () => {
    setArchivedAgentsLoading(true);
    try {
      const [allAgents, creations] = await Promise.all([api.getAgents({ includeArchived: true }), api.getArchivedCreations()]);
      setArchivedAgents([...(creations || []), ...(Array.isArray(allAgents)
        ? allAgents.filter((agent) => agent?.is_archived || agent?.is_active === false || String(agent?.raw_status || agent?.status || '').toLowerCase() === 'archived')
        : [])]);
    } finally {
      setArchivedAgentsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (currentRoute !== 'receptionists' || teamExperience !== 'team') return;
    loadArchivedAgents().catch(() => {
      setTeamActionError('Could not load archived receptionists. Please try again.');
    });
  }, [currentRoute, teamExperience, loadArchivedAgents]);

  useEffect(() => {
    let cancelled = false;
    setTerminateAgentHasAppointments(false);
    if (!terminateAgent?.id) return undefined;
    supabase
      .from('appointments')
      .select('id')
      .eq('receptionist_id', terminateAgent.id)
      .limit(1)
      .then(({ data, error }) => {
        if (cancelled || error) return;
        setTerminateAgentHasAppointments((data || []).length > 0);
      });
    return () => {
      cancelled = true;
    };
  }, [terminateAgent?.id]);

  const {
    tasks,
    agents,
    controlState,
    session,
    systemLogs,
    pipeline,
    reactions,
    summary,
    wsStatus,
    agentsLoading,
    updateAgentDirection,
    removeAgent,
    refresh,
  } = useSonarState();
  const loadTasklistState = useCallback(async () => {
    if (!userId) {
      setBackendTasklistState(null);
      return;
    }

    try {
      const business = await api.getBusinessProfile();
      let authenticatorConfigured = false;
      try {
        const { data, error } = await supabase.auth.mfa.listFactors();
        if (!error) authenticatorConfigured = (data?.totp || []).some((factor) => factor?.status === 'verified');
      } catch {
        // Keep the task incomplete if MFA status cannot be confirmed.
      }

      let staffRows = [];
      let serviceRows = [];
      let purchasedNumberRows = [];
      let activeCustomFieldKeys = [];

      if (business?.id) {
        const [staffResponse, servicesResponse, purchasedNumbersResponse, customFieldsResponse] = await Promise.all([
          api.getStaff(false),
          api.getServices(),
          supabase
            .from('purchased_numbers')
            .select('phone_number,status,is_active,kind,quality_check_status')
            .eq('business_id', business.id),
          supabase
            .from('people_schema')
            .select('field_key,is_active')
            .eq('business_id', business.id)
            .eq('is_active', true),
        ]);

        staffRows = staffResponse || [];
        serviceRows = servicesResponse || [];

        if (purchasedNumbersResponse.error) {
          console.error("SonarDashboard.jsx:event_2100");
        } else {
          purchasedNumberRows = purchasedNumbersResponse.data || [];
        }

        if (customFieldsResponse.error) {
          console.error("SonarDashboard.jsx:event_2106");
        } else {
          activeCustomFieldKeys = (customFieldsResponse.data || [])
            .map((field) => field.field_key)
            .filter(hasText);
        }
      }

      const nextTasklist = createTasklistState({
        business,
        agents,
        staff: staffRows,
        services: serviceRows,
        purchasedNumbers: purchasedNumberRows,
        activeCustomFieldKeys,
        authenticatorConfigured,
      });

      setBackendTasklistState(nextTasklist);

      const serialized = JSON.stringify(nextTasklist);
      if (tasklistPersistRef.current === serialized) return;
      tasklistPersistRef.current = serialized;

      const { error: updateError } = await supabase
        .from('users')
        .update({ tasklist: nextTasklist })
        .eq('id', userId);

      if (updateError) {
        console.error("SonarDashboard.jsx:event_2134");
        return;
      }

      refreshProfile?.();
    } catch (error) {
      console.error("SonarDashboard.jsx:event_2140");
    }
  }, [agents, refreshProfile, userId]);

  useEffect(() => {
    loadTasklistState();
  }, [loadTasklistState]);

  useEffect(() => {
    const reload = () => { void loadTasklistState(); };
    window.addEventListener('nodemere:authenticator-updated', reload);
    window.addEventListener('nodemere:phone-number-updated', reload);
    return () => {
      window.removeEventListener('nodemere:authenticator-updated', reload);
      window.removeEventListener('nodemere:phone-number-updated', reload);
    };
  }, [loadTasklistState]);

  useEffect(() => {
    if (!userId || !staffBusinessId) return undefined;
    const reload = () => loadTasklistState();
    const channel = supabase
      .channel(`tasklist-source-${userId}-${staffBusinessId}`)
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'businesses', filter: `id=eq.${staffBusinessId}` },
        reload
      )
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'staff', filter: `business_id=eq.${staffBusinessId}` },
        reload
      )
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'purchased_numbers', filter: `business_id=eq.${staffBusinessId}` },
        reload
      )
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'people_schema', filter: `business_id=eq.${staffBusinessId}` },
        reload
      )
      .subscribe();

    return () => {
      supabase.removeChannel(channel);
    };
  }, [loadTasklistState, staffBusinessId, userId]);

  const handleRestoreAgent = useCallback(async (agent) => {
    setTeamActionError('');
    try {
      const agentId = agent.id;
      const result = agent.created_receptionist_id != null ? await api.restoreCreation(agent.created_receptionist_id) : await api.restoreAgent(agentId);
      if (!result?.ok) return;
      setArchivedAgents((current) => current.filter((agent) => String(agent.id) !== String(agentId)));
      await refresh();
      await loadArchivedAgents();
    } catch (error) {
      setTeamActionError(error?.message || 'Could not restore receptionist. Please try again.');
    }
  }, [loadArchivedAgents, refresh]);

  const enrichedAgents = (agents || []).map(a => {
    const catalogVideo = (a.catalog_id != null ? catalogVideoById[String(a.catalog_id)] : null)
      || (a.avatar_video ? avatarVideoUrl(a.avatar_video) : null);
    const scenario = agentScenarios[a.name?.toLowerCase?.() || ''];
    if (scenario) {
      return { ...a, catalog_video: catalogVideo, _scenario: scenario, scenario_name: scenario.name, scenario_id: scenario.id };
    }
    return { ...a, catalog_video: catalogVideo, _scenario: null, scenario_name: null, scenario_id: null };
  });
  useEffect(() => {
    if (!agentsLoading && !archivedAgentsLoading && !teamStaffLoading) {
      setTeamHasLoaded(true);
    }
  }, [agentsLoading, archivedAgentsLoading, teamStaffLoading]);

  const teamInitialLoading = !teamHasLoaded && (agentsLoading || archivedAgentsLoading || teamStaffLoading);
  const popupContext = {
    currentRoute,
    teamView,
    agentsLoading,
    receptionistCount: enrichedAgents.length,
    calendarCount: calendarToolbarMeta.count,
    calendarLoading: calendarToolbarMeta.loading,
    calendarHasAppointmentWithPerson: calendarToolbarMeta.hasAppointmentWithPerson,
    peopleCount: peopleToolbarMeta.count,
    peopleLoading: peopleToolbarMeta.loading,
    scenariosCount: scenariosToolbarMeta.count,
    scenariosLoading: scenariosToolbarMeta.loading,
    scenariosIntroClicked,
    callLogsCount: callLogsToolbarMeta.count,
    callLogsLoading: callLogsToolbarMeta.loading,
  };
  const manualPopup = manualPopupId ? POPUP_DEFINITIONS.find((popup) => popup.id === manualPopupId) : null;
  const activeManualPopup = manualPopup && (() => {
    if (dismissedPopupIds.includes(manualPopup.id)) return null;
    const popupState = getPopupState(profile?.popups, manualPopup.id);
    if (popupState.shown !== false || popupState.hide !== false) return null;
    return manualPopup;
  })();
  const activePopup = showPlanChangePopup ? null : (activeManualPopup || (SHOW_AUTOMATIC_DASHBOARD_POPUPS ? POPUP_DEFINITIONS.find((popup) => {
    if (popup.manualOnly) return false;
    if (popup.placement !== 'dashboard' || dismissedPopupIds.includes(popup.id)) return false;
    const popupState = getPopupState(profile?.popups, popup.id);
    if (popupState.shown !== false || popupState.hide !== false) return false;
    return typeof popup.shouldShow === 'function' ? popup.shouldShow(popupContext) : true;
  }) : null));

  useEffect(() => {
    if (!pendingModel || !agents) return;
    const updated = agents.find(a => a.id === pendingModel.agentId);
    if (updated && updated.model === pendingModel.model) {
      setPendingModel(null);
    }
  }, [agents, pendingModel]);

  useEffect(() => {
    const t = setInterval(() => setCurrentTime(new Date()), 1000);
    return () => clearInterval(t);
  }, []);

  const navItems = [
    { id: 'receptionists', icon: <IdCardLanyard size={18} />, label: 'Team' },
    { id: 'calendar', icon: <CalendarFold size={18} />, label: 'Calendar' },
    { id: 'tasks', icon: <ListTodo size={18} />, label: 'Tasks' },
    { id: 'pipeline', icon: <BookUser size={18} />, label: 'People' },
    { id: 'scenarios', icon: <Webhook size={18} />, label: 'Scenarios', beta: true },
    { id: 'live-monitoring', icon: <Activity size={18} />, label: 'Reports' },
    { id: 'call-logs', icon: <Phone size={18} />, label: 'Call Logs' },
    ...(tabletNavigation ? [{ id: 'settings', icon: <Settings size={18} />, label: 'Settings' }] : []),
  ].filter(item => workforce?.tenant?.role !== 'STAFF' || ['calendar', 'pipeline', 'settings'].includes(item.id));

  const renderView = (route = currentRoute) => {
    if (workforce?.tenant?.role === 'STAFF' && !['calendar','pipeline','settings'].includes(route)) {
      return <div className="p-8 text-zinc-300">Use Calendar or People for front-desk work. Other sections require a Manager or Owner.</div>;
    }
    switch (route) {
      case 'receptionists':
        if (teamExperience !== 'team') return <Suspense fallback={<div className="dashboard-mobile-viewport-loader h-full grid place-items-center"><CubePreloader /></div>}><OfficeExperience initialDestination={studioLaunchDestination} onReturn={leaveStudio} onBackToChoices={leaveStudioToChoices} hiredCatalogIds={enrichedAgents.map((agent) => agent.catalog_id).filter(Boolean)} hiredVoiceIds={enrichedAgents.map((agent) => agent.elevenlabs_voice_id).filter(Boolean)} onHire={async (receptionist) => {
          const result = await api.hireReceptionist(receptionist);
          if (!result) throw new Error('Failed to hire receptionist');
          await refresh();
          await loadAgentScenarios();
          setCurrentRoute('receptionists');
          setTeamView('receptionists');
          setTeamExperience('team');
          return result;
        }} onDirtyChange={updateStudioDirty} onSaved={async () => { await refresh(); await loadAgentScenarios(); }} /></Suspense>;
        return (
          <div className={`receptionists-page-scope relative h-full ${marketplaceAgent ? 'overflow-hidden' : 'overflow-auto'} custom-scrollbar bg-[#020202] flex flex-col`}>
            {teamInitialLoading ? (
              <div className="dashboard-mobile-viewport-loader absolute inset-0 z-30 flex items-center justify-center bg-[#020202]">
                <CubePreloader />
              </div>
            ) : null}
            <div className="team-toolbar shrink-0 px-10 pb-3 pt-8 flex items-center justify-between">
              <div className="flex items-center gap-5">
                <div className={isCompact
                  ? 'team-view-tabs relative flex w-[280px] shrink-0 items-center gap-1 border-b border-white/[0.06] bg-[#050505] px-1.5 pb-0.5 pt-px'
                  : 'flex rounded-xl border border-white/[0.08] bg-white/[0.02] p-1'}
                  style={isPhone ? { width: 'calc(100% + 32px)', transform: 'translateX(-16px)' } : undefined}>
                  {isCompact && (
                    <>
                      <div className="absolute bottom-0 left-1.5 right-1.5 h-px bg-white/[0.04]" />
                      <div
                        className="absolute bottom-0 left-1.5 h-px rounded-full bg-gradient-to-r from-[var(--brandGradientStart)] to-[var(--brandGradientEnd)] shadow-[0_0_10px_color-mix(in_srgb,var(--brandGradientStart)_24%,transparent)] transition-transform duration-300 ease-out"
                        style={{
                          width: 'calc(50% - 0.1875rem)',
                          transform: `translateX(${teamView === 'staff' ? 'calc(100% + 0.25rem)' : '0'})`,
                        }}
                      />
                    </>
                  )}
                  <button
                    onClick={() => setTeamView('receptionists')}
                    className={isCompact
                      ? `relative flex ${isPhone ? 'h-11 text-[13px]' : 'h-10 text-[11px]'} flex-1 items-center justify-center rounded-none font-semibold tracking-[-0.02em] transition-all ${teamView === 'receptionists' ? 'text-zinc-100' : 'text-zinc-500 hover:bg-white/[0.04] hover:text-zinc-200'}`
                      : `relative px-4 py-2 text-[10px] font-bold uppercase tracking-wider rounded-lg transition-all ${teamView === 'receptionists' ? 'bg-white/[0.08] text-white' : 'text-zinc-500 hover:text-zinc-300'}`}
                  >
                    Receptionists
                  </button>
                  <button
                    onClick={() => setTeamView('staff')}
                    className={isCompact
                      ? `relative flex ${isPhone ? 'h-11 text-[13px]' : 'h-10 text-[11px]'} flex-1 items-center justify-center rounded-none font-semibold tracking-[-0.02em] transition-all ${teamView === 'staff' ? 'text-zinc-100' : 'text-zinc-500 hover:bg-white/[0.04] hover:text-zinc-200'}`
                      : `relative px-4 py-2 text-[10px] font-bold uppercase tracking-wider rounded-lg transition-all ${teamView === 'staff' ? 'bg-white/[0.08] text-white' : 'text-zinc-500 hover:text-zinc-300'}`}
                  >
                    Staff
                  </button>
                </div>
              </div>
              <div className="flex items-center gap-3">
                {teamView === 'receptionists' ? (
                  <>
                    <button aria-label="New Receptionist" onClick={() => setShowReceptionistChoice(true)} className={isPhone ? 'mobile-floating-add' : 'dashboard-neutral-button flex items-center gap-2 px-5 py-2.5 rounded-xl text-[11px] font-bold tracking-wider transition-all active:scale-95'}>{'New Receptionist'}</button>
                  </>
                ) : teamView === 'staff' ? (
                  <button aria-label="New Staff Member" onClick={() => window.dispatchEvent(new CustomEvent('team:open-staff-modal'))} className={isPhone ? 'mobile-floating-add' : 'dashboard-neutral-button flex items-center gap-2 px-5 py-2.5 rounded-xl text-[11px] font-bold tracking-wider transition-all active:scale-95'}>{'New Staff Member'}</button>
                ) : null}
              </div>
            </div>

            <div className="relative min-h-0 flex-1">
              <motion.div
                className="custom-scrollbar absolute inset-0 overflow-auto px-12 pb-8 pt-5"
                initial="hidden"
                animate={teamView === 'receptionists' && !teamInitialLoading ? 'visible' : 'hidden'}
                variants={teamPanelVariants}
                style={{ pointerEvents: teamView === 'receptionists' && !teamInitialLoading ? 'auto' : 'none' }}
                aria-hidden={teamView !== 'receptionists' || teamInitialLoading}
              >
                {teamActionError && <p role="alert" className="mb-4 text-xs text-rose-300">{teamActionError}</p>}
                {
                !teamInitialLoading && teamView === 'receptionists' && agentsLoading ? (
                  <div className="dashboard-mobile-viewport-loader flex min-h-full items-center justify-center pb-20">
                    <CubePreloader />
                  </div>
                ) : enrichedAgents.length === 0 ? (
                  <div className="flex min-h-full items-center justify-center pb-20 text-center">
                    <div className="team-empty-state flex flex-col items-center">
                      <Moon size={30} strokeWidth={1.7} className="mx-auto mb-4 text-zinc-500" />
                      <p className="text-[28px] font-semibold leading-none tracking-tight text-white">No receptionists</p>
                      <p className="text-[13px] leading-none text-zinc-500 -translate-y-1.5">Hire an AI receptionist to put your front desk to work.</p>
                    </div>
                  </div>
                ) : (
                  <TeamCards phone={isPhone}>
                    {[...enrichedAgents].sort((a, b) => {
                      const aHasActiveRole = ['inbound', 'outbound', 'all'].includes(normalizeAgentDirection(a.direction));
                      const bHasActiveRole = ['inbound', 'outbound', 'all'].includes(normalizeAgentDirection(b.direction));
                      return Number(bHasActiveRole) - Number(aHasActiveRole)
                        || new Date(b.hired_at) - new Date(a.hired_at);
                    }).map(agent => {
                      const reactionsMap = {};
                      for (const r of (reactions || [])) reactionsMap[r.agent_name] = r;
                      return (
                        <motion.div key={agent.id} variants={teamCardVariants}>
                          <AgentNode
                            agent={agent}
                            isActive={false}
                            reactions={reactionsMap[agent.name] || {}}
                            pendingModel={pendingModel?.agentId === agent.id ? pendingModel : null}
                            onOpenMarketplace={setMarketplaceAgent}
                            onOpenScenarios={setReceptionistsAgent}
                            onUpdateDirection={(agent, nextDirection) => {
                              setTeamActionError('');
                              updateAgentDirection(agent.id, nextDirection).catch(() => {
                                setTeamActionError('Could not save the receptionist role. Please try again.');
                              });
                            }}
                            onTerminate={(agent) => { setTeamActionError(''); setTerminateAgent(agent); }}
                            slim
                          />
                        </motion.div>
                      );
                    })}
                  </TeamCards>
                )}
              </motion.div>
              <motion.div
                className="custom-scrollbar absolute inset-0 overflow-auto px-12 pb-8 pt-5"
                initial="hidden"
                animate={teamView === 'archived' && !teamInitialLoading ? 'visible' : 'hidden'}
                variants={teamPanelVariants}
                style={{ pointerEvents: teamView === 'archived' && !teamInitialLoading ? 'auto' : 'none' }}
                aria-hidden={teamView !== 'archived' || teamInitialLoading}
              >
                {teamActionError && <p role="alert" className="mb-4 text-xs text-rose-300">{teamActionError}</p>}
                {
                !teamInitialLoading && teamView === 'archived' && archivedAgentsLoading ? (
                  <div className="dashboard-mobile-viewport-loader flex min-h-full items-center justify-center pb-20">
                    <CubePreloader />
                  </div>
                ) : archivedAgents.length > 0 ? (
                  <motion.div className="grid grid-cols-[repeat(auto-fill,340px)] items-start justify-start gap-6" variants={teamGridVariants}>
                    {archivedAgents.map((agent) => (
                      <motion.div key={agent.id} variants={teamCardVariants} className="box-border w-[340px] overflow-hidden rounded-[28px] border border-white/[0.04] bg-[#0A0A0A] opacity-80 transition hover:opacity-100">
                        <div className="relative h-[220px] overflow-hidden rounded-t-[28px]">
                          <img
                            src={agent.avatar || `${AVATAR_BASE}/${(agent.name || 'receptionist').toLowerCase()}.jpg`}
                            alt={agent.name || 'Receptionist'}
                            className="h-full w-full object-cover grayscale transition duration-500"
                            style={agent.stereotype === 'Studio Voice Design' ? { objectPosition: 'center 8%' } : undefined}
                            onError={(e) => {
                              e.target.style.display = 'none';
                              e.target.parentElement.classList.add('bg-gradient-to-br', 'from-zinc-800', 'to-zinc-950');
                            }}
                          />
                          <div className="absolute inset-0 bg-gradient-to-t from-[#0A0A0A] via-[#0A0A0A]/55 to-transparent" />
                          <div className="absolute left-4 top-4 rounded-full border border-white/[0.06] bg-black/60 px-2.5 py-1 text-[8px] font-bold uppercase tracking-widest text-zinc-500 backdrop-blur-xl">
                            Archived
                          </div>
                          <div className="absolute bottom-0 left-0 right-0 px-5 pb-4">
                            <h3 className="text-2xl font-bold leading-none tracking-tight text-white">{agent.name || agent.full_name || agent.first_name || 'Receptionist'}</h3>
                          </div>
                        </div>
                        <div className="space-y-4 p-6">
                          <p className="text-[12px] leading-5 text-zinc-500">
                            {agent.created_receptionist_id != null ? 'Your saved receptionist is archived. Restore them to the collection when you are ready.' : 'This receptionist is hidden from the active roster but appointment history remains intact.'}
                          </p>
                          <button
                            type="button"
                            onClick={() => handleRestoreAgent(agent)}
                            className="dashboard-neutral-button flex w-full items-center justify-center rounded-xl px-5 py-2.5 text-[11px] font-bold tracking-wider transition-all active:scale-95"
                          >
                            {agent.created_receptionist_id != null ? 'Restore to catalog' : 'Restore Receptionist'}
                          </button>
                        </div>
                      </motion.div>
                    ))}
                  </motion.div>
                ) : (
                  <div className="flex min-h-full items-center justify-center pb-20 text-center">
                    <div>
                      <p className="text-[13px] font-semibold text-zinc-300">No archived receptionists</p>
                      <p className="mt-2 text-[12px] text-zinc-600">Archived receptionists will appear here.</p>
                    </div>
                  </div>
                )}
              </motion.div>
              <motion.div
                className="custom-scrollbar absolute inset-0 overflow-auto px-12 pb-8 pt-5"
                initial="hidden"
                animate={teamView === 'staff' && !teamInitialLoading ? 'visible' : 'hidden'}
                variants={teamPanelVariants}
                style={{ pointerEvents: teamView === 'staff' && !teamInitialLoading ? 'auto' : 'none' }}
                aria-hidden={teamView !== 'staff' || teamInitialLoading}
              >
                <StaffManager
                  businessId={staffBusinessId}
                  ensureBusinessRecord={ensureStaffBusiness}
                  onBusinessLinked={setStaffBusinessId}
                  onLoadingChange={setTeamStaffLoading}
                  animateCards
                  isVisible={teamView === 'staff' && !teamInitialLoading}
                  hideIntro
                  hideToolbar
                  cardGridClassName="grid grid-cols-[repeat(auto-fill,380px)] items-start justify-start gap-8"
                  loadingFallback={teamView === 'staff' && !teamInitialLoading ? (
                    <div className="dashboard-mobile-viewport-loader flex min-h-full items-center justify-center pb-20">
                      <CubePreloader />
                    </div>
                  ) : <></>}
                />
              </motion.div>
            </div>
            <AnimatePresence>
              {receptionistsAgent && (
                <ScenariosModal
                  agent={receptionistsAgent}
                  onClose={() => setReceptionistsAgent(null)}
                  onScenarioAssigned={() => { refresh(); loadAgentScenarios(); }}
                />
              )}
            </AnimatePresence>

            <AnimatePresence>
              {showReceptionistChoice && <ReceptionistChoiceModal
                onClose={() => setShowReceptionistChoice(false)}
                onCreate={() => { setShowReceptionistChoice(false); setStudioLaunchDestination('create'); setTeamExperience('studio'); }}
                onHire={() => { setShowReceptionistChoice(false); setStudioLaunchDestination('catalog'); setTeamExperience('studio'); }}
              />}
            </AnimatePresence>
            <AnimatePresence>
              {terminateAgent && <ReceptionistActionConfirmation
                title={terminateAgent.stereotype === 'Studio Voice Design' ? 'Remove from team' : terminateAgentHasAppointments && terminateAgent.catalog_id == null ? 'Archive Receptionist' : 'Delete Receptionist'}
                action={terminateAgent.stereotype === 'Studio Voice Design' ? 'Remove from team' : terminateAgentHasAppointments && terminateAgent.catalog_id == null ? 'Archive' : 'Delete'}
                name={terminateAgent.first_name || terminateAgent.name}
                description={terminateAgent.stereotype === 'Studio Voice Design' ? 'This returns your saved receptionist to the collection. Their portrait, voice, profile, and history are preserved.' : terminateAgentHasAppointments && terminateAgent.catalog_id != null ? 'System receptionists with appointment history cannot be deleted or archived.' : terminateAgentHasAppointments ? 'This removes them from the active roster and preserves their record, portrait, voice, and history. You can restore them from Archived.' : 'This action cannot be undone.'}
                error={teamActionError}
                onClose={() => setTerminateAgent(null)}
                onConfirm={async () => {
                  try {
                    setTeamActionError('');
                    const result = await api.deleteAgent(terminateAgent.id);
                    if (!result?.ok) throw new Error('Failed to remove receptionist');
                    removeAgent(terminateAgent.id);
                    setTerminateAgent(null);
                    await loadArchivedAgents();
                    await loadAgentScenarios();
                  } catch (error) { setTeamActionError(error?.message || 'Could not remove receptionist. Please try again.'); }
                }}
              />}
            </AnimatePresence>
          </div>
        );
      case 'scenarios':
        return (
          <ScenariosPage
            onToolbarMetaChange={setScenariosToolbarMeta}
            scenarioFromTasks={scenarioFromTasks}
            onOpenedFromTasks={clearScenarioFromTasks}
            hideInitialIntroNode={activePopup?.id === 'scenarios_intro'}
            isActive={currentRoute === 'scenarios'}
            onOpenIntegrations={(provider) => {
              sessionStorage.setItem('sonar-settings-section', 'integrations');
              sessionStorage.setItem('sonar-integration-provider', provider || '');
              navigateDashboard('settings');
              window.dispatchEvent(new CustomEvent('sonar:settings-section', { detail: 'integrations' }));
            }}
          />
        );
      case 'live-monitoring':
        return <BusinessIntelligenceReport />;
      case 'settings':
        return <SettingsPage mobileUsage={businessUsage} onMobileUpgrade={() => { if (!restrictDemo()) window.location.href = '/pricing'; }} />;
      case 'calendar':
        return <CalendarPage onToolbarMetaChange={setCalendarToolbarMeta} />;
      case 'tasks':
        return <TasksPage isActive={currentRoute === 'tasks'} onOpenScenario={openTaskScenario} />;
      case 'call-logs':
        return <CallLogsPage onToolbarMetaChange={setCallLogsToolbarMeta} />;
      case 'pipeline':
        return <LeadsPage hideTitle onToolbarMetaChange={setPeopleToolbarMeta} />;
      case 'stats':
        return <BusinessIntelligenceReport />;
      default:
        return <PlaceholderView title={route} body="Coming soon" />;
    }
  };

  return (
    <DemoProvider>
    <AudioPlayerProvider>
    <DemoImportProvider key={userId}>
    <CallLogsProvider normalizeCall={normalizeCall}>
    <NestProvider
      businessId={staffBusinessId || businessUsage?.business_id || profile?.business_id}
      tasklistState={backendTasklistState}
    >
    <div data-responsive={responsiveEnabled} data-studio={currentRoute === 'receptionists' && teamExperience !== 'team'} className="sonar-dashboard-shell flex flex-col h-screen bg-[#020202] text-zinc-100 font-sans selection:bg-cyan-500/30 overflow-hidden">
      <style>{`
        .snap-x { scroll-snap-type: x proximity; }
        body { -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; letter-spacing: -0.015em; }
        .drag-region { -webkit-app-region: drag; }
        .no-drag { -webkit-app-region: no-drag; }
        .nest-toolbar-title, .nest-toolbar-meta { transition: opacity 420ms cubic-bezier(.16,1,.3,1); }
        .nest-stage-expanded .nest-toolbar-title { pointer-events: none; opacity: 0; }
        .nest-stage-expanded .nest-toolbar-meta { opacity: 0; }
      `}</style>

      <div className="drag-region fixed top-0 left-0 right-0 h-8 z-50 pointer-events-none" />

      {/* Toolbar */}
      <header className={`sonar-dashboard-chrome sonar-dashboard-header shrink-0 h-14 border-b border-white/5 bg-[#020202] flex items-center px-10 z-30 relative ${nestStageExpanded ? 'nest-stage-expanded' : ''}`}>
        <div className="absolute inset-0 pointer-events-none z-50 opacity-[0.03]">
          <div className="absolute inset-0 bg-[linear-gradient(rgba(18,16,16,0)_50%,rgba(0,0,0,0.25)_50%)] bg-[length:100%_4px]" />
        </div>
        <div className="absolute bottom-0 left-0 w-full h-[1px] bg-gradient-to-r from-transparent via-white/10 to-transparent" />

        {/* Logo */}
        <div className="absolute left-[38px] z-10 -translate-x-1/2">
          <img src={NODEMERE_LOGO_URL} alt="Nodemere" className="h-8 w-auto select-none" />
        </div>
        <CallLogsToolbarTitle active={currentRoute === 'call-logs'} loading={callLogsToolbarMeta.loading} />
        <PeopleToolbarTitle
          active={currentRoute === 'pipeline'}
          count={peopleToolbarMeta.count}
          loading={peopleToolbarMeta.loading}
        />
        <CalendarToolbarTitle
          active={currentRoute === 'calendar'}
          count={calendarToolbarMeta.count}
          loading={calendarToolbarMeta.loading}
        />
        <StaticToolbarTitle active={currentRoute === 'tasks'} title="Tasks" description="Scheduled calls and Scenario runs" />
        <StaticToolbarTitle
          active={currentRoute === 'live-monitoring'}
          title="Live Monitoring"
          description="Realtime call activity"
        />
        <StaticToolbarTitle
          active={currentRoute === 'receptionists'}
          title="Team"
          description="Manage receptionists and staff"
        />
        <StaticToolbarTitle
          active={currentRoute === 'scenarios'}
          title="Scenarios"
          beta
          description="Automate workflows with conditional logic"
        />
        <StaticToolbarTitle
          active={currentRoute === 'settings'}
          title="Settings"
          description="Account & business configuration"
        />
        <StaticToolbarTitle
          active={currentRoute === 'stats'}
          title="Project Intelligence"
          description="Source-aware project report"
        />

        <NestDock mobile={isPhone && responsiveEnabled} compactNotifications={isCompact} businessAvatar={businessUsage?.avatar || ''} onStageChange={setNestStageExpanded} toolsContainer={nestToolsContainer} />
        <div className="dashboard-header-actions no-drag relative z-20 ml-auto flex shrink-0 items-center">
          <div ref={setNestToolsContainer} />
          <div className="dashboard-account-controls flex items-center">
            {!nestStageExpanded && (
              <button
                type="button"
                onClick={() => {
                  setAccountMenuOpen(false);
                  if (!restrictDemo()) setReportProblemOpen(true);
                }}
                className="no-drag mr-2 hidden items-center gap-1.5 rounded-lg px-2.5 py-2 text-[10px] font-semibold tracking-[-0.01em] text-zinc-600 transition-all duration-300 hover:bg-white/[0.04] hover:text-zinc-300 lg:inline-flex"
              >
                <CircleQuestionMark size={14} />
                <span>Report a problem</span>
              </button>
            )}
            <AccountDropdown
              profile={profile}
              usage={businessUsage}
              isOpen={accountMenuOpen}
              onToggle={() => setAccountMenuOpen((open) => !open)}
              onClose={() => setAccountMenuOpen(false)}
              onOpenSettings={() => {
                setAccountMenuOpen(false);
                navigateDashboard('settings');
              }}
              onUpgrade={() => {
                setAccountMenuOpen(false);
                if (restrictDemo()) return;
                requestStudioExit(() => { studioDirty.current = false; window.location.href = '/pricing'; });
              }}
            />
          </div>
        </div>
      </header>

      {reportProblemOpen && (
        <ReportProblemModal
          currentPage={currentRoute}
          onClose={() => setReportProblemOpen(false)}
        />
      )}

      {/* Layout */}
      <div className="flex flex-1 min-h-0">
        <aside
          onMouseEnter={() => { if (!isCompact || !responsiveEnabled) setSidebarCollapsed(false); }}
          onMouseLeave={() => setSidebarCollapsed(true)}
          className={`sonar-dashboard-chrome ${teamExperience !== 'team' ? 'nodemere-studio-sidebar' : ''} group/sidebar flex flex-col border-r border-white/5 bg-[#020202] transition-[width] duration-200 ease-out ${railCollapsed ? 'w-[76px]' : 'w-[240px]'}`}
        >
          <div className="px-3 pt-10">
            <nav className="space-y-1">
              {navItems.map((item) => (
                <NavButton
                  key={item.id}
                  item={item}
                  isActive={currentRoute === item.id}
                  onClick={() => {
                    setSidebarCollapsed(true);
                    navigateDashboard(item.id);
                  }}
                  collapsed={railCollapsed}
                />
              ))}
            </nav>
          </div>
          <div className="mt-auto px-3 pb-5 pt-3">
            <button
              type="button"
              onClick={() => {
                setSidebarCollapsed(true);
                if (!restrictDemo()) setReportProblemOpen(true);
              }}
              title="Report a problem"
              className="no-drag group mb-1 flex w-full items-center gap-3.5 rounded-xl px-3 py-2.5 text-[13px] text-zinc-500 transition-colors hover:bg-white/5 hover:text-white lg:hidden"
            >
              <CircleQuestionMark size={15} className="shrink-0 text-zinc-600 transition-colors duration-300 group-hover:text-white" />
              <span className={`overflow-hidden font-bold tracking-tight whitespace-nowrap transition-[max-width,opacity,transform,margin] duration-180 ease-out ${railCollapsed ? 'ml-0 max-w-0 opacity-0 translate-x-[-4px]' : 'ml-0.5 max-w-[140px] opacity-100 translate-x-0'}`}>
                Report a problem
              </span>
            </button>
            {!tabletNavigation && <button
              type="button"
              onClick={() => {
                setSidebarCollapsed(true);
                navigateDashboard('settings');
              }}
              title={railCollapsed ? 'Settings' : undefined}
              className="no-drag group flex w-full items-center gap-3.5 rounded-xl px-3 py-2.5 text-[13px] text-zinc-500 transition-colors hover:bg-white/5 hover:text-white"
            >
              <Settings size={15} className="shrink-0 text-zinc-600 transition-colors duration-300 group-hover:text-white" />
              <span className={`overflow-hidden font-bold tracking-tight whitespace-nowrap transition-[max-width,opacity,transform,margin] duration-180 ease-out ${railCollapsed ? 'ml-0 max-w-0 opacity-0 translate-x-[-4px]' : 'ml-0.5 max-w-[140px] opacity-100 translate-x-0'}`}>
                Settings
              </span>
            </button>}
          </div>
        </aside>

        <main data-route={currentRoute} className="flex-1 flex flex-col min-w-0 bg-[#020202] relative">
          <DemoNotification />
          <div className="flex-1 overflow-hidden">
            <div className="relative h-full">
              {(mountedRoutes.includes(currentRoute)
                ? mountedRoutes
                : [...mountedRoutes, currentRoute]
              ).map((route) => {
                const isActive = route === currentRoute;
                return (
                  <motion.div
                    key={`${userId || 'anonymous'}:${route}`}
                    initial={false}
                    animate={{ opacity: isActive ? 1 : 0, y: isActive ? 0 : 10 }}
                    transition={isPhone ? { duration: 0.22, ease: [0.22, 1, 0.36, 1] } : { duration: 0.3 }}
                    aria-hidden={!isActive}
                    className={`absolute inset-0 h-full ${isActive ? 'z-10' : 'z-0'}`}
                    style={{
                      visibility: isActive ? 'visible' : 'hidden',
                      pointerEvents: isActive ? 'auto' : 'none',
                    }}
                  >
                    <ErrorBoundary>
                      {renderView(route)}
                    </ErrorBoundary>
                  </motion.div>
                );
              })}
            </div>
          </div>
        </main>
      </div>
      {isPhone && responsiveEnabled && teamExperience === 'team' && <MobileNavigation currentRoute={currentRoute} profile={profile} usage={businessUsage} business={mobileBusiness} onNavigate={navigateDashboard} onReportProblem={() => { if (!restrictDemo()) setReportProblemOpen(true); }} onAccount={() => { navigateDashboard('settings'); window.dispatchEvent(new CustomEvent('sonar:settings-section', { detail: 'account' })); }} onUsage={() => { navigateDashboard('settings'); window.dispatchEvent(new CustomEvent('sonar:settings-section', { detail: 'billing' })); }} />}
      {showStudioExit && <Suspense fallback={null}><StudioExitDialog onCancel={cancelStudioExit} onDiscard={() => {
        const action = pendingStudioExit.current;
        pendingStudioExit.current = null;
        studioDirty.current = false;
        setShowStudioExit(false);
        action?.();
      }} /></Suspense>}
      <PopupModal
        popup={currentRoute === 'receptionists' && teamExperience !== 'team' ? null : activePopup}
        profile={profile}
        onClose={(dontRemindMe) => dismissPopup(activePopup, dontRemindMe)}
      />
      <PlanChangePopupModal
        isOpen={showPlanChangePopup}
        onClose={handleClosePlanChangePopup}
        plan={profile?.plan || 'Free'}
      />
      <PlanLimitModal detail={planLimitDetail} onClose={() => setPlanLimitDetail(null)} />
      <DemoOutboundDestinationModal tenant={workforce?.tenant} />
      {showSetupGuide && (
        <TasklistWidget
          tasklistState={backendTasklistState || profile?.tasklist}
          onOpenIntro={() => setManualPopupId('tasklist_intro')}
          onHide={() => saveShowSetupGuidePreference(false)}
        />
      )}
      <PersistentAudioPlayer />
    </div>
    </NestProvider>
    </CallLogsProvider>
    </DemoImportProvider>
    </AudioPlayerProvider>
    </DemoProvider>
  );
};

export default SonarDashboard;
