import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, CircleDollarSign, Link2, Mail, UserRoundPlus } from 'lucide-react'
import { auth, partnerApi, partnerSignup } from './api'
import { Brand, Button, ErrorMessage, Modal, usePartnerData } from './ui'
import CirclePreloader from '../sonar/components/CirclePreloader'
import Dashboard, { PartnerWelcomePreview } from './Dashboard'
import Admin from './Admin'
import '../index.css'
import '../styles/HomePage.css'
import '../styles/PasswordsPage.css'
import './partners.css'

const home = window.location.pathname
const previewWelcome = import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview') === 'welcome'
const NODEMERE_AUTH_LOGO = 'https://grpgmhhtmfiwukncucaq.supabase.co/storage/v1/object/public/assets/logo_v3_transparent.png'
const authInputClasses = 'w-full rounded-full border bg-[#1c1c1c] py-3 pl-6 pr-5 text-white placeholder:text-[15px] transition-colors max-sm:py-2.5 max-sm:pl-5 max-sm:pr-4 max-sm:text-base'
const callback = view => `${window.location.origin}${home}?view=${view}`
const views = {
  join: ['Join Nodemere Partners', 'Create a free account to get your referral link.', 'Create account'],
  login: ['Log in', 'Open your Nodemere Partners dashboard.', 'Log in'],
  forgot: ['Reset your password', 'We’ll email you a secure reset link.', 'Send reset link'],
  recover: ['Choose a new password', 'Use at least eight characters.', 'Update password'],
  verify: ['Check your email', 'Open the verification link to activate your partner account.', 'Resend verification email'],
}

function Terms({ close }) {
  return <Modal title="Program terms" onClose={close}>
    <div className="partner-terms">
      <p className="partner-terms-effective"><strong>Nodemere Partners Program Terms</strong><br />Effective date: December 7, 2026</p>
      <p>These Nodemere Partners Program Terms (the <strong>Terms</strong>) govern participation in the Nodemere Partners referral program (the <strong>Program</strong>). The Program is operated by Nodemere LLC, a Maine limited liability company (<strong>Nodemere</strong>, <strong>we</strong>, <strong>us</strong>, or <strong>our</strong>). By creating a partner account or participating in the Program, you (<strong>Partner</strong>, <strong>you</strong>, or <strong>your</strong>) agree to these Terms.</p>
      <p>These Terms apply only to the Program. They are separate from Nodemere’s general Terms of Service and do not amend them.</p>

      <h3>1. Eligibility and enrollment</h3>
      <p>You must be at least 18 years old and reside in the United States to participate. Individuals may join for themselves, and an authorized representative may enroll on behalf of a business. You must provide accurate account and contact information and keep it current.</p>
      <p>Enrollment is free. Creating an account does not guarantee that a referral will qualify for a reward. We may decline or end participation as described in these Terms.</p>

      <h3>2. Referral links and attribution</h3>
      <p>After enrollment, we provide you with a referral link. A business must use that link and complete the applicable registration steps for you to receive referral credit.</p>
      <p>We attribute a referral to the first eligible partner link clicked by the business. The business must register within 180 days after that click. Referral attribution may be affected if a person changes or clears browser data, uses another device, or otherwise prevents the referral from being recorded.</p>
      <p>Referrals do not qualify if they are for your own business, an existing or former Nodemere customer, or a business already in Nodemere’s sales pipeline when the referral is made. You may not refer yourself or create duplicate or misleading accounts to obtain a reward.</p>

      <h3>3. Qualifying referrals and rewards</h3>
      <p>A referred business qualifies when it registers within the 180-day referral window and completes at least 30 paid days on an eligible Nodemere plan. The reward is $100 for Essentials and $200 for Pro or Ultra, based on the plan the business is paying for when it completes its 30th paid day.</p>
      <p>Only service days covered by payment that is successfully received and not refunded count toward the 30 paid days. Unpaid service days do not count. A cancellation stops future days from counting. A refund or chargeback removes the affected paid days. A referral may still qualify if it reaches 30 eligible paid days within the 180-day window.</p>
      <p>Each qualifying business earns one reward of <strong>$100 for Essentials</strong> or <strong>$200 for Pro or Ultra</strong>, based on the plan the business is paying for when it completes its 30th paid day. Rewards are subject to verification and manual review. A referral dashboard status or estimated reward does not guarantee payment.</p>
      <p>We may place a reward on hold while we review its eligibility or investigate suspected fraud, duplicate activity, a billing reversal, or a violation of these Terms. We will notify you of a rejection and the reason. You may appeal a rejected reward within 30 days by contacting <a href="mailto:support@nodemere.ai">support@nodemere.ai</a>.</p>

      <h3>4. Payout details and payment</h3>
      <p>We currently offer partner payouts through Cash App and Venmo. You must save a valid payout method and handle in your account settings to access your referral link and receive a payout. You are responsible for entering accurate payout details.</p>
      <p>You may update your payout method or handle in your account settings. If you change payout details after a reward has been approved, we will hold payment until we verify the updated details. We may contact you through the email address on your partner account to resolve a payout issue.</p>
      <p>We record a reward as paid after the payment is sent. If payment fails or the payout details are incorrect, contact <a href="mailto:support@nodemere.ai">support@nodemere.ai</a>.</p>

      <h3>5. Promotion rules</h3>
      <p>You may share your referral link through lawful, honest communications. You must not:</p>
      <ul>
        <li>Make false, misleading, or unauthorized claims about Nodemere, its services, or the Program.</li>
        <li>Send spam or unsolicited messages, or violate applicable marketing, privacy, or communications laws.</li>
        <li>Misrepresent your relationship with Nodemere or imply that you are our employee, agent, or authorized representative.</li>
        <li>Use the Program to create fraudulent, duplicate, or self-referred activity.</li>
        <li>Interfere with referral tracking, another partner’s referrals, or the integrity of the Program.</li>
      </ul>
      <p>You are responsible for the content and manner of your promotions. If applicable law requires you to disclose that you may receive a reward for referrals, you must make that disclosure clearly.</p>

      <h3>6. Account changes and ending participation</h3>
      <p>You may delete your partner account in Account Settings or request help closing it by contacting <a href="mailto:support@nodemere.ai">support@nodemere.ai</a>.</p>
      <p>If you close your account, referrals that have not yet met the qualifying requirements will not earn a reward. Rewards earned before account closure remain eligible for payment, subject to verification and these Terms.</p>
      <p>We may suspend or end your participation if you violate these Terms, engage in suspected fraud, or otherwise misuse the Program. We may hold or reverse a reward connected to ineligible or fraudulent activity. We will provide notice and a reason when we reject or reverse a reward, subject to applicable law and the need to protect an investigation.</p>

      <h3>7. Program changes</h3>
      <p>We may update, suspend, or end the Program. We will provide notice of material changes through the partner portal or the email address on your account. Material changes require you to accept the updated Terms before continuing to participate.</p>
      <p>Changes to the Program do not remove a reward that you earned under the Terms in effect when the referral met the qualifying requirements, subject to verification and the provisions covering fraud, reversals, and violations.</p>

      <h3>8. Relationship with Nodemere</h3>
      <p>You participate as an independent participant. These Terms do not create an employment, agency, partnership, franchise, or joint venture relationship between you and Nodemere. You may not make commitments on Nodemere’s behalf.</p>

      <h3>9. Disclaimers and limitation</h3>
      <p>The Program and referral tracking are provided as available. To the extent permitted by law, Nodemere does not guarantee uninterrupted operation of the Program or referral tracking.</p>
      <p>To the extent permitted by law, Nodemere will not be liable for indirect, incidental, special, consequential, or punitive damages arising from the Program. Nothing in these Terms limits liability that cannot legally be limited.</p>

      <h3>10. Governing law</h3>
      <p>These Terms are governed by the laws of the State of Maine, without regard to conflict-of-law principles.</p>

      <h3>11. Changes to these Terms</h3>
      <p>We may revise these Terms. We will post the current version in the partner portal and update its effective date. For material changes, we will ask you to accept the revised Terms before you continue participating. If you do not accept them, you must stop participating in the Program.</p>

      <h3>12. General provisions</h3>
      <p>If a provision of these Terms is found unenforceable, the remaining provisions remain in effect. Our failure to enforce a provision is not a waiver of our right to enforce it later. These Terms and any Program notices they incorporate are the agreement between you and Nodemere about the Program.</p>

      <h3>13. Contact</h3>
      <p>Questions, appeals, and account closure requests may be sent to <a href="mailto:support@nodemere.ai">support@nodemere.ai</a>.</p>
    </div>
  </Modal>
}

function Landing({ navigate, showTerms }) {
  return <div className="partner-public">
    <header className="partner-header"><Brand home={home} /><Button onClick={() => navigate('login')}>Log in</Button></header>
    <main className="partner-public-main">
      <section className="partner-public-hero">
        <div>
          <h1>Earn up to <span className="brand-gradient-text">$200</span> for every business you refer.</h1>
          <p>Refer businesses to Nodemere and earn up to $200 for each qualifying referral.</p>
          <div className="partner-actions"><Button primary onClick={() => navigate('join')}>Join now <ArrowRight size={17} /></Button><button className="partner-text-button" onClick={showTerms}>Program terms</button></div>
        </div>
        <aside className="partner-public-reward" aria-label="Reward per qualifying business">
          <CircleDollarSign size={26} strokeWidth={1.55} aria-hidden />
          <strong>Up to $200</strong><span>per qualifying business</span>
          <div className="brand-gradient" />
        </aside>
      </section>
      <section className="partner-how" aria-label="How the referral program works">
        <How icon={UserRoundPlus} title="Join for free">Verify your email and get a unique referral link.</How>
        <How icon={Link2} title="Share your link">Start earning by sharing your unique referral link with local businesses.</How>
        <How icon={CircleDollarSign} title="Earn your reward">Get $100 for Essentials or $200 for Pro or Ultra when a business completes 30 paid days within 180 days of the first click.</How>
      </section>
    </main>
  </div>
}

function How({ icon: Icon, title, children }) {
  return <article><Icon size={20} strokeWidth={1.65} aria-hidden /><h2>{title}</h2><p>{children}</p></article>
}

function AuthForm({ view, navigate, email, setEmail, session, linkError }) {
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [phone, setPhone] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [title, description, submit] = views[view]
  const joining = view === 'join'
  const hideEmail = view === 'recover' || (view === 'verify' && email)
  const hidePassword = view === 'forgot' || view === 'verify'
  const invalidRecovery = view === 'recover' && !session

  async function handleSubmit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      let result
      const address = email.trim()
      if (view === 'join') {
        if (!name.trim()) throw new Error('Enter your full name.')
        if (password !== passwordConfirmation) throw new Error('Passwords don’t match.')
        await partnerSignup({ email: address, password, fullName: name.trim(), phone: phone.trim() })
        result = {}
      } else if (view === 'login') {
        result = await auth.signInWithPassword({ email: address, password })
      } else if (view === 'forgot') {
        result = await auth.resetPasswordForEmail(address, { redirectTo: callback('recover') })
      } else if (view === 'recover') {
        result = await auth.updateUser({ password })
      } else {
        result = await auth.resend({ email: address, type: 'signup', options: { emailRedirectTo: callback('login') } })
      }
      if (result.error) {
        if (view === 'login' && result.error.code === 'email_not_confirmed') {
          navigate('verify')
          return
        }
        throw result.error
      }
      if (view === 'join') navigate('verify')
      if (view === 'recover') navigate('login')
      if (view === 'forgot') setMessage('If there’s a partner account for that email, a reset link is on its way.')
      if (view === 'verify') setMessage('If your address needs verification, a new link is on its way.')
    } catch (reason) {
      setError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  if (view === 'login' || joining) return <main className="partner-login min-h-[100dvh] bg-black text-gray-300 flex items-center justify-center px-6 py-4 max-sm:px-5 max-sm:py-6 font-inter antialiased">
    <div className="mx-auto w-full max-w-sm">
      <div className="flex flex-col items-center text-center">
        <a href={home} className="mb-4 flex h-24 items-center justify-center max-sm:mb-2 max-sm:h-16" aria-label="Nodemere Partners home">
          <img src={NODEMERE_AUTH_LOGO} alt="Nodemere logo" className="h-28 w-auto object-contain max-sm:h-20" />
        </a>
        <h1 className="mb-10 text-2xl font-medium text-[color:var(--color-white)] max-sm:mb-6 max-sm:text-xl">Nodemere <span className="text-[#999]">Partners</span></h1>
      </div>
      {auth ? <form onSubmit={handleSubmit} aria-label={joining ? 'Partners sign up' : 'Partners log in'} className="space-y-5 max-sm:space-y-3.5">
        <div className={`space-y-5 max-sm:space-y-3.5${joining ? ' partner-signup-fields' : ''}`}>
          {joining && <>
            <input name="name" value={name} onChange={e => setName(e.target.value)} aria-label="Full name"
              placeholder="Full name" autoComplete="name" maxLength={120} className={authInputClasses} required disabled={busy} />
            <input name="phone" type="tel" value={phone} onChange={e => setPhone(e.target.value)} aria-label="Phone number"
              placeholder="Phone number" autoComplete="tel" maxLength={32} className={authInputClasses} required disabled={busy} />
          </>}
          <input name="email" type="email" value={email} onChange={e => setEmail(e.target.value)}
            aria-label="Email address" placeholder="Email address" autoComplete="email" className={authInputClasses} required disabled={busy} />
          <input name="password" type="password" value={password} onChange={e => setPassword(e.target.value)}
            aria-label="Password" placeholder="Password" autoComplete={joining ? 'new-password' : 'current-password'}
            minLength={joining ? 8 : undefined} className={authInputClasses} required disabled={busy} />
          {joining && <input name="confirmPassword" type="password" value={passwordConfirmation}
            onChange={e => setPasswordConfirmation(e.target.value)} aria-label="Re-enter password"
            placeholder="Re-enter password" autoComplete="new-password" className={authInputClasses} required disabled={busy} />}
        </div>
        <button type="submit" className="dashboard-gradient-button w-full rounded-full py-3 text-sm font-semibold max-sm:min-h-11 max-sm:py-2.5" disabled={busy}>
          {busy ? 'Please wait…' : joining ? submit : 'Log In'}
        </button>
      </form> : <p className="partner-error text-center" role="alert">Partner sign-in is temporarily unavailable.</p>}
      {(error || linkError) && <p className="partner-login-error text-center text-xs text-red-400" role="alert">{error || linkError}</p>}
      <div className="partner-login-footer mt-10 text-center text-xs max-sm:mt-6">
        <p className="text-gray-500">{joining ? 'Already have a partner account?' : 'Don’t have a partner account?'}{' '}
          <button type="button" onClick={() => navigate(joining ? 'login' : 'join')} disabled={busy} className="font-semibold text-white hover:underline">
            {joining ? 'Log in' : 'Sign up'}
          </button>
        </p>
        {!joining && <p className="mt-4 max-sm:mt-3">
          <button type="button" onClick={() => navigate('forgot')} disabled={busy} className="font-semibold text-white hover:underline">Forgot password?</button>
        </p>}
      </div>
    </div>
  </main>

  return <div className="partner-public">
    <header className="partner-header"><Brand home={home} /></header>
    <main className="partner-auth">
      {view === 'verify' && <Mail size={27} strokeWidth={1.5} aria-hidden />}
      <h1>{title}</h1>
      <p>{view === 'verify' && email ? `Open the verification link sent to ${email} to activate your account.` : description}</p>
      <ErrorMessage>{error || linkError || (invalidRecovery ? 'This reset link has expired. Request a new link.' : '')}</ErrorMessage>
      {!auth ? <p className="partner-error" role="alert">Partner sign-in is temporarily unavailable.</p> : !invalidRecovery && <form onSubmit={handleSubmit} className="partner-auth-form">
        {!hideEmail && <label>Email address<input type="email" value={email} onChange={e => setEmail(e.target.value)} required autoComplete="email" /></label>}
        {!hidePassword && <label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} required minLength={8} autoComplete="new-password" /></label>}
        <Button primary type="submit" disabled={busy}>{busy ? 'Please wait…' : submit}</Button>
        {message && <p role="status">{message}</p>}
      </form>}
      <div className="partner-auth-links">
        <button type="button" className="partner-text-button" onClick={() => navigate(invalidRecovery ? 'forgot' : 'login')}>{invalidRecovery ? 'Request a new link' : 'Back to log in'}</button>
      </div>
    </main>
  </div>
}

function SignedIn({ signOut }) {
  const [revision, setRevision] = useState(0)
  const account = usePartnerData(signal => partnerApi('/account', { signal }), [revision])
  if (account.loading) return <main className="partner-loading-screen"><CirclePreloader size={22} /></main>
  if (account.error) return <main className="partner-auth">
    <h1>Partner dashboard unavailable</h1><ErrorMessage>{account.error}</ErrorMessage>
    <div className="partner-actions"><Button primary onClick={() => setRevision(r => r + 1)}>Try again</Button><Button onClick={signOut}>Log out</Button></div>
  </main>
  const user = account.data
  if (new URLSearchParams(window.location.search).get('view') === 'admin' && user.is_admin) {
    return <Admin home={home} signOut={signOut} />
  }
  return <Dashboard user={user} home={home} signOut={signOut} />
}

function App() {
  const [view, setView] = useState(() => new URLSearchParams(window.location.search).get('view') || '')
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(Boolean(auth))
  const [email, setEmail] = useState('')
  const [terms, setTerms] = useState(false)
  const [linkError, setLinkError] = useState(() => {
    const params = new URLSearchParams(window.location.hash.slice(1))
    return params.has('error') ? 'This email link is invalid or expired. Request a fresh link.' : ''
  })
  function navigate(nextView) {
    setView(nextView)
    setLinkError('')
    window.history.replaceState(null, '', callback(nextView))
  }

  useEffect(() => {
    if (!auth || previewWelcome) return
    const { data: { subscription } } = auth.onAuthStateChange((event, next) => {
      setSession(next)
      if (event === 'PASSWORD_RECOVERY') setView('recover')
      setLoading(false)
    })
    return () => subscription.unsubscribe()
  }, [])

  async function signOut({ accountDeleted = false } = {}) {
    if (accountDeleted) {
      setSession(null)
      navigate('login')
    }
    await auth.signOut({ scope: 'local' })
    navigate('login')
  }

  if (previewWelcome) return <PartnerWelcomePreview home={home} />
  if (loading) return <main className="partner-loading-screen"><CirclePreloader size={22} /></main>
  if (session && view !== 'recover') return <SignedIn key={session.user.id} signOut={signOut} />
  if (Object.hasOwn(views, view)) {
    return <AuthForm key={view} {...{ view, navigate, email, setEmail, session, linkError }} />
  }
  return <><Landing navigate={navigate} showTerms={() => setTerms(true)} />{terms && <Terms close={() => setTerms(false)} />}</>
}

createRoot(document.getElementById('partner-root')).render(<App />)
