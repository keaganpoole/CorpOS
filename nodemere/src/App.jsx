import React, { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { Toaster } from 'react-hot-toast';

// Pages and Components
import HomePage from './pages/HomePage';
import PricingPage from './pages/PricingPage';
import OfferPage from './pages/OfferPage';
import AuthPage from './pages/AuthPage';
import SalesProposalPage from './pages/SalesProposalPage';
import DemoInvitePage from './pages/DemoInvitePage';
import OAuthConsentPage from './pages/OAuthConsentPage';
import AccountRecoveryPage from './pages/AccountRecoveryPage';
import Onboarding2Page from './pages/Onboarding2Page';
import ResetPasswordPage from './pages/ResetPasswordPage';
import AccountResetConfirmationPage from './pages/AccountResetConfirmationPage';
import PrivacyPolicyPage from './pages/PrivacyPolicyPage';
import DocumentUploadPage from './pages/DocumentUploadPage';
import CallerVerificationPage from './pages/CallerVerificationPage';
import VoiceClonePage from './pages/VoiceClonePage';
import VoiceCatalogPage from './pages/VoiceCatalogPage';
import SplashScreen from './components/SplashScreen';
import LegalDocumentPage from './components/LegalDocumentPage';
import LegalAcceptanceGate from './components/LegalAcceptanceGate';
import CookieNotice from './components/CookieNotice';
import VisitorTracking from './components/VisitorTracking';
import { WorkforceGate } from './components/WorkforceSecurity';
import CustomerExperienceFeedback from './components/CustomerExperienceFeedback';

const SHOW_CUSTOMER_EXPERIENCE_FEEDBACK = true;

// Sonar Dashboard
import SonarDashboard from './sonar/SonarDashboard';
import { Locker } from './sonar/components/DemoControl';
import DemoPreparationReport from './sonar/components/DemoPreparationReport';
import ProjectIntelligenceReport from './sonar/pages/ProjectIntelligenceReport';
import { visitorIntelligenceApi } from './lib/visitorIntelligenceApi';

const VisitorsPage = lazy(() => import('./pages/VisitorsPage'));
const ConceptsPage = lazy(() => import('./pages/concepts/ConceptsPage'));
const DesignsPage = lazy(() => import('./pages/designs/DesignsPage'));
const LoaderPreview = lazy(() => import('./pages/logo/LoaderPreview'));
const SplashComparison = lazy(() => import('./pages/logo/SplashComparison'));
const LogoPage = lazy(() => import('./pages/logo/LogoPage'));

function DashboardGate({ locker = false, report = false }) {
  const { session, profile, isLoading, workforce } = useAuth();

  if (isLoading) {
    return <SplashScreen />;
  }

  if (!session) {
    return <Navigate to="/auth" replace />;
  }

  if (profile?.account_status === 'pending_deletion') {
    return <AccountRecoveryPage />;
  }

  return <LegalAcceptanceGate><WorkforceGate>{!profile?.onboarded && !workforce?.tenant ? <Navigate to="/onboarding" replace /> : report ? <DemoPreparationReport /> : locker ? <Locker /> : <SonarDashboard />}</WorkforceGate></LegalAcceptanceGate>;
}

function OnboardingGate() {
  const { session, profile, workforce, isLoading } = useAuth();

  if (isLoading) {
    return <SplashScreen />;
  }

  if (!session) {
    return <Navigate to="/auth" replace />;
  }

  if (profile?.onboarded) {
    return <Navigate to="/dashboard" replace />;
  }

  if (workforce?.wasTeamMember && !workforce.tenant) {
    return <Navigate to="/dashboard" replace />;
  }

  return <LegalAcceptanceGate><WorkforceGate><Onboarding2Page /></WorkforceGate></LegalAcceptanceGate>;
}

function VisitorGate() {
  const { session, profile, isLoading } = useAuth();
  const [access, setAccess] = useState('checking');
  const localVisitorAccess = import.meta.env.DEV && (!import.meta.env.VITE_API_URL || /localhost|127\.0\.0\.1/.test(String(import.meta.env.VITE_API_URL)));
  useEffect(() => {
    let cancelled = false;
    if (!session) { setAccess('checking'); return () => { cancelled = true; }; }
    if (localVisitorAccess) { setAccess('allowed'); return () => { cancelled = true; }; }
    visitorIntelligenceApi.access()
      .then((result) => { if (!cancelled) setAccess(result?.authorized === true ? 'allowed' : 'denied'); })
      .catch((error) => { if (!cancelled) setAccess(error?.status === 403 ? 'denied' : 'unavailable'); });
    return () => { cancelled = true; };
  }, [localVisitorAccess, session?.access_token]);
  if (isLoading) return <SplashScreen />;
  if (!session) return <Navigate to="/auth" replace />;
  if (profile?.account_status === 'pending_deletion') return <AccountRecoveryPage />;
  if (access === 'denied') return <Navigate to="/dashboard" replace />;
  if (access === 'unavailable') return <div className="flex min-h-screen items-center justify-center bg-[#020202] p-6 text-center text-sm text-zinc-500">This internal page is temporarily unavailable.</div>;
  if (access !== 'allowed') return <SplashScreen />;
  return <Suspense fallback={<SplashScreen />}><VisitorsPage /></Suspense>;
}

function VoiceCatalogGate() {
  const { session, profile, isLoading, workforce } = useAuth();

  if (isLoading) return <SplashScreen />;
  if (!session) return <Navigate to="/auth" replace />;
  if (profile?.account_status === 'pending_deletion') return <AccountRecoveryPage />;

  return (
    <LegalAcceptanceGate>
      <WorkforceGate>
        {!profile?.onboarded && !workforce?.tenant
          ? <Navigate to="/onboarding" replace />
          : <VoiceCatalogPage />}
      </WorkforceGate>
    </LegalAcceptanceGate>
  );
}


function AppContent() {
  const { isLoading, isAppLoading } = useAuth();
  const location = useLocation();
  const isVoiceCloneEntry = location.pathname.startsWith('/clone');
  const isPublicStats = location.pathname === '/stats';
  const isVisitors = location.pathname.startsWith('/visitors');
  const isConcepts = location.pathname === '/concepts';
  const isDesigns = location.pathname === '/designs';

  if (location.pathname === '/verify' || location.pathname === '/verify/') {
    return <CallerVerificationPage />;
  }

  if (location.pathname === '/offer' || location.pathname === '/offer/') {
    return <OfferPage />;
  }

  if (location.pathname === '/logo/loader') {
    return <Suspense fallback={<div style={{ minHeight: '100vh', background: '#070b13' }} />}><LoaderPreview /></Suspense>;
  }

  if (location.pathname === '/logo/compare') {
    return <Suspense fallback={<div style={{ minHeight: '100vh', background: '#020202' }} />}><SplashComparison /></Suspense>;
  }

  if (location.pathname === '/logo' || location.pathname === '/logo/') {
    return <Suspense fallback={<div style={{ minHeight: '100vh', background: '#070b13' }} />}><LogoPage /></Suspense>;
  }

  if (isConcepts) {
    return <Suspense fallback={<div style={{ minHeight: '100vh', background: '#0b0d0e' }} />}><ConceptsPage /></Suspense>;
  }

  if (isDesigns) {
    return <Suspense fallback={<div style={{ minHeight: '100vh', background: '#08090b' }} />}><DesignsPage /></Suspense>;
  }

  if ((isLoading || isAppLoading) && !isVoiceCloneEntry && !isPublicStats) {
    return <SplashScreen />;
  }

  return (
    <>
      <Toaster
        position="bottom-center"
        toastOptions={{
          style: {
            background: '#333',
            color: '#fff',
          },
        }}
      />
      <Routes>
        {/* --- Public Routes --- */}
        <Route path="/" element={<><VisitorTracking /><HomePage /></>} />
        <Route path="/pricing" element={<PricingPage />} />
        <Route path="/auth" element={<AuthPage />} />
        <Route path="/sales-proposal" element={<SalesProposalPage />} />
        <Route path="/oauth/consent" element={<OAuthConsentPage />} />
        <Route path="/invite/:invitationId" element={<AuthPage />} />
        <Route path="/demo/join" element={<DemoInvitePage />} />
        <Route path="/onboarding" element={<OnboardingGate />} />
        <Route path="/onboarding2" element={<Navigate to="/onboarding" replace />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/account-reset/confirm" element={<AccountResetConfirmationPage />} />
        <Route path="/privacy-policy" element={<PrivacyPolicyPage />} />
        <Route path="/terms" element={<LegalDocumentPage documentKey="terms" />} />
        <Route path="/acceptable-use-policy" element={<LegalDocumentPage documentKey="acceptableUse" />} />
        <Route path="/communications-notice" element={<LegalDocumentPage documentKey="communications" />} />
        <Route path="/data-processing-addendum" element={<LegalDocumentPage documentKey="dpa" />} />
        <Route path="/subprocessors" element={<LegalDocumentPage documentKey="subprocessors" />} />
        <Route path="/cookie-notice" element={<LegalDocumentPage documentKey="cookies" />} />
        <Route path="/upload/:token" element={<DocumentUploadPage />} />
        <Route path="/clone/:token" element={<VoiceClonePage />} />
        <Route path="/clone" element={<VoiceClonePage />} />
        <Route path="/voice-catalog" element={<VoiceCatalogGate />} />

        {/* --- Dashboard (Sonar) --- */}
        <Route path="/locker" element={<DashboardGate locker />} />
        <Route path="/locker/report/:reportId" element={<DashboardGate report />} />
        <Route path="/demo-report" element={<DashboardGate report />} />
        <Route path="/dashboard" element={<DashboardGate />} />
        <Route path="/dashboard/*" element={<DashboardGate />} />
        <Route path="/stats" element={<ProjectIntelligenceReport publicView />} />
        <Route path="/visitors" element={<VisitorGate />} />

        {/* --- Fallback Route --- */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <CookieNotice />
      {SHOW_CUSTOMER_EXPERIENCE_FEEDBACK && location.pathname.startsWith('/dashboard') && <CustomerExperienceFeedback />}
    </>
  );
}

function App() {
  return (
    <Router>
      <AuthProvider>
        <AppContent />
      </AuthProvider>
    </Router>
  );
}

export default App;
