import { DemoLifecycle } from './DemoControl';
import { DemoImportEntry } from './DemoImport';
import React, { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertTriangle, ArrowRight, Check, ChevronLeft, LogOut, Trash2, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { api } from '../lib/api';

const DELETE_REASONS = [
  'I no longer need Nodemere',
  'It is too expensive',
  'I could not get it set up',
  'It is missing something I need',
  'I am switching to another product',
  'Other',
];

const normalizeBusinessName = (value) => String(value || '').trim().replace(/\s+/g, ' ').toLocaleLowerCase();

const clearResettableBrowserState = () => {
  if (typeof window === 'undefined') return;
  try {
    const preserved = (key) => {
      const normalized = String(key || '').toLowerCase();
      return normalized.startsWith('sb-') || normalized.includes('cookie') || normalized.includes('consent') || normalized.includes('visitor');
    };
    [window.localStorage, window.sessionStorage].forEach((storage) => {
      const keys = Array.from({ length: storage.length }, (_, index) => storage.key(index));
      keys.forEach((key) => { if (key && !preserved(key)) storage.removeItem(key); });
    });
  } catch {
    // Browser storage is optional and must never block a completed reset.
  }
};

const AccountDeletionModal = ({ isOpen, onClose, businessName, subscriptionStatus, onManageBilling, onComplete }) => {
  const [step, setStep] = useState(0);
  const [confirmationName, setConfirmationName] = useState('');
  const [reason, setReason] = useState('');
  const [feedback, setFeedback] = useState('');
  const [acknowledged, setAcknowledged] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [direction, setDirection] = useState(1);

  const hasActiveSubscription = ['active', 'trialing', 'past_due', 'unpaid', 'failed'].includes(String(subscriptionStatus || '').toLowerCase());
  const expectedName = businessName?.trim() || 'your business name';
  const nameMatches = Boolean(businessName) && normalizeBusinessName(confirmationName) === normalizeBusinessName(businessName);
  const canContinue = step === 0 ? nameMatches : step === 1 ? Boolean(reason) : acknowledged;

  useEffect(() => {
    if (!isOpen) return;
    setStep(0);
    setConfirmationName('');
    setReason('');
    setFeedback('');
    setAcknowledged(false);
    setSubmitting(false);
    setError('');
    setDirection(1);
  }, [isOpen]);

  useEffect(() => {
    const closeOnEscape = (event) => {
      if (event.key === 'Escape' && !submitting) onClose();
    };
    document.addEventListener('keydown', closeOnEscape);
    return () => document.removeEventListener('keydown', closeOnEscape);
  }, [onClose, submitting]);

  const submitDeletion = async () => {
    if (!canContinue || submitting) return;
    setSubmitting(true);
    setError('');
    try {
      await api.requestAccountDeletion({
        business_name: confirmationName.trim(),
        reason,
        feedback: feedback.trim() || null,
        acknowledged,
      });
      await onComplete();
    } catch (submitError) {
      setError(submitError?.message || 'Could not submit the deletion request.');
      setSubmitting(false);
    }
  };

  const advance = () => {
    if (!canContinue || submitting) return;
    if (step === 2) {
      submitDeletion();
      return;
    }
    setDirection(1);
    setStep((current) => current + 1);
  };

  const goBack = () => {
    if (step === 0 || submitting) return;
    setDirection(-1);
    setStep((current) => current - 1);
  };

  const stepContent = useMemo(() => {
    if (step === 0) {
      return (
        <div className="space-y-8">
          <div>
            <h1 className="text-3xl font-semibold tracking-[-0.04em] text-white sm:text-4xl">Before you delete</h1>
            <p className="mt-3 max-w-2xl text-sm leading-6 text-zinc-500 sm:text-base">Deleting your account cancels billing, immediately ends access, and signs you out. Your Nodemere business data remains recoverable for 30 days before deletion processing can become irreversible.</p>
          </div>
          <div className="space-y-3 rounded-2xl border border-rose-400/15 bg-rose-400/[0.05] p-5 text-sm leading-6 text-zinc-400">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" aria-hidden="true" />
              <p className="text-zinc-300">Your business profile, people, appointments, scenarios, integrations, documents, call logs, and recordings will be scheduled for deletion.</p>
            </div>
            <p className="pl-7 text-zinc-500">Used minutes and any accrued overage stay attached to the canceled billing cycle. Unused included minutes do not carry over. Billing, fraud-prevention, security, legal, consent, dispute, and backup records may be retained for longer where required.</p>
          </div>
          {hasActiveSubscription ? <div className="rounded-2xl border border-amber-300/15 bg-amber-300/[0.05] p-4 text-sm leading-6 text-amber-100/70">Your active subscription will be canceled immediately when you submit this request. Future charges will stop; cancellation does not create an automatic refund.</div> : null}
          <div>
            <label htmlFor="account-delete-business-name" className="mb-2 block text-[11px] font-bold uppercase tracking-[0.16em] text-zinc-600">Type {expectedName} to continue</label>
            <input id="account-delete-business-name" autoFocus value={confirmationName} onChange={(event) => setConfirmationName(event.target.value)} placeholder={expectedName} className="w-full rounded-2xl border border-white/[0.08] bg-white/[0.035] px-5 py-4 text-sm text-white outline-none transition placeholder:text-zinc-700 focus:border-white/[0.18]" />
          </div>
        </div>
      );
    }

    if (step === 1) {
      return (
        <div className="space-y-9">
          <div>
            <h1 className="text-3xl font-semibold tracking-[-0.04em] text-white sm:text-4xl">What made you decide to leave?</h1>
            <p className="mt-3 max-w-2xl text-sm leading-6 text-zinc-500 sm:text-base">This is optional context for the Nodemere team. Your answer does not change the deletion process.</p>
          </div>
          <div className="space-y-2.5">
            {DELETE_REASONS.map((option) => {
              const selected = reason === option;
              return <button type="button" key={option} aria-pressed={selected} onClick={() => setReason(option)} className={`flex min-h-12 w-full items-center justify-between rounded-2xl border px-5 text-left text-sm transition-all ${selected ? 'border-white bg-white text-black shadow-[0_0_18px_rgba(255,255,255,0.1)]' : 'border-white/[0.08] bg-white/[0.035] text-zinc-400 hover:border-white/[0.16] hover:bg-white/[0.055] hover:text-zinc-200'}`}><span>{option}</span><span className={`flex h-5 w-5 items-center justify-center rounded-full border ${selected ? 'border-black bg-black text-white' : 'border-zinc-700'}`}>{selected ? <Check className="h-3 w-3" /> : null}</span></button>;
            })}
          </div>
        </div>
      );
    }

    return (
      <div className="space-y-8">
        <div>
          <h1 className="text-3xl font-semibold tracking-[-0.04em] text-white sm:text-4xl">One last thing</h1>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-zinc-500 sm:text-base">If you would like, tell us anything that would have changed your mind. You can leave this blank.</p>
        </div>
        <textarea autoFocus value={feedback} onChange={(event) => setFeedback(event.target.value)} maxLength={2000} rows={6} placeholder="Share any feedback for the Nodemere team" className="min-h-44 w-full resize-none rounded-2xl border border-white/[0.08] bg-white/[0.035] px-5 py-4 text-sm leading-6 text-white outline-none transition placeholder:text-zinc-700 focus:border-white/[0.18]" />
        <label className="flex items-start gap-3 text-sm leading-6 text-zinc-400"><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} className="mt-1 h-4 w-4 accent-white" /><span>I understand that access ends immediately, this request cannot be undone after submission, and some records may be retained for legal, billing, security, or backup purposes.</span></label>
      </div>
    );
  }, [acknowledged, confirmationName, expectedName, feedback, hasActiveSubscription, onManageBilling, reason, step]);

  if (!isOpen) return null;

  return createPortal(
    <AnimatePresence>
      <div className="responsive-dialog account-deletion-dialog fixed inset-0 z-[1400] flex items-center justify-center bg-black/75 px-4 py-5 sm:px-6" onMouseDown={() => !submitting && onClose()}>
        <motion.section initial={{ opacity: 0, y: 18, scale: 0.985 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }} className="relative flex max-h-[calc(100vh-40px)] min-h-[580px] w-full max-w-[780px] flex-col overflow-hidden rounded-[34px] border border-white/[0.08] bg-[#070707] shadow-[0_28px_90px_rgba(0,0,0,0.62)]" onMouseDown={(event) => event.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby="account-delete-title">
          <button type="button" onClick={onClose} disabled={submitting} className="absolute right-5 top-5 z-20 flex h-8 w-8 items-center justify-center text-zinc-600 transition hover:text-white disabled:opacity-40" aria-label="Close account deletion"><X className="h-4 w-4" /></button>
          <div className="relative shrink-0 px-7 pt-7 sm:px-12 sm:pt-9"><div className="flex items-center justify-between gap-5"><span className="text-[13px] font-normal leading-4 text-zinc-300">Question {step + 1} of 3</span><span className="text-[12px] text-zinc-600">Account deletion</span></div><div className="mt-4 h-0.5 w-full overflow-hidden rounded-full bg-white/[0.06]"><div className="brand-gradient h-full rounded-full transition-all duration-500" style={{ width: `${((step + 1) / 3) * 100}%` }} /></div></div>
          <div className="relative min-h-0 flex-1 overflow-y-auto px-7 sm:px-12"><AnimatePresence mode="wait" initial={false} custom={direction}><motion.div key={step} custom={direction} initial={{ opacity: 0, x: direction > 0 ? 18 : -18 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: direction > 0 ? -18 : 18 }} transition={{ duration: 0.2, ease: 'easeOut' }} className="mx-auto flex w-full max-w-[580px] flex-col justify-center py-12 sm:py-16"><h2 id="account-delete-title" className="sr-only">Delete account</h2>{stepContent}{error ? <p className="mt-5 text-[11px] font-medium text-rose-300" role="alert">{error}</p> : null}</motion.div></AnimatePresence></div>
          <div className="relative flex shrink-0 items-center justify-between border-t border-white/[0.06] px-7 py-5 sm:px-12"><button type="button" onClick={step === 0 ? onClose : goBack} disabled={submitting} className="flex h-11 items-center gap-2 rounded-full px-2 text-sm font-medium text-zinc-500 transition hover:text-white disabled:pointer-events-none disabled:opacity-40">{step > 0 ? <ChevronLeft className="h-4 w-4" /> : null}{step === 0 ? 'Cancel' : 'Back'}</button><button type="button" onClick={advance} disabled={!canContinue || submitting} className={`flex h-11 min-w-[150px] items-center justify-center gap-2 rounded-full px-7 text-sm font-bold transition disabled:cursor-not-allowed disabled:opacity-40 ${step === 2 ? 'bg-rose-300 text-black hover:bg-rose-200' : 'bg-white text-black hover:bg-zinc-200'}`}>{submitting ? 'Submitting…' : step === 2 ? 'Delete account' : 'Continue'}{!submitting && <ArrowRight className="h-4 w-4" />}</button></div>
        </motion.section>
      </div>
    </AnimatePresence>,
    document.body,
  );
};

const AccountResetModal = ({ isOpen, onClose, onComplete }) => {
  const [confirmation, setConfirmation] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [emailSent, setEmailSent] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!isOpen) return;
    setConfirmation('');
    setSubmitting(false);
    setEmailSent(false);
    setError('');
  }, [isOpen]);

  const submit = async () => {
    if (confirmation.trim() !== 'RESET ACCOUNT' || submitting) return;
    setSubmitting(true);
    setError('');
    try {
      const result = await api.resetAccount(confirmation.trim());
      if (result?.email_sent) {
        setEmailSent(true);
        setSubmitting(false);
      } else if (result?.reset) {
        await onComplete();
      } else {
        throw new Error('The reset could not be completed. Nothing was changed.');
      }
    } catch (resetError) {
      setError(resetError?.message || 'Could not reset the account. Nothing was changed.');
      setSubmitting(false);
    }
  };

  if (!isOpen) return null;
  return createPortal(
    <div className="fixed inset-0 z-[1400] flex items-center justify-center bg-black/75 px-4 py-5 backdrop-blur-xl" onMouseDown={() => !submitting && onClose()}>
      <section className="relative w-full max-w-[620px] overflow-hidden rounded-[30px] border border-white/[0.08] bg-[#070707]/95 shadow-[0_28px_90px_rgba(0,0,0,0.62)]" onMouseDown={(event) => event.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby="account-reset-title">
        <div className="brand-gradient h-1 w-full" />
        <button type="button" onClick={onClose} disabled={submitting} className="absolute right-5 top-5 z-20 flex h-8 w-8 items-center justify-center text-zinc-600 transition hover:text-white disabled:opacity-40" aria-label="Close account reset"><X className="h-4 w-4" /></button>
        <div className="space-y-6 p-7 sm:p-9">
          <div><h2 id="account-reset-title" className="text-2xl font-semibold tracking-[-0.03em] text-white">Reset your account</h2><p className="mt-3 text-sm leading-6 text-zinc-500">This clears your Nodemere workspace so you can start onboarding again. Your login and billing history stay unchanged.</p></div>
          <div className="space-y-2 rounded-2xl border border-rose-400/15 bg-rose-400/[0.04] p-4 text-sm leading-6 text-zinc-300"><p>Operational data, team access, integrations, receptionist setup, call records, and purchased-number records will be removed.</p><p className="text-zinc-500">Billing, subscription, invoices, payments, security history, and legal records are preserved.</p></div>
          <div><label htmlFor="account-reset-confirmation" className="mb-2 block text-[11px] font-bold uppercase tracking-[0.16em] text-zinc-600">Type RESET ACCOUNT to continue</label><input id="account-reset-confirmation" autoFocus value={confirmation} onChange={(event) => setConfirmation(event.target.value)} className="w-full rounded-2xl border border-white/[0.08] bg-white/[0.035] px-5 py-4 text-sm text-white outline-none focus:border-white/[0.18]" /></div>
          {emailSent ? <p className="text-sm leading-6 text-zinc-300" role="status">Check your email for a one-time reset link. It expires in 20 minutes.</p> : null}
          {error ? <p className="text-[11px] font-medium text-rose-300" role="alert">{error}</p> : null}
          <div className="flex items-center justify-end gap-3 border-t border-white/[0.06] pt-5"><button type="button" onClick={onClose} disabled={submitting} className="flex h-11 items-center rounded-full px-5 text-sm font-medium text-zinc-500 transition hover:text-white">Cancel</button><button type="button" onClick={submit} disabled={confirmation.trim() !== 'RESET ACCOUNT' || submitting || emailSent} className="flex h-11 items-center justify-center rounded-full bg-white px-6 text-sm font-bold text-black transition hover:bg-zinc-200 disabled:cursor-not-allowed disabled:opacity-40">{submitting ? 'Resetting…' : emailSent ? 'Email sent' : 'Reset account'}</button></div>
        </div>
      </section>
    </div>,
    document.body,
  );
};

const AccountLifecycleSection = ({ businessName, profile, onManageBilling, allowBusinessDeletion = true }) => {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [error, setError] = useState('');

  const handleLogout = async () => {
    setLoggingOut(true);
    setError('');
    try {
      await logout();
      navigate('/auth', { replace: true });
    } catch (logoutError) {
      setError(logoutError?.message || 'Could not log out.');
      setLoggingOut(false);
    }
  };

  const handleDeletionComplete = async () => {
    await logout();
    navigate('/auth', { replace: true });
  };

  const handleResetComplete = async () => {
    setResetModalOpen(false);
    clearResettableBrowserState();
    window.location.assign('/onboarding');
  };

  return (
    <div className="settings-account-section space-y-4">
      <div className="settings-compact-card rounded-[24px] border border-white/[0.05] bg-zinc-950/40 p-5"><div className="settings-compact-header flex items-start justify-between gap-5"><div className="min-w-0"><div className="flex items-center gap-2"><LogOut size={15} className="settings-icon" /><h4 className="text-[13px] font-semibold text-zinc-100">Session</h4></div><p className="mt-2 max-w-2xl text-[12px] leading-5 text-zinc-500">Log out of Nodemere on this device. Your account and business data stay unchanged.</p></div><button type="button" onClick={handleLogout} disabled={loggingOut} className="settings-neutral-button inline-flex shrink-0 items-center rounded-xl px-4 py-2 text-[10px] font-black uppercase tracking-widest transition-all active:scale-95 disabled:cursor-wait disabled:opacity-50">{loggingOut ? 'Logging out' : 'Log out'}</button></div></div>
      <DemoLifecycle>
        {allowBusinessDeletion && <DemoImportEntry />}
        <div className="settings-compact-card rounded-[24px] border border-rose-400/15 bg-rose-400/[0.03] p-5"><div className="settings-compact-header flex items-start justify-between gap-5"><div className="min-w-0"><div className="flex items-center gap-2"><AlertTriangle size={15} className="text-rose-300" /><h4 className="text-[13px] font-semibold text-zinc-100">Reset workspace</h4></div><p className="mt-2 max-w-2xl text-[12px] leading-5 text-zinc-500">Remove operational data and return to onboarding. Your login and billing information are preserved.</p></div><button type="button" onClick={() => setResetModalOpen(true)} className="shrink-0 rounded-xl border border-rose-300/20 px-4 py-2 text-[10px] font-black uppercase tracking-widest text-rose-200 transition hover:bg-rose-300/10 active:scale-95">Reset workspace</button></div></div>
        {allowBusinessDeletion && <><div className="settings-compact-card rounded-[24px] border border-rose-400/15 bg-rose-400/[0.03] p-5"><div className="settings-compact-header flex items-start justify-between gap-5"><div className="min-w-0"><div className="flex items-center gap-2"><Trash2 size={15} className="text-rose-300" /><h4 className="text-[13px] font-semibold text-zinc-100">Delete account</h4></div><p className="mt-2 max-w-2xl text-[12px] leading-5 text-zinc-500">Cancel billing, end access, and submit your business data for deletion. You can restore the account during the 30-day recovery window.</p></div><button type="button" onClick={() => { setError(''); setDeleteModalOpen(true); }} className="shrink-0 rounded-xl border border-rose-300/20 px-4 py-2 text-[10px] font-black uppercase tracking-widest text-rose-200 transition hover:bg-rose-300/10 active:scale-95">Delete account</button></div><div className="mt-5 grid gap-3 sm:grid-cols-3">{[['Access', 'Ends immediately'], ['Billing', 'Canceled immediately'], ['Recovery', '30-day restore window']].map(([label, value]) => <div key={label} className="rounded-2xl border border-white/[0.04] bg-black/20 p-4"><p className="text-[8px] font-black uppercase tracking-widest text-zinc-700">{label}</p><p className="mt-2 text-[12px] leading-5 text-zinc-300">{value}</p></div>)}</div>{error ? <p className="mt-4 text-[11px] font-medium text-rose-300" role="alert">{error}</p> : null}{profile?.account_status === 'pending_deletion' ? <p className="mt-4 text-[11px] font-medium text-amber-200/80">A deletion request is already pending for this account.</p> : null}</div><AccountDeletionModal isOpen={deleteModalOpen} onClose={() => setDeleteModalOpen(false)} businessName={businessName} subscriptionStatus={profile?.subscription_status} onManageBilling={() => { setDeleteModalOpen(false); onManageBilling(); }} onComplete={handleDeletionComplete} /></>}
        <AccountResetModal isOpen={resetModalOpen} onClose={() => setResetModalOpen(false)} onComplete={handleResetComplete} />
      </DemoLifecycle>
    </div>
  );
};

export default AccountLifecycleSection;
