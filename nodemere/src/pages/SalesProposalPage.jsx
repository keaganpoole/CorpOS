import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';

// The proposal bearer stays in the fragment and is sent only in the authenticated
// POST body. Account creation uses the existing verified Nodemere signup flow.
export default function SalesProposalPage() {
  const { session, profile, isLoading, logout } = useAuth();
  const [token] = useState(() => window.location.hash.slice(1));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const valid = /^[A-Za-z0-9_-]{43}$/.test(token);
  const accountReady = Boolean(session?.access_token && profile?.onboarded);
  async function checkout() {
    if (!accountReady || !valid || busy) return;
    setBusy(true);
    setError('');
    try {
      const base = import.meta.env.VITE_API_URL || window.sonar?.apiUrl || '';
      const response = await fetch(`${base}/api/xlead/proposals/checkout`, {
        method: 'POST', headers: { Authorization: `Bearer ${session.access_token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ token }), cache: 'no-store', referrerPolicy: 'no-referrer',
      });
      const result = await response.json();
      if (!response.ok) throw new Error(response.status === 404 ? 'This proposal is unavailable. Make sure you use the account for the email the proposal was sent to.' : response.status === 409 ? 'This account already has a checkout or subscription, or the proposal expired. Contact your sales rep.' : 'Checkout is unavailable right now. Please try again later.');
      if (new URL(result.url).origin !== 'https://checkout.stripe.com') throw new Error('Could not verify the checkout address.');
      window.location.assign(result.url);
    } catch (err) { setError(err.message || 'Checkout unavailable.'); }
    finally { setBusy(false); }
  }
  return <main className="min-h-screen bg-black text-white flex items-center justify-center px-6 font-inter">
    <section className="max-w-md w-full space-y-5">
      <p className="text-sm text-gray-400">Nodemere</p>
      <h1 className="text-3xl font-semibold">Activate your proposal</h1>
      {!valid ? <p>This checkout link is unavailable. Reopen the proposal from your sales rep.</p> : isLoading ? <p>Checking your account…</p> : !accountReady ? <>
        <p className="text-gray-300">Sign in or create your Nodemere business account with the email address that received the proposal. Complete account setup first, then return to this tab.</p>
        <a href={session?.access_token ? '/onboarding' : '/auth'} target="_blank" rel="noopener noreferrer" className="inline-block rounded-xl bg-white px-5 py-3 font-medium text-black">{session?.access_token ? 'Complete account setup' : 'Sign in or create an account'}</a>
        <button type="button" onClick={() => window.location.reload()} className="block text-sm text-gray-300 underline">I’ve finished account setup</button>
      </> : <>
        <p className="text-gray-300">Continue to secure Stripe Checkout using the plan, term, price and monthly usage terms you accepted in your proposal.</p>
        <button type="button" disabled={busy} onClick={checkout} className="rounded-xl bg-white px-5 py-3 font-medium text-black disabled:opacity-50">{busy ? 'Preparing checkout…' : 'Continue to payment'}</button>
        <button type="button" onClick={() => logout()} className="block text-sm text-gray-300 underline">Use a different account</button>
      </>}
      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    </section>
  </main>;
}
