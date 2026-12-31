import { receptionistHirePayload } from './receptionistHirePayload';

/**
 * SONAR API Client — Connects to local backend controller
 * Handles REST fetches and WebSocket subscriptions
 */

const API_BASE = window.sonar?.apiUrl || import.meta.env.VITE_API_URL || '';
const WS_URL = window.sonar?.wsUrl || import.meta.env.VITE_WS_URL || null;
const API_TIMEOUT_MS = 30000;
const CRM_READ_TIMEOUT_MS = 60000;
const PEOPLE_WRITE_TIMEOUT_MS = 60000;
const APPOINTMENT_WRITE_TIMEOUT_MS = 60000;
const BUSINESS_PROFILE_TIMEOUT_MS = 45000;

let authSessionRequest = null;

// All initial dashboard requests start together. Supabase already keeps the
// session in memory, but calling getSession once per request still creates a
// burst of redundant auth work. Share the in-flight lookup across callers.
async function getAuthSession() {
  if (!authSessionRequest) {
    authSessionRequest = import('./supabase')
      .then(({ supabase }) => supabase.auth.getSession())
      .finally(() => { authSessionRequest = null; });
  }
  return authSessionRequest;
}

async function buildAuthHeaders(extraHeaders = {}) {
  const { data } = await getAuthSession();
  const token = data?.session?.access_token;
  return {
    ...extraHeaders,
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

function reportApiError(detail, statusCode) {
  const value = detail?.detail || detail;
  if (statusCode === 402 && value && typeof value === 'object' && value.code !== 'audition_creation_limit_reached') {
    window.dispatchEvent(new CustomEvent('nodemere:plan-limit', { detail: value }));
  }
  const message = typeof value === 'string' ? value : value?.message || `Request failed (HTTP ${statusCode})`;
  const error = new Error(message);
  error.status = statusCode;
  error.detail = value;
  return error;
}

async function parseApiError(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    // Fall back to the HTTP status when the backend returned no JSON body.
  }
  return reportApiError(body, response.status);
}

async function fetchWithTimeout(url, options = {}, timeoutMs = API_TIMEOUT_MS) {
  if (timeoutMs == null) return fetch(url, options);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, {
      ...options,
      signal: options.signal || controller.signal,
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      throw new Error(`Request timed out after ${timeoutMs}ms`);
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

// ─── REST Helpers ───────────────────────────────────────────
async function fetchJSON(endpoint, timeoutMs = API_TIMEOUT_MS) {
  try {
    const headers = await buildAuthHeaders();
    const res = await fetchWithTimeout(`${API_BASE}${endpoint}`, { headers }, timeoutMs);
    if (!res.ok) throw await parseApiError(res);
    return await res.json();
  } catch (err) {
    const errorDetails = {
      endpoint,
      status: err?.status || null,
      message: err?.message || String(err),
      detail: err?.detail || null,
    };
    if (String(errorDetails.message || '').includes('Request timed out')) {
      console.debug("api.js:event_62", errorDetails);
    } else {
      console.error("api.js:event_62", errorDetails);
    }
    return null;
  }
}

async function strictGetJSON(endpoint, timeoutMs = API_TIMEOUT_MS) {
  const res = await fetchWithTimeout(`${API_BASE}${endpoint}`, { headers: await buildAuthHeaders() }, timeoutMs);
  if (!res.ok) throw await parseApiError(res);
  return res.json();
}

export const api = {
  getDemoOutboundDestination: () => strictGetJSON('/api/demo/preparation/outbound-destination', 90000),
  saveDemoOutboundDestination: (details) => postJSON('/api/demo/preparation/outbound-destination', details, 90000),
  demoTeam: () => strictGetJSON('/api/demo/team'),
  demoTeamCreateWorkspace: () => postJSON('/api/demo/team/workspace', {}, 60000),
  demoTeamInvite: (input) => postJSON('/api/demo/team/invitations', input),
  demoTeamRevoke: (id) => postJSON(`/api/demo/team/invitations/${encodeURIComponent(id)}/revoke`, {}),
  demoTeamAccess: (id, enabled) => postJSON(`/api/demo/team/reps/${encodeURIComponent(id)}/access/${enabled ? 'enable' : 'disable'}`, {}),
  demoTeamPassword: (id, password) => postJSON(`/api/demo/team/reps/${encodeURIComponent(id)}/password`, {password}),
  demoTeamPresence: () => postJSON('/api/demo/team/presence', {}),
  demoTeamPreview: (token) => postJSON('/api/demo/team/preview', {token}),
  demoTeamJoin: (input) => postJSON('/api/demo/team/join', input, 60000),
  demoStatus: (locker = false) => strictGetJSON('/api/demo/status' + (locker ? '?locker=true' : '')),
  enrollDemo: email => postJSON('/api/demo/prospects', { email }),
  inviteDemoOwner: email => postJSON('/api/demo/handoff', { email }),
  demoControl: (command) => postJSON('/api/demo/control', command, 60000),
  demoSnapshots: () => strictGetJSON('/api/demo/snapshots'),
  demoSnapshotAction: (command) => postJSON('/api/demo/snapshots', command, 120000),
  demoImportAccess: (credentials) => postJSON('/api/demo/import/access', credentials),
  demoImportScan: (reviewId) => strictGetJSON(`/api/demo/import/${encodeURIComponent(reviewId)}`, 60000),
  demoImportApply: (reviewId, review) => postJSON(`/api/demo/import/${encodeURIComponent(reviewId)}/apply`, review, 120000),
  demoImportCancel: (reviewId) => postJSON(`/api/demo/import/${encodeURIComponent(reviewId)}/cancel`, {}),
  demoReport: (id, version) => strictGetJSON(id ? `/api/demo/reports/${encodeURIComponent(id)}?version=${encodeURIComponent(version)}` : '/api/demo/reports/current'),
  approveDemoReport: (id, review) => postJSON(`/api/demo/reports/${encodeURIComponent(id)}/approve`, review),
  downloadDemoReport: async (id, version) => {
    const res=await fetchWithTimeout(`${API_BASE}/api/demo/reports/${encodeURIComponent(id)}/pdf?version=${encodeURIComponent(version)}`,{headers:await buildAuthHeaders()});
    if (!res.ok) throw new Error('The saved report changed or PDF download is unavailable. Refresh the report.');
    return await res.blob();
  },
  getStudioCreationQuota: () => strictGetJSON('/api/sonar/studio/quota'),
  generateStudioVoicePrompt: (definition) => postJSON('/api/sonar/studio/voice-prompt', definition, 20000),
  generateStudioReviewSummary: (ticket) => postJSON('/api/sonar/studio/review-summary', {generation_ticket: ticket}, 15000),
  getStudioVibeAudio: gender => strictGetJSON(`/api/sonar/studio/vibe-audio/${encodeURIComponent(gender)}`),
  designVoice: (definition) => postJSON('/api/sonar/studio/design', definition, 150000, { refreshRejectedSession: true }),
  generateReceptionistPortraits: (profile) => postJSON('/api/sonar/studio/portraits', profile, 180000),
  saveDesignedVoice: (voice) => postJSON('/api/sonar/studio/save', voice, 150000),
  createStudioCloneSession: () => postJSON('/api/contracts', { metadata: { source: 'nodemere_studio' } }),
  getDropIns: () => strictGetJSON('/api/sonar/drop-ins', 30000),
  getTasks: (first, last, history) => strictGetJSON(`/api/sonar/tasks?first=${first}&last=${last}&history=${history}`),
  searchTaskCustomers: (query) => strictGetJSON(`/api/sonar/tasks/customers?q=${encodeURIComponent(query)}`, CRM_READ_TIMEOUT_MS),
  getTaskCustomerRecords: (personId) => strictGetJSON(`/api/sonar/tasks/customers/${encodeURIComponent(personId)}/records`, CRM_READ_TIMEOUT_MS),
  scheduleTaskCall: (id, draft) => postJSON(`/api/sonar/tasks/${id}`, draft),
  editTaskCall: (id, draft) => putJSON(`/api/sonar/tasks/${id}`, draft),
  cancelTaskCall: (id, revision) => postJSON(`/api/sonar/tasks/${id}/cancel`, { revision }),
  retryTaskCall: (id, revision) => postJSON(`/api/sonar/tasks/${id}/retry`, { revision }, 90000),
  stopTaskScenario: (id) => postJSON(`/api/sonar/tasks/scenarios/${id}/stop`, {}),
  getDashboardBootstrap: () => fetchJSON('/api/sonar/dashboard/bootstrap'),
  getDropInTemplates: () => strictGetJSON('/api/sonar/drop-ins/templates'),
  saveDropInBuilder: (builder) => putJSON('/api/sonar/drop-ins/builder', builder),
  createDropIn: (draft) => postJSON('/api/sonar/drop-ins', draft),
  updateDropIn: (id, draft) => putJSON(`/api/sonar/drop-ins/${encodeURIComponent(id)}`, draft),
  deleteDropIn: (id) => deleteJSON(`/api/sonar/drop-ins/${encodeURIComponent(id)}`),
  reorderDropIns: (order) => putJSON('/api/sonar/drop-ins/order', order),
  moveDropIn: (id, move) => putJSON(`/api/sonar/drop-ins/${encodeURIComponent(id)}/move`, move),
  runDropIn: (appointmentId, id, requestId) => postJSON(`/api/sonar/appointments/${encodeURIComponent(appointmentId)}/drop-ins/${encodeURIComponent(id)}/run`, { run_id: requestId }),
  getAgents: (options = {}) => fetchJSON(`/api/agents${options.includeArchived ? '?include_archived=true' : ''}`, null),
  getSystemSummary: () => fetchJSON('/api/system/summary'),
  getLivePulse: (limit = 30) => fetchJSON(`/api/events/live-pulse?limit=${limit}`),
  getLogs: (limit = 50) => fetchJSON(`/api/logs?limit=${limit}`),
  getControlState: () => fetchJSON('/api/control-state'),
  getSession: () => fetchJSON('/api/session'),
  getPipeline: () => fetchJSON('/api/pipeline'),
  getReceptionistCatalog: () => fetchJSON('/api/sonar/receptionists/catalog', null),
  getCatalogVideoCandidates: () => fetchJSON('/api/sonar/receptionists/catalog/video-candidates'),
  checkReceptionistVoiceHealth: () => strictGetJSON('/api/sonar/receptionists/voice-health'),
  getVoiceCatalog: ({ includeUnavailable = false, recheck = false } = {}) => strictGetJSON(`/api/voice-catalog?include_unavailable=${includeUnavailable ? 'true' : 'false'}&recheck=${recheck ? 'true' : 'false'}`),
  getVoiceCatalogVoice: (voiceId) => strictGetJSON(`/api/voice-catalog/${encodeURIComponent(voiceId)}`),
  getPeople: (limit = 500) => fetchJSON(`/api/sonar/people?limit=${limit}`),
  getPeopleColumns: () => strictGetJSON('/api/sonar/people/columns', BUSINESS_PROFILE_TIMEOUT_MS),
  changePeopleColumns: (payload) => putJSON('/api/sonar/people/columns', payload, 300000),
  getPeoplePage: (options) => postJSON('/api/sonar/people/page', options, CRM_READ_TIMEOUT_MS),
  getPeopleForCRM: (limit = 500, offset = 0, timeoutMs = CRM_READ_TIMEOUT_MS) => strictGetJSON(`/api/sonar/people?limit=${limit}&offset=${offset}`, timeoutMs),
  previewPeopleImport: async (file) => {
    const body = new FormData();
    body.append('file', file);
    const response = await fetchWithTimeout(`${API_BASE}/api/sonar/people/import/preview`, {
      method: 'POST', headers: await buildAuthHeaders(), body,
    }, 60000);
    if (!response.ok) throw await parseApiError(response);
    return response.json();
  },
  checkPeopleImport: (payload) => postJSON('/api/sonar/people/import/check', payload, 300000),
  checkPeopleNotesImport: (payload) => postJSON('/api/sonar/people/import/notes/check', payload, 300000),
  importPeopleBatch: (payload) => postJSON('/api/sonar/people/import/batch', payload, 120000),
  replacePeopleImport: (payload) => postJSON('/api/sonar/people/import/replace', payload, 300000),
  updatePeopleNotesImport: (payload) => postJSON('/api/sonar/people/import/notes/update', payload, 300000),
  getPerson: (id) => fetchJSON(`/api/sonar/people/${encodeURIComponent(id)}`),
  getBusinessProfile: () => fetchJSON('/api/sonar/business/profile', BUSINESS_PROFILE_TIMEOUT_MS),
  getBusinessProfileForSettings: () => strictGetJSON('/api/sonar/business/profile?include_settings=true', BUSINESS_PROFILE_TIMEOUT_MS),
  updateBusinessProfile: (business) => putJSON('/api/sonar/business/profile', business, BUSINESS_PROFILE_TIMEOUT_MS),
  getStaff: (activeOnly = true) => fetchJSON(`/api/sonar/staff?active_only=${activeOnly ? 'true' : 'false'}`, null),
  createStaff: (staff) => postJSON('/api/sonar/staff', staff),
  updateStaff: (id, staff) => putJSON(`/api/sonar/staff/${encodeURIComponent(id)}`, staff),
  deleteStaff: (id) => deleteJSON(`/api/sonar/staff/${encodeURIComponent(id)}`),
  getServices: (timeoutMs = API_TIMEOUT_MS) => fetchJSON('/api/sonar/services', timeoutMs),
  getServicesForSettings: () => strictGetJSON('/api/sonar/services', BUSINESS_PROFILE_TIMEOUT_MS),
  createService: (service) => postJSON('/api/sonar/services', service),
  updateService: (id, service) => putJSON(`/api/sonar/services/${encodeURIComponent(id)}`, service),
  deleteService: (id) => deleteJSON(`/api/sonar/services/${encodeURIComponent(id)}`),
  getAppointments: (limit = 500, offset = 0) => fetchJSON(`/api/sonar/appointments?limit=${limit}&offset=${offset}`),
  getAppointmentPage: (options) => postJSON('/api/sonar/appointments/page', options, CRM_READ_TIMEOUT_MS),
  getCalendarAppointments: (start, end, limit, offset) => strictGetJSON(
    `/api/sonar/appointments?start=${start}&end=${end}&limit=${limit}&offset=${offset}`, CRM_READ_TIMEOUT_MS,
  ),
  getPayments: (limit = 100) => fetchJSON(`/api/sonar/payments?limit=${limit}`),
  getInvoices: (limit = 100) => fetchJSON(`/api/sonar/invoices?limit=${limit}`),
  createAppointment: (appointment) => postJSON('/api/sonar/appointments', appointment),
  updateAppointment: (id, appointment) => putJSON(`/api/sonar/appointments/${encodeURIComponent(id)}`, appointment, APPOINTMENT_WRITE_TIMEOUT_MS),
  deleteAppointment: (id) => deleteJSON(`/api/sonar/appointments/${encodeURIComponent(id)}`),
  getPeopleDocuments: (limit = 1000, offset = 0) => fetchJSON(`/api/sonar/people/documents?limit=${limit}&offset=${offset}`),
  getPersonDocumentBlob: async (personId, documentId) => {
    const res = await fetchWithTimeout(`${API_BASE}/api/sonar/people/${encodeURIComponent(personId)}/documents/${encodeURIComponent(documentId)}/download`, {headers:await buildAuthHeaders()});
    if (!res.ok) throw await parseApiError(res);
    return res.blob();
  },
  getPersonDocumentUrl: async (personId, documentId) => {
    const res = await fetchWithTimeout(`${API_BASE}/api/sonar/people/${encodeURIComponent(personId)}/documents/${encodeURIComponent(documentId)}/download`, {headers:await buildAuthHeaders()});
    if (!res.ok) throw await parseApiError(res);
    return {url:URL.createObjectURL(await res.blob())};
  },
  renamePersonDocument: (personId, documentId, fileName) => putJSON(`/api/sonar/people/${encodeURIComponent(personId)}/documents/${encodeURIComponent(documentId)}`, { file_name: fileName }),
  deletePersonDocument: (personId, documentId) => deleteJSON(`/api/sonar/people/${encodeURIComponent(personId)}/documents/${encodeURIComponent(documentId)}`),
  createPerson: (person) => postJSON('/api/sonar/people', person, PEOPLE_WRITE_TIMEOUT_MS),
  updatePerson: (id, person) => putJSON(`/api/sonar/people/${encodeURIComponent(id)}`, person, PEOPLE_WRITE_TIMEOUT_MS),
  deletePerson: (id) => deleteJSON(`/api/sonar/people/${encodeURIComponent(id)}`, PEOPLE_WRITE_TIMEOUT_MS),
  getScenarios: () => fetchJSON('/api/sonar/scenarios'),
  createScenario: (scenario) => postJSON('/api/sonar/scenarios', scenario),
  updateScenario: (id, scenario) => putJSON(`/api/sonar/scenarios/${encodeURIComponent(id)}`, scenario),
  deleteScenario: (id) => deleteJSON(`/api/sonar/scenarios/${encodeURIComponent(id)}`),
  createBillingPortal: () => postJSON('/api/sonar/billing/portal', {}),
  getBillingUsage: () => fetchJSON('/api/sonar/billing/usage'),
  submitBugReport: (report) => postJSON('/api/sonar/bugs', report),
  createPrivacyRequest: (request) => postJSON('/users/me/privacy-requests', request),
  closeAccount: () => postJSON('/users/me/account/close', {}),
  resetAccount: (confirmation) => postJSON('/users/me/account/reset', { confirmation }, 60000),
  requestAccountResetEmail: (confirmation) => postJSON('/users/me/account/reset/request-email', { confirmation }),
  confirmAccountResetEmail: (token) => postJSON('/users/me/account/reset/confirm', { token }, 60000),
  requestAccountDeletion: (request) => postJSON('/users/me/account/delete', request),
  reactivateAccount: () => postJSON('/users/me/account/reactivate', {}),
  getCronJobs: () => fetchJSON('/api/cron'),
  createCronJob: (job) => postJSON('/api/cron', job),
  deleteCronJob: (id) => deleteJSON(`/api/cron/${id}`),
  getReactions: () => fetchJSON('/api/reactions'),
  addReaction: (data) => postJSON('/api/reactions', data),
  getOpenRouterModels: () => fetchJSON('/api/openrouter/models'),
  getBusinessIntelligence: () => fetchJSON('/api/sonar/business-intelligence'),
  getNestHistory: (limit = 40) => fetchJSON(`/api/sonar/nest/history?limit=${limit}`),
  claimNestMilestone: (milestoneKey, details = {}) => postJSON('/api/sonar/nest/claim', {
    milestone_key: milestoneKey,
    ...details,
  }),
  getIntercomBootstrap: () => strictGetJSON('/api/sonar/nest/intercom/bootstrap'),
  updateIntercomSettings: (settings) => postJSON('/api/sonar/nest/intercom/settings', settings),
  createIntercomSession: (payload) => postJSON('/api/sonar/nest/intercom/session', payload),
  recordIntercomTurn: (payload = {}) => postJSON('/api/sonar/nest/intercom/turn', payload),
  getIntercomConversations: (query = '', limit = 40) => strictGetJSON(`/api/sonar/nest/intercom/conversations?limit=${limit}${query ? `&q=${encodeURIComponent(query)}` : ''}`),
  getIntercomConversation: (id) => strictGetJSON(`/api/sonar/nest/intercom/conversations/${encodeURIComponent(id)}`),
  saveIntercomConversation: (conversation) => postJSON('/api/sonar/nest/intercom/conversations', conversation),
  deleteIntercomConversation: (id) => deleteJSON(`/api/sonar/nest/intercom/conversations/${encodeURIComponent(id)}`),
  getProjectIntelligence: () => fetchJSON('/api/sonar/project-intelligence'),
  getPublicProjectIntelligence: () => fetchJSON('/api/public/project-intelligence'),
  reanalyzeProjectIntelligence: () => postJSON('/api/sonar/project-intelligence/reanalyze', {}),
  refreshMarketResearch: () => postJSON('/api/sonar/project-intelligence/market/refresh', {}),
  updateAgentModel: (agentId, model) => postJSON(`/api/agents/${agentId}/model`, { model }),
  patchAgent: (agentId, data) => patchJSON(`/api/agents/${agentId}`, data),
  deleteAgent: (agentId) => deleteJSON(`/api/agents/${agentId}`),
  getArchivedCreations: () => fetchJSON('/api/sonar/receptionists/created/archived', null),
  archiveCreation: (id) => postJSON(`/api/sonar/receptionists/created/${encodeURIComponent(id)}/archive`, {}),
  restoreCreation: (id) => postJSON(`/api/sonar/receptionists/created/${encodeURIComponent(id)}/restore`, {}),
  restoreAgent: (agentId) => postJSON(`/api/agents/${agentId}/restore`, {}),
  getPendingRestarts: () => fetchJSON('/api/pending-restarts'),
  clearPendingRestart: (id) => deleteJSON(`/api/pending-restarts/${id}`),
  hireReceptionist: (receptionist) => postJSON('/api/sonar/receptionists/hire', receptionistHirePayload(receptionist)),

  // Control commands via REST (fallback when IPC unavailable)
  setRuntime: (mode) => postJSON('/api/control/runtime', { mode }),
  setStage: (stage) => postJSON('/api/control/stage', { stage }),
  pingMax: () => postJSON('/api/control/ping-max', {}),
};

async function postJSON(endpoint, body, timeoutMs = API_TIMEOUT_MS, { refreshRejectedSession = false } = {}) {
  try {
    const headers = await buildAuthHeaders({ 'Content-Type': 'application/json' });
    const request = {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
    };
    const url = `${API_BASE}${endpoint}`;
    let res = await fetchWithTimeout(url, request, timeoutMs);
    if (!res.ok) {
      const failure = await parseApiError(res);
      // The auth middleware returns this before a voice-generation request can run.
      if (!refreshRejectedSession || failure.status !== 401 || failure.detail !== 'Invalid or expired authentication token.') {
        throw failure;
      }
      const { supabase } = await import('./supabase');
      const { data, error } = await supabase.auth.refreshSession();
      const token = data?.session?.access_token;
      if (error?.retryable || error?.name === 'AuthRetryableFetchError') {
        throw new Error('Could not refresh your session. Try generating the voice again.');
      }
      if (!token || error) throw reportApiError('Your session expired. Sign in again to generate voices.', 401);
      request.headers = { ...headers, Authorization: `Bearer ${token}` };
      res = await fetchWithTimeout(url, request, timeoutMs);
      if (!res.ok) {
        const retryFailure = await parseApiError(res);
        if (retryFailure.status === 401 && retryFailure.detail === 'Invalid or expired authentication token.') {
          throw reportApiError('Your session expired. Sign in again to generate voices.', 401);
        }
        throw retryFailure;
      }
    }
    return await res.json();
  } catch (err) {
    console.error(`api.js:event_150 ${endpoint} ${err?.status || ''} ${err?.message || String(err)}`);
    throw err;
  }
}

async function putJSON(endpoint, body, timeoutMs = API_TIMEOUT_MS) {
  const startedAt = performance.now();
  try {
    const headers = await buildAuthHeaders({ 'Content-Type': 'application/json' });
    const res = await fetchWithTimeout(`${API_BASE}${endpoint}`, {
      method: 'PUT',
      headers,
      body: JSON.stringify(body),
    }, timeoutMs);
    if (!res.ok) throw await parseApiError(res);
    return await res.json();
  } catch (err) {
    console.error(`API PUT failed: ${endpoint}; status=${err?.status || 'network/timeout'}; elapsed=${Math.round(performance.now() - startedAt)}ms; ${err?.message || String(err)}`);
    throw err;
  }
}

async function patchJSON(endpoint, body) {
  try {
    const headers = await buildAuthHeaders({ 'Content-Type': 'application/json' });
    const res = await fetchWithTimeout(`${API_BASE}${endpoint}`, {
      method: 'PATCH',
      headers,
      body: JSON.stringify(body),
    });
    if (!res.ok) throw await parseApiError(res);
    return await res.json();
  } catch (err) {
    console.error("api.js:event_182");
    throw err;
  }
}

async function deleteJSON(endpoint, timeoutMs = API_TIMEOUT_MS) {
  try {
    const headers = await buildAuthHeaders();
    const res = await fetchWithTimeout(`${API_BASE}${endpoint}`, {
      method: 'DELETE',
      headers,
    }, timeoutMs);
    if (!res.ok) throw await parseApiError(res);
    return await res.json();
  } catch (err) {
    console.error("api.js:event_197");
    throw err;
  }
}

// ─── WebSocket Client ───────────────────────────────────────
let ws = null;
let reconnectTimer = null;
const listeners = new Set();
const eventListeners = new Map(); // event_type → Set of callbacks

export function connectWebSocket(onStateChange) {
  if (!WS_URL) {
    if (onStateChange) onStateChange('disconnected');
    return;
  }

  if (ws && ws.readyState === WebSocket.OPEN) return;

  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    console.log('[SONAR] WebSocket connected');
    if (onStateChange) onStateChange('connected');
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);

      // Notify all listeners
      for (const listener of listeners) {
        listener(data);
      }

      // Notify event-type specific listeners
      if (data.event_type && eventListeners.has(data.event_type)) {
        for (const cb of eventListeners.get(data.event_type)) {
          cb(data);
        }
      }
    } catch (err) {
      console.error("api.js:event_243");
    }
  };

  ws.onclose = () => {
    console.log('[SONAR] WebSocket disconnected');
    if (onStateChange) onStateChange('disconnected');
    // Auto-reconnect after 3s
    reconnectTimer = setTimeout(() => connectWebSocket(onStateChange), 3000);
  };

  ws.onerror = (err) => {
    console.error("api.js:event_255");
  };
}

export function addMessageListener(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

export function addEventListener(eventType, callback) {
  if (!eventListeners.has(eventType)) {
    eventListeners.set(eventType, new Set());
  }
  eventListeners.get(eventType).add(callback);
  return () => {
    const set = eventListeners.get(eventType);
    if (set) set.delete(callback);
  };
}

export function disconnectWebSocket() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (ws) {
    ws.close();
    ws = null;
  }
}
