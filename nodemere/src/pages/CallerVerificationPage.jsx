import React, { useEffect, useState } from 'react';
import { Check, CircleAlert, LoaderCircle, ShieldCheck } from 'lucide-react';
import ModalSpectrumLine from '../components/ModalSpectrumLine';
import './DocumentUploadPage.css';

const API_BASE = import.meta.env.VITE_API_URL || '';

export default function CallerVerificationPage() {
  const [token] = useState(() => window.location.hash.slice(1));
  const [status, setStatus] = useState('loading');
  const [busy, setBusy] = useState(false);
  const request = async (action) => {
    if (!/^[A-Za-z0-9_-]{32,128}$/.test(token)) return 'unavailable';
    const result = await fetch(`${API_BASE}/api/verification/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
    });
    if (!result.ok) throw new Error('Verification unavailable');
    return (await result.json()).status;
  };
  useEffect(() => {
    let mounted = true;
    request('status').then(result => { if (mounted) setStatus(result); })
      .catch(() => { if (mounted) setStatus('error'); });
    return () => { mounted = false; };
  }, [token]);
  const confirm = async () => {
    setBusy(true);
    try { setStatus(await request(status === 'pending_delivery' || status === 'error' ? 'status' : 'complete')); }
    catch { setStatus('error'); }
    finally { setBusy(false); }
  };
  const ready = status === 'pending';
  const completed = status === 'verified';
  const loading = status === 'loading';
  const retry = status === 'pending_delivery' || status === 'error';
  return (
    <main className="document-upload-page">
      <section className={`document-upload-panel ${completed ? 'document-upload-panel-success' : ''}`} aria-live="polite">
        <div className="document-upload-brand">Powered by Nodemere</div>
        <ModalSpectrumLine variant={completed ? 'success' : 'general'} />
        <div className={`document-upload-icon ${completed ? 'document-upload-icon-success' : 'document-upload-icon-neutral'}`}>
          {loading ? <LoaderCircle className="document-upload-spinner" size={38} /> : completed ? <Check size={64} /> : ready ? <ShieldCheck size={38} /> : <CircleAlert size={38} />}
        </div>
        <h1>{loading ? 'Checking your link' : completed ? 'You’re verified!' : ready ? 'Verify your identity' : 'Verification unavailable'}</h1>
        <p className="document-upload-message">
          {loading ? 'One moment, please.' : completed ? 'Return to your call and let the receptionist know you’re done.' : ready
            ? 'Only confirm if you requested verification while speaking to your receptionist. This verifies your email for that call.'
            : retry ? 'Your link is not ready or could not be checked. Try again in a moment.' : 'This link is invalid or has expired. Ask the receptionist for help.'}
        </p>
        {(ready || retry) && <button className="document-upload-button" disabled={busy} type="button" onClick={confirm}>
          {busy ? <LoaderCircle className="document-upload-spinner" size={18} /> : null}
          {ready ? 'Confirm verification' : 'Try again'}
        </button>}
        {!completed && <p className="document-upload-footnote">This link expires after 10 minutes. If you did not request it, close this page.</p>}
      </section>
    </main>
  );
}
