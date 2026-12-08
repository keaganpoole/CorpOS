import React, { useCallback, useEffect, useId, useRef, useState } from 'react'
import { Check, ChevronRight, Copy, Info, Link2, MousePointer2, Share2, UserRound } from 'lucide-react'
import { curveMonotoneX, line } from 'd3'
import { SiCashapp, SiVenmo } from 'react-icons/si'
import CirclePreloader from '../sonar/components/CirclePreloader'
import { DashboardWelcomeModal } from '../components/modals/PlanChangePopupModal'
import { auth, partnerApi } from './api'
import { Brand, Button, displayDate, ErrorMessage, Modal, money, Pager, Select, Status, StatusFilter, usePartnerData } from './ui'

function CardInfo({ label, description }) {
  const tooltipId = useId()
  const info = useRef(null)
  const [help, setHelp] = useState(null)
  const isOpen = help !== null

  useEffect(() => {
    if (!isOpen) return
    function closeOnEscape(event) {
      if (event.key === 'Escape') setHelp(null)
    }
    function closeOutside(event) {
      if (!info.current?.contains(event.target)) setHelp(null)
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [isOpen])

  return <span ref={info} className="partner-card-info" onPointerLeave={() => setHelp(current => current === 'hover' ? null : current)}>
    <button type="button" className="partner-card-info-button" aria-label={`About ${label}`}
      aria-describedby={tooltipId} aria-expanded={isOpen}
      onPointerEnter={event => { if (event.pointerType === 'mouse') setHelp(current => current ?? 'hover') }}
      onFocus={event => { if (event.currentTarget.matches(':focus-visible')) setHelp('focus') }}
      onBlur={() => setHelp(null)}
      onClick={() => setHelp(current => current === 'pinned' ? null : 'pinned')}>
      <Info size={11} aria-hidden="true" />
    </button>
    <span className="partner-card-tooltip" id={tooltipId} role="tooltip" hidden={!isOpen}>{description}</span>
  </span>
}

function EarningsCard({ label, value, hint, description }) {
  return <div>
    <dt className="partner-card-heading"><span className="partner-card-label"><span>{label}</span><CardInfo label={label} description={description} /></span></dt>
    <dd>{value}{hint && <small>{hint}</small>}</dd>
  </div>
}

export function Totals({ cards }) {
  return <section className="partner-stats" aria-label="Summary">
    {cards.map(({ title, value, detail, icon: Icon, description, highlightAmount }) => <article className="partner-card partner-stat" key={title}>
      <div className="partner-card-heading">
        {description
          ? <span className="partner-card-label"><span>{title}</span><CardInfo label={title} description={description} /></span>
          : <span>{title}</span>}
        {Icon && <Icon size={16} strokeWidth={1.7} aria-hidden />}
      </div>
      <strong className={highlightAmount ? 'partner-earned-amount' : undefined}>{value}</strong>
      {detail && <small>{detail}</small>}
    </article>)}
  </section>
}

export function ReferralList({ rows, admin, inspect }) {
  if (!rows.length) return <p className="partner-empty">No referrals in this view yet.</p>
  return <table className="partner-table">
    <thead><tr>
      <th scope="col">Business</th><th scope="col">Subscription</th><th scope="col">Referral status</th>
      <th scope="col">Qualification</th><th scope="col">Reward</th>{admin && <th scope="col"><span className="sr-only">Review</span></th>}
    </tr></thead>
    <tbody>{rows.map(row => <tr key={row.referral_id}>
      <td><strong>{row.business_name}</strong><small>{admin ? row.partner_name : `Registered ${displayDate(row.registered_at)}`}</small></td>
      <td><span className="partner-cell-label">Subscription</span>{row.plan}
        {row.subscription_status && <small>{row.subscription_status.replaceAll('_', ' ')}</small>}</td>
      <td><span className="partner-cell-label">Status</span><Status value={row.status} />
        {row.review_flag && <small>{row.review_flag}</small>}
        {row.competing_attribution && <small>Competing attribution</small>}</td>
      <td><span className="partner-cell-label">Qualification</span>
        {row.qualified_at ? `Qualified ${displayDate(row.qualified_at)}` : `${Math.min(30, Math.floor(row.paid_seconds / 86400))} / 30 paid days`}
        {!row.qualified_at && <small>Deadline {displayDate(row.expires_at)}</small>}</td>
      <td><span className="partner-cell-label">Reward</span>
        {['expired', 'rejected'].includes(row.status) ? '—' : money(row.amount_cents)}
        {row.paid_on && <small>Paid {displayDate(row.paid_on)}</small>}</td>
      {admin && <td><Button onClick={() => inspect(row)}>Review<span className="sr-only"> {row.business_name}</span></Button></td>}
    </tr>)}</tbody>
  </table>
}

const CASH_APP_GREEN = '#26e680'
const payoutOptions = [
  { name: 'Cash App', Logo: SiCashapp, brand: CASH_APP_GREEN, selectedBrand: '#087738', field: 'Cash App cashtag', placeholder: '$username' },
  { name: 'Venmo', Logo: SiVenmo, brand: '#58a9f0', selectedBrand: '#0967aa', field: 'Venmo username', placeholder: '@username' },
]

const REFERRAL_NAME_REJECTED = 'Please choose another referral name.'

function ReferralLinkForm({ account, onSaved, onCancel, onRejected, activated, editing = false, preview = false }) {
  const nameId = useId()
  const helpId = useId()
  const checkGradientId = useId()
  const [draftSlug, setSlug] = useState(account.referral_slug ?? (preview ? 'alex' : null))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const prefix = account.referral_url.slice(0, account.referral_url.lastIndexOf('/') + 1)
  const slug = draftSlug ?? ''
  const normalizedSlug = slug.trim().toLowerCase().replace(/\s+/g, '-')
  const currentSlug = account.referral_slug ?? account.referral_url.slice(prefix.length)
  const saveDisabled = activated || busy || !normalizedSlug || (editing && normalizedSlug === currentSlug)
  const hasReferralSlug = Boolean(account.referral_slug)
  const canEditReferralSlug = account.referral_link_editable !== false

  useEffect(() => {
    if (editing || preview || hasReferralSlug || !canEditReferralSlug) return
    const controller = new AbortController()
    partnerApi('/referral-link/suggestion', { signal: controller.signal })
      .then(({ slug: suggestion }) => {
        if (!controller.signal.aborted && suggestion) setSlug(current => current ?? suggestion)
      })
      .catch(() => {
        // The partner can still type a name or keep their assigned link.
      })
    return () => controller.abort()
  }, [editing, preview, hasReferralSlug, canEditReferralSlug])

  useEffect(() => {
    if (!activated) return
    const closeTimer = window.setTimeout(onCancel, 2000)
    return () => window.clearTimeout(closeTimer)
  }, [activated, onCancel])

  async function save(event) {
    event.preventDefault()
    if (saveDisabled) return
    if (preview) {
      setSlug(normalizedSlug)
      onSaved(account)
      return
    }
    setBusy(true)
    setError('')
    try {
      const updated = await partnerApi('/referral-link', {
        method: 'PATCH',
        body: JSON.stringify({ slug }),
      })
      setSlug(updated.referral_slug ?? normalizedSlug)
      onSaved(updated)
    } catch (reason) {
      setError(reason.message)
      if (reason.message === REFERRAL_NAME_REJECTED) onRejected()
    } finally {
      setBusy(false)
    }
  }

  const placeholder = 'your-business'
  const saveLabel = busy ? 'Checking name…' : 'Activate'
  const nameRejected = error === REFERRAL_NAME_REJECTED
  const changeNotice = account.referral_link_last_change && <small>You have one referral link change left.</small>

  function clearRejectedName() {
    if (!nameRejected) return
    setSlug('')
    setError('')
  }

  return <form className="partner-welcome-link" onSubmit={save}>
    <div className="grid gap-2 text-center">
      <label htmlFor={nameId} className={`partner-welcome-link-field${nameRejected ? ' is-rejected' : ''}${activated ? ' is-activated' : ''}`}
        onClick={clearRejectedName}>
        <span className="sr-only">Referral name</span>
        <span className="partner-welcome-link-prefix" aria-hidden="true">{prefix.replace(/^https?:\/\//, '')}</span>
        <span className="partner-welcome-link-name">
          <span aria-hidden="true">{slug || placeholder}</span>
          <input id={nameId} value={slug} onChange={event => { setSlug(event.target.value); setError('') }}
            className={slug && !nameRejected ? 'brand-gradient-text' : undefined}
            placeholder={placeholder} autoCapitalize="none" autoCorrect="off" spellCheck={false}
            maxLength={24} aria-describedby={helpId} aria-invalid={nameRejected || undefined}
            onFocus={clearRejectedName} readOnly={busy || activated} required />
          {activated && <Check className="partner-referral-activated-check" size={17} aria-hidden="true" color={`url(#${checkGradientId})`}>
            <defs>
              <linearGradient id={checkGradientId}>
                <stop offset="0%" stopColor="var(--brandGradientStart)" />
                <stop offset="100%" stopColor="var(--brandGradientEnd)" />
              </linearGradient>
            </defs>
          </Check>}
        </span>
      </label>
      <p id={helpId} className="text-xs leading-5 text-zinc-400">
        Choose a name that’s easy to remember and share.{editing && ' Any links you’ve already shared will still work.'}
      </p>
      {changeNotice}
      <ErrorMessage>{nameRejected ? 'We’re not feeling this one. Try another name.' : error}</ErrorMessage>
      <span className="sr-only" role="status">{activated ? 'Referral link activated.' : ''}</span>
    </div>
    <div className="partner-welcome-link-actions">
      <button type="submit" className="partner-button" disabled={saveDisabled}>
        {saveLabel}<ChevronRight size={16} aria-hidden="true" />
      </button>
      <button type="button" className={`partner-text-button${editing ? ' partner-change-link-cancel' : ''}`}
        onClick={onCancel} disabled={busy || activated}>{editing ? 'Nevermind' : 'Choose for me'}</button>
    </div>
  </form>
}

function ChangeReferralLink({ account, close, onAccountUpdate }) {
  const [rejectionPulse, setRejectionPulse] = useState(0)
  const [activated, setActivated] = useState(false)
  return <DashboardWelcomeModal isOpen title="Change referral link" eyebrow="Referral link"
    description="Pick a new name for your referral link." actionLabel={null} focusAction animateSteps
    spectrumAccent={{ color: CASH_APP_GREEN, active: activated }}
    spectrumErrorPulse={activated ? 0 : rejectionPulse} onClose={close}>
    <ReferralLinkForm account={account} editing activated={activated} onCancel={close}
      onRejected={() => setRejectionPulse(pulse => pulse + 1)}
      onSaved={updated => { onAccountUpdate(updated); setActivated(true) }} />
  </DashboardWelcomeModal>
}

function ShareCard({ link, account, onAccountUpdate, previewWelcome = false }) {
  const [feedback, setFeedback] = useState('')
  const [error, setError] = useState('')
  const field = useRef(null)
  const changeLinkButton = useRef(null)
  const [onboarding, setOnboarding] = useState(previewWelcome || !account.payout_contact ? 'welcome' : null)
  const [welcomeRejectionPulse, setWelcomeRejectionPulse] = useState(0)
  const [welcomeLinkActivated, setWelcomeLinkActivated] = useState(false)
  const [editingLink, setEditingLink] = useState(false)
  const [method, setMethod] = useState('')
  const [handle, setHandle] = useState('')
  const [saving, setSaving] = useState(false)
  const [setupError, setSetupError] = useState('')

  async function savePayout(event) {
    event.preventDefault()
    const prefix = method === 'Cash App' ? '$' : '@'
    const username = handle.trim().replace(/^[$@]/, '')
    const valid = method === 'Cash App' ? /^[a-z0-9]+$/i : /^[a-z0-9_-]+$/i
    if (!method || !valid.test(username)) { setSetupError('Enter a valid payout handle.'); return }
    if (previewWelcome) {
      if (onboarding === 'welcome-payout') setOnboarding('welcome-link')
      return
    }
    setSaving(true)
    setSetupError('')
    try {
      const updated = await partnerApi('/account', { method: 'PATCH', body: JSON.stringify({
        full_name: account.full_name, email_updates: account.email_updates,
        payout_contact: method + ': ' + prefix + username,
      }) })
      onAccountUpdate(updated)
      setOnboarding(current => current === 'welcome-payout' ? 'welcome-link' : null)
    } catch (reason) { setSetupError(reason.message) }
    finally { setSaving(false) }
  }
  async function act(share) {
    setFeedback('')
    setError('')
    try {
      if (share) await navigator.share({ title: 'Nodemere', url: link })
      else {
        await navigator.clipboard.writeText(link)
        setFeedback('Referral link copied.')
      }
    } catch (reason) {
      if (reason.name === 'AbortError') return
      if (!share) { field.current?.focus(); field.current?.select() }
      setError(share ? 'Sharing is unavailable. Copy your link to share it.' : 'Select and copy your link.')
    }
  }
  const welcomePayout = onboarding === 'welcome-payout'
  const welcomeLink = onboarding === 'welcome-link'
  const closeOnboarding = useCallback(() => {
    setOnboarding(null)
    setWelcomeLinkActivated(false)
  }, [])
  const closeChangeLink = useCallback(() => {
    setEditingLink(false)
    changeLinkButton.current?.focus()
  }, [])
  const payoutForm = <form className="modal-form partner-settings partner-payout-form" onSubmit={savePayout}>
    <div className="partner-payout-options" role="group" aria-label="Payout methods">
      {payoutOptions.map(({ name, Logo, brand, selectedBrand, field, placeholder }) => {
        const active = method === name
        return <div className="partner-payout-option" data-selected={active} key={name}>
          <button type="button" className="partner-payout-choice" aria-expanded={active}
            onClick={() => { setMethod(active ? '' : name); setHandle(''); setSetupError('') }}>
            <span className="partner-payout-category">Payout method</span>
            <span className="partner-payout-name" style={{ color: active ? selectedBrand : brand }}>
              {name}<Logo size={24} aria-hidden="true" />
            </span>
            {!active && <>
              <span className="partner-payout-summary">Receive rewards through {name}.</span>
              <span className="partner-payout-action">Set up {name} →</span>
            </>}
          </button>
          {active && <label>{field}<input autoFocus value={handle} onChange={e => setHandle(e.target.value)}
            placeholder={placeholder} required /></label>}
        </div>
      })}
    </div>
    <ErrorMessage>{setupError}</ErrorMessage>
    <Button primary type="submit" disabled={!method || saving || (previewWelcome && !welcomePayout)}>{saving ? 'Saving…' : previewWelcome && welcomePayout ? 'Continue' : 'Save payout method'}</Button>
  </form>

  return <section className="partner-card partner-share">
    <DashboardWelcomeModal isOpen={onboarding === 'welcome' || welcomePayout || welcomeLink}
      title={welcomeLink ? 'Choose your referral link' : welcomePayout ? 'Choose a payout method' : 'Welcome to Nodemere Partners'}
      eyebrow={welcomeLink ? 'Step 3 of 3' : welcomePayout ? 'Step 2 of 3' : 'Welcome'}
      description={welcomeLink ? 'Pick a name for your link or keep the one we created for you.'
        : welcomePayout ? 'Choose where you’d like to receive your referral rewards.'
          : 'Set up payouts to unlock your referral link and start earning rewards.'}
      actionLabel={onboarding === 'welcome' ? 'Continue' : null} focusAction animateSteps
      spectrumAccent={{ color: CASH_APP_GREEN, active: welcomePayout || (welcomeLink && welcomeLinkActivated) }}
      spectrumErrorPulse={welcomeLink && !welcomeLinkActivated ? welcomeRejectionPulse : 0}
      onClose={closeOnboarding} onContinue={() => setOnboarding('welcome-payout')}>
      {welcomePayout && <div className="partner-welcome-payout mt-8">{payoutForm}</div>}
      {welcomeLink && <ReferralLinkForm account={previewWelcome ? { referral_url: 'https://nodemere.ai/r/1234' } : account}
          preview={previewWelcome} activated={welcomeLinkActivated} onCancel={closeOnboarding}
          onRejected={() => setWelcomeRejectionPulse(pulse => pulse + 1)}
          onSaved={updated => {
            if (!previewWelcome) onAccountUpdate(updated)
            setWelcomeLinkActivated(true)
          }} />}
    </DashboardWelcomeModal>
    <div className="partner-share-copy">
      <h1>Earn up to <span className="brand-gradient-text">$200</span> for every business you refer.</h1>
      <p>Start earning by sharing your unique referral link with local businesses.</p>
    </div>
    {!account.payout_contact ? <div className="partner-share-controls partner-payout-prompt">
      <strong>Referral link</strong><p>Choose a payout method to unlock your referral link.</p>
      <Button primary onClick={() => setOnboarding('payout')}>Set up payouts</Button>
    </div> : <div className="partner-share-controls">
      <div className="partner-link-heading">
        <label htmlFor="referral-link">Your referral link</label>
        {account.referral_link_editable !== false && <button ref={changeLinkButton} type="button" className="partner-text-button" onClick={() => setEditingLink(true)}>Change link</button>}
      </div>
      <div className="partner-link-row">
        <input ref={field} id="referral-link" value={link} readOnly onFocus={e => e.target.select()} />
        <Button primary className="partner-copy-link" onClick={() => act(false)}>{feedback ? <Check size={15} /> : <Copy size={15} />} {feedback ? 'Copied' : 'Copy link'}</Button>
        {typeof navigator.share === 'function' && <Button onClick={() => act(true)}><Share2 size={15} /> Share</Button>}
      </div>
      <span className="sr-only" role="status">{feedback}</span><ErrorMessage>{error}</ErrorMessage>
      {editingLink && <ChangeReferralLink account={account} close={closeChangeLink} onAccountUpdate={onAccountUpdate} />}
    </div>}
    {onboarding === 'payout' && (previewWelcome || !account.payout_contact) && <Modal title="Choose a payout method" onClose={() => setOnboarding(null)} className="partner-payout-modal">
      <p className="partner-payout-intro">Choose where you’d like to receive your referral rewards.</p>
      {payoutForm}
    </Modal>}
  </section>
}

export function PartnerWelcomePreview({ home }) {
  return <>
    <header className="partner-header"><Brand home={home} /></header>
    <main className="partner-dashboard partner-member-dashboard">
      <ShareCard account={{ payout_contact: '' }} previewWelcome />
    </main>
  </>
}

function Chart({ analytics, days }) {
  const [active, setActive] = useState(null)
  const fillId = useId()
  const series = analytics.series
  if (!series?.length || (!analytics.clicks && !analytics.registrations)) {
    return <p className="partner-empty">Clicks and registrations will appear here as businesses use your link.</p>
  }

  const highest = Math.max(1, ...series.flatMap(row => [row.clicks, row.registrations]))
  const selected = series[active ?? series.length - 1]
  const count = (value, noun) => `${value.toLocaleString()} ${noun}${value === 1 ? '' : 's'}`
  const x = index => (index + 0.5) / series.length * 100
  const y = value => 94 - value / highest * 86
  const path = key => line().x((_, index) => x(index)).y(row => y(row[key])).curve(curveMonotoneX)(series)
  const clickLine = path('clicks')
  const registrationLine = path('registrations')
  const highlightedIndex = active ?? (series.length === 1 ? 0 : null)

  return <>
    <div className="partner-chart-meta">
      <div><span><i /> {count(analytics.clicks, 'click')}</span><span><i /> {count(analytics.registrations, 'registration')}</span></div>
      <small>{count(analytics.unique_visitors, 'unique visitor')}</small>
    </div>
    <div className="partner-chart" role="group" aria-label="Referral activity line chart">
      <svg className="partner-chart-plot" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--color-brand-purple)" stopOpacity=".26" />
            <stop offset="100%" stopColor="var(--color-brand-purple)" stopOpacity="0" />
          </linearGradient>
        </defs>
        {series.length > 1 && <path d={`${clickLine} L ${x(series.length - 1)} 100 H ${x(0)} Z`} fill={`url(#${fillId})`} />}
        <path className="partner-chart-line partner-chart-clicks" d={clickLine} vectorEffect="non-scaling-stroke" />
        <path className="partner-chart-line partner-chart-registrations" d={registrationLine} vectorEffect="non-scaling-stroke" />
        {highlightedIndex !== null && <line className="partner-chart-guide" x1={x(highlightedIndex)} x2={x(highlightedIndex)} y1="0" y2="100" vectorEffect="non-scaling-stroke" />}
      </svg>
      {highlightedIndex !== null && ['clicks', 'registrations'].map(key => <span key={key}
        className={`partner-chart-point partner-chart-${key}`} aria-hidden="true"
        style={{ left: `${x(highlightedIndex)}%`, top: `${y(series[highlightedIndex][key])}%` }} />)}
      {series.map((row, index) => <button key={row.date} type="button"
        aria-label={`${displayDate(row.date)}, ${count(row.clicks, 'click')}, ${count(row.registrations, 'registration')}`}
        aria-pressed={index === active} onFocus={() => setActive(index)} onPointerEnter={() => setActive(index)} onClick={() => setActive(index)} />)}
    </div>
    <div className="partner-chart-meta partner-chart-dates">
      <small>{displayDate(series[0].date)}</small>
      <span>{displayDate(selected.date)}{days === 0 || days === 365 ? ' month' : days === 90 ? ' week' : ''} · {count(selected.clicks, 'click')} · {selected.registrations} registered</span>
      <small>{displayDate(series.at(-1).date)}</small>
    </div>
  </>
}

function AccountSettings({ user, close, update, onDeleted }) {
  const [name, setName] = useState(user.full_name)
  const [updates, setUpdates] = useState(user.email_updates)
  const existingHandle = /^(Cash App): (\$[a-z0-9]+)$|^(Venmo): (@[a-z0-9_-]+)$/i.exec(user.payout_contact || '')
  const legacyContact = existingHandle ? '' : user.payout_contact
  const [method, setMethod] = useState(existingHandle ? (existingHandle[1] ? 'Cash App' : 'Venmo') : (legacyContact ? 'existing' : ''))
  const [handle, setHandle] = useState(existingHandle?.[2] ?? existingHandle?.[4] ?? '')
  const usesHandle = method === 'Cash App' || method === 'Venmo'
  const prefix = method === 'Cash App' ? '$' : '@'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [confirmingDeletion, setConfirmingDeletion] = useState(false)
  const [password, setPassword] = useState('')
  const [deleteError, setDeleteError] = useState('')
  async function save(e) {
    e.preventDefault()
    const input = handle.trim()
    const username = input.startsWith(prefix) ? input.slice(1) : input
    const validHandle = method === 'Cash App' ? /^[a-z0-9]+$/i : /^[a-z0-9_-]+$/i
    if (usesHandle && !validHandle.test(username)) {
      setError(method === 'Cash App' ? 'Enter your Cash App cashtag.' : 'Enter your Venmo username.')
      return
    }
    let payoutContact = ''
    if (usesHandle) payoutContact = method + ': ' + prefix + username
    if (method === 'existing') payoutContact = legacyContact
    setBusy(true)
    setError('')
    try {
      update(await partnerApi('/account', { method: 'PATCH', body: JSON.stringify({
        full_name: name, email_updates: updates, payout_contact: payoutContact,
      }) }))
      close()
    } catch (reason) {
      setError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  async function resetPassword() {
    setBusy(true)
    setError('')
    const redirectTo = `${location.origin}${location.pathname}?view=recover`
    try {
      const result = await auth.resetPasswordForEmail(user.email, { redirectTo })
      if (result.error) throw result.error
      setInfo('A password reset link is on its way.')
    } catch (reason) {
      setError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteAccount(event) {
    event.preventDefault()
    setBusy(true)
    setDeleteError('')
    try {
      await partnerApi('/account', { method: 'DELETE', body: JSON.stringify({ password }) })
      await onDeleted()
    } catch (reason) {
      setPassword('')
      setDeleteError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  if (confirmingDeletion) return <Modal title="Delete partner account" onClose={() => { if (!busy) close() }}>
    <form className="modal-form partner-settings" onSubmit={deleteAccount}>
      <small>This permanently deletes your Partners login. You can always join again later.</small>
      <label>Confirm your password
        <input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)}
          maxLength={256} required disabled={busy} />
      </label>
      <ErrorMessage>{deleteError}</ErrorMessage>
      <div className="partner-actions">
        <Button disabled={busy} onClick={() => { setConfirmingDeletion(false); setPassword(''); setDeleteError('') }}>Cancel</Button>
        <Button className="partner-delete-button" type="submit" disabled={busy || !password}>{busy ? 'Deleting…' : 'Permanently delete account'}</Button>
      </div>
    </form>
  </Modal>

  return <Modal title="Account Settings" onClose={close}>
    <form className="modal-form partner-settings" onSubmit={save}>
      <label>Full name<input value={name} onChange={e => setName(e.target.value)} maxLength={120} required /></label>
      <div className="partner-account-email"><div><span>Email address</span><strong>{user.email}</strong></div><span className="partner-status partner-status-paid">Verified</span></div>
      <button type="button" className="partner-text-button" onClick={resetPassword} disabled={busy}>Change password by email</button>
      <label className="partner-check"><input type="checkbox" checked={updates} onChange={e => setUpdates(e.target.checked)} /><span>Registration and subscription emails</span></label>
      <label>Payout method
        <Select label="Payout method" value={method} onChange={e => { setMethod(e.target.value); setHandle(''); setError('') }}>
          <option value="">No payout method selected</option>
          {legacyContact && <option value="existing">Keep existing payout details</option>}
          <option value="Cash App">Cash App</option>
          <option value="Venmo">Venmo</option>
        </Select>
      </label>
      {method === 'existing' && <small>Current payout details · {legacyContact}</small>}
      {usesHandle && <label>{method === 'Cash App' ? 'Cash App cashtag' : 'Venmo username'}
        <input value={handle} onChange={e => setHandle(e.target.value)} placeholder={prefix + 'username'}
          autoCapitalize="none" autoCorrect="off" spellCheck={false} maxLength={64} required />
      </label>}
      {usesHandle && <small>Double-check your handle. Nodemere uses it to send your payout manually.</small>}
      <ErrorMessage>{error}</ErrorMessage>{info && <p role="status">{info}</p>}
      <Button primary type="submit" disabled={busy}>Save changes</Button>
    </form>
    <div className="partner-account-delete">
      <Button className="partner-delete-button" disabled={busy} onClick={() => setConfirmingDeletion(true)}>Delete account</Button>
    </div>
  </Modal>
}

function Profile({ user, signOut, settings, home }) {
  const menu = useRef(null)
  useEffect(() => {
    function close(event) {
      if (menu.current?.open && (event.key === 'Escape' || (event.type === 'pointerdown' && !menu.current.contains(event.target)))) {
        menu.current.open = false
      }
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('keydown', close)
    }
  }, [])
  const initials = user.full_name.split(/\s+/).slice(0, 2).map(name => name[0]).join('').toUpperCase()
  return <details className="partner-profile" ref={menu}>
    <summary aria-label="Profile menu"><span className="partner-profile-avatar">{initials}</span></summary>
    <div className="partner-profile-menu">
      <button onClick={() => { menu.current.open = false; settings() }}>Account Settings</button>
      {user.is_admin && <a href={`${home}?view=admin`}>Program administration</a>}
      <button onClick={signOut}>Log Out</button>
    </div>
  </details>
}

export default function Dashboard({ user, home, signOut }) {
  const [account, setAccount] = useState(user)
  const [settings, setSettings] = useState(false)
  const [days, setDays] = useState(30)
  const [state, setState] = useState('')
  const [page, setPage] = useState(0)
  const [paymentPage, setPaymentPage] = useState(0)
  const [revision, setRevision] = useState(0)
  const overview = usePartnerData(signal => partnerApi(`/dashboard?days=${days}`, { signal }), [days, revision])
  const referrals = usePartnerData(signal => partnerApi(`/referrals?state=${state}&page=${page}`, { signal }), [state, page, revision])
  const payments = usePartnerData(signal => partnerApi(`/payments?page=${paymentPage}`, { signal }), [paymentPage, revision])
  const lastTotals = useRef(null)
  useEffect(() => {
    if (overview.data?.totals) lastTotals.current = overview.data.totals
  }, [overview.data])
  const totals = overview.data?.totals ?? lastTotals.current
  const showMetrics = Boolean(account.payout_contact)
  const earningsTotals = showMetrics ? totals : null
  const activeOverview = showMetrics && overview.data?.days === days ? overview.data : null
  const analytics = activeOverview?.analytics
  const rewards = activeOverview?.period_rewards
  const lifetime = days === 0
  const visitors = analytics?.unique_visitors
  const count = value => value?.toLocaleString() ?? '—'
  const conversion = visitors ? analytics.registrations / visitors : 0
  const cards = [
    { title: 'Link clicks', value: count(analytics?.clicks), detail: analytics && `${count(visitors)} unique visitors`, icon: MousePointer2,
      description: 'Recorded visits to your referral link in the selected date range, including repeat visitors.' },
    { title: 'Registrations', value: count(analytics?.registrations), detail: lifetime && analytics && `${(conversion * 100).toFixed(1)}% visitor conversion`, icon: UserRound,
      description: 'Businesses that signed up through your referral link in the selected date range.' },
    { title: 'Qualified referrals', value: count(rewards?.qualified), detail: showMetrics && lifetime ? 'Lifetime' : undefined, icon: Link2,
      description: 'Referrals that completed their 30th paid day in the selected date range and within the 180-day referral window.' },
    { title: lifetime ? 'Total earned' : 'Earned', value: rewards ? money(rewards.earned) : '—',
      detail: rewards && `${money(rewards.paid)} paid`, highlightAmount: Boolean(rewards),
      description: 'Rewards for referrals that qualified in the selected date range, including rewards awaiting payout and those already paid.' },
  ]

  if (overview.loading && !totals) return <main className="partner-loading-screen"><CirclePreloader size={22} /></main>

  return <>
    <header className="partner-header partner-dashboard-header"><Brand home={home} /><Profile user={account} signOut={signOut} settings={() => setSettings(true)} home={home} /></header>
    <main className="partner-dashboard partner-member-dashboard">
      <ShareCard link={account.referral_url} account={account} onAccountUpdate={setAccount} />
      <section className="partner-card partner-panel partner-referral-overview" aria-label="Referral overview">
        <div className="partner-panel-head partner-overview-range">
          <Select label="Date range" value={days} onChange={e => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option><option value={365}>Last year</option><option value={0}>Lifetime</option>
          </Select>
        </div>
        <Totals cards={cards} />
        <div className="partner-panel-head"><h2>Referral activity</h2></div>
        {!showMetrics && <p className="partner-empty">—</p>}
        {showMetrics && overview.loading && <p role="status" className="partner-empty">Loading activity…</p>}
        <ErrorMessage>{overview.error}</ErrorMessage>
        {analytics && <Chart key={days} analytics={analytics} days={days} />}
      </section>
      <section className="partner-card partner-panel">
        <div className="partner-panel-head"><h2>Referred businesses</h2>
          <StatusFilter value={state} onChange={value => { setPage(0); setState(value) }} />
        </div>
        {referrals.loading && <p role="status" className="partner-empty">Loading referrals…</p>}
        <ErrorMessage>{referrals.error}</ErrorMessage>
        {referrals.data && <><ReferralList rows={referrals.data.rows} /><Pager page={page} hasMore={referrals.data.has_more} change={setPage} /></>}
      </section>
      <section className="partner-card partner-panel partner-earnings-overview">
        <div className="partner-panel-head"><h2>Earnings</h2></div>
        <dl className="partner-earnings">
          <EarningsCard label="Pending" value={earningsTotals ? money(earningsTotals.pending_total ?? earningsTotals.pending + earningsTotals.ready + earningsTotals.owed) : '—'}
            description="Potential rewards for referrals still qualifying and rewards waiting to be paid." />
          <EarningsCard label="Paid" value={earningsTotals ? money(earningsTotals.paid) : '—'}
            description="Rewards Nodemere has already paid out." />
          <EarningsCard label="Ended early" value={count(earningsTotals?.ended_early)} hint="Before 30 paid days"
            description="Number of referrals whose subscriptions ended before they reached 30 paid days." />
        </dl>
        <h3>Payment history</h3>
        {payments.loading && <p role="status" className="partner-empty">Loading payments…</p>}
        <ErrorMessage>{payments.error}</ErrorMessage>
        {payments.data && (payments.data.rows.length ? <ul className="partner-payment-list">
          {payments.data.rows.map(row => <li key={row.referral_id}><strong>{row.business_name}</strong><span>{displayDate(row.paid_on)}</span><strong>{money(row.amount_cents)}</strong></li>)}
        </ul> : <p className="partner-empty">No payments recorded yet.</p>)}
        {payments.data && <Pager page={paymentPage} hasMore={payments.data.has_more} change={setPaymentPage} />}
      </section>
      {(overview.error || referrals.error || payments.error) && <Button onClick={() => setRevision(n => n + 1)}>Retry dashboard</Button>}
    </main>
    {settings && <AccountSettings user={account} close={() => setSettings(false)} update={setAccount} onDeleted={() => signOut({ accountDeleted: true })} />}
  </>
}
