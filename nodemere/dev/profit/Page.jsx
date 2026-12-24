import React, { useState, useMemo, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ChartNoAxesCombined,
  TrendingUp,
  HandCoins,
  ChartColumn,
  ArrowDownRight,
  Wallet,
  RotateCcw,
  LockKeyhole,
  BookOpen,
  Layers3,
  ReceiptText,
  CircleAlert,
  ArrowRight,
} from 'lucide-react'
import {
  tiers,
  defaults,
  automaticTerms,
  calculate,
  yearSummary,
  threshold,
  scale,
  qty,
  money,
  vendors,
} from './model.mjs'
import Controls, { Bills, ChurnControls, NumberBox } from './Controls.jsx'
import Audit from './Audit.jsx'
import Payouts from './Payouts.jsx'
import './styles.css'

const snapshot = JSON.parse(document.querySelector('#snapshot').textContent)
const initial = defaults(snapshot)
const pages = {
  Forecast: ChartNoAxesCombined,
  Payouts: ChartColumn,
  Actuals: ReceiptText,
  Savings: Layers3,
  'Audit trail': BookOpen,
}
const sign = (n) => (n < 0 ? 'negative' : n > 0 ? 'positive' : '')
const delta = (n) => (Math.abs(n) < 0.005 ? 'No change' : (n > 0 ? '+' : '') + money(n))
const short = (n) =>
  n.toLocaleString('en-US', {
    notation: 'compact',
    maximumFractionDigits: 1,
    style: 'currency',
    currency: 'USD',
  })
function Metric({ label, value, note, icon: Icon, tone }) {
  return (
    <div className="metric">
      <div>
        <Icon size={15} />
        {label}
      </div>
      <strong className={tone}>{value}</strong>
      <small>{note}</small>
    </div>
  )
}
function Summary({ r, b, be, reps, yearly }) {
  const payoutLabel = yearly ? 'Year 1 commission' : 'Upfront commission'
  const payout = money(yearly ? r.firstYearCommission : r.commissionCash)
  const ref = useRef(null)
  const [compact, setCompact] = useState(false)
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setCompact(entry.boundingClientRect.bottom < 1))
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return (
    <>
      <div className="metrics panel with-payout" ref={ref} aria-live="polite">
        <Metric
          label={yearly ? 'Yearly revenue' : r.setup ? 'Revenue this month' : 'Monthly revenue'}
          value={money(r.revenue)}
          icon={TrendingUp}
          note={delta(r.revenue - b.revenue) + ' vs baseline'}
        />
        <Metric
          label={yearly ? 'Yearly expenses' : r.setup ? 'Costs this month' : 'Monthly expenses'}
          value={money(r.total)}
          icon={ArrowDownRight}
          note={delta(r.total - b.total) + ' vs baseline'}
        />
        <Metric
          label={
            yearly
              ? r.net < 0
                ? 'Yearly net loss'
                : 'Yearly net profit'
              : r.net < 0
                ? 'Net loss'
                : 'Net profit'
          }
          value={money(r.net)}
          icon={Wallet}
          tone={sign(r.net)}
          note={delta(r.net - b.net) + ' vs baseline'}
        />
        <Metric
          label={yearly ? 'Yearly break-even' : 'Break-even'}
          value={be == null ? 'Over 1k' : be + ' ' + (be === 1 ? 'business' : 'businesses')}
          icon={ChartNoAxesCombined}
          note={r.revenue ? qty((100 * r.net) / r.revenue) + '% net margin' : 'Margin needs revenue'}
        />
        <Metric
          label={payoutLabel}
          value={payout}
          icon={HandCoins}
          note={
            reps
              ? yearly
                ? `1 rep · ${money(r.commissionCash)} upfront + ${money(r.renewalCash)} renewals`
                : `1 rep · ${qty(r.initialSales)} initial ${r.initialSales === 1 ? 'contract' : 'contracts'}`
              : 'Online only · no commission'
          }
        />
      </div>
      {compact && (
        <div className="floating">
          <span>
            {yearly ? 'Yearly revenue' : 'Revenue'} <b>{money(r.revenue)}</b>
          </span>
          <span>
            {yearly ? 'Yearly costs' : 'Costs'} <b>{money(r.total)}</b>
          </span>
          <span>
            {yearly ? 'Yearly net' : 'Net'} <b className={sign(r.net)}>{money(r.net)}</b>
          </span>
          <span>
            {payoutLabel} <b>{payout}</b>
          </span>
          <button onClick={() => window.scrollTo({ top: 0 })}>↑ Top</button>
        </div>
      )}
    </>
  )
}
function Curve({ s, r, be, set }) {
  const [hover, setHover] = useState(null)
  const end = Math.max(6, Math.ceil((be || 0) * 1.35), Math.ceil(r.customers * 1.25))
  const steps = Math.min(end, 32)
  const series = useMemo(
    () =>
      Array.from(
        new Set([
          ...Array.from({ length: steps + 1 }, (_, i) => Math.round((i * end) / steps)),
          r.customers,
          ...(be == null ? [] : [be]),
        ]),
      )
        .sort((a, b) => a - b)
        .map((n) => scale(s, n)),
    [s, end, be],
  )
  const low = Math.min(0, ...series.map((a) => a.net)),
    high = Math.max(0, ...series.map((a) => a.net))
  const top = high + (high - low || 1) * 0.09,
    bottom = low - (high - low || 1) * 0.12
  const x = (n) => (n / end) * 600,
    y = (v) => 166 - ((v - bottom) / (top - bottom)) * 158
  const line = series.map((a) => x(a.customers) + ',' + y(a.net)).join(' ')
  const point = series.find((a) => a.customers === hover) || r
  return (
    <section className="panel curve">
      <div className="spread">
        <h2>Profit by business count</h2>
        {!r.customers ? (
          <select
            aria-label="Growth plan"
            value={s.growth}
            onChange={(e) => set({ ...s, growth: +e.target.value })}
          >
            {tiers.map((t, i) => (
              <option value={i} key={t}>
                {t}
              </option>
            ))}
          </select>
        ) : (
          <span className="tag">Current mix</span>
        )}
      </div>
      <div className="legend">
        <i /> {qty(point.customers)} businesses <b className={sign(point.net)}>{money(point.net)}</b>{' '}
        <span>monthly net</span>
      </div>
      <div className="plot" onPointerLeave={() => setHover(null)}>
        <svg
          aria-label="Projected monthly profit across customer counts"
          role="img"
          viewBox="0 0 600 175"
          preserveAspectRatio="none"
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect(),
              n = ((e.clientX - box.left) / box.width) * end
            setHover(
              series.reduce((a, b) => (Math.abs(b.customers - n) < Math.abs(a.customers - n) ? b : a))
                .customers,
            )
          }}
        >
          <defs>
            <linearGradient id="area" x2="0%" y2="100%">
              <stop stopColor="var(--curve)" stopOpacity=".22" />
              <stop offset="1" stopColor="var(--curve)" stopOpacity=".01" />
            </linearGradient>
          </defs>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => (
            <line key={t} x2="600" y1={8 + 158 * t} y2={8 + 158 * t} stroke="#343434" />
          ))}
          <polygon points={'0,175 ' + line + ' 600,175'} fill="url(#area)" />
          <line x2="600" y1={y(0)} y2={y(0)} stroke="#959595" strokeDasharray="4 5" />
          <polyline
            points={line}
            fill="none"
            stroke="var(--curve)"
            strokeLinejoin="round"
            strokeWidth="2.6"
          />
          <line
            x1={x(point.customers)}
            x2={x(point.customers)}
            y1="0"
            y2="175"
            stroke="#929292"
            strokeDasharray="3 4"
          />
        </svg>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <small className="axis" key={t} style={{ top: (8 + 158 * t) / 1.75 + '%' }}>
            {short(top - (top - bottom) * t)}
          </small>
        ))}
        {Array.from({ length: Math.min(end, 6) + 1 }, (_, i) =>
          Math.round((end * i) / Math.min(end, 6)),
        ).map((n) => (
          <small key={n} className="tick" style={{ left: (n / end) * 100 + '%' }}>
            {qty(n)}
          </small>
        ))}
        <i
          className="dot"
          style={{
            left: x(point.customers) / 6 + '%',
            top: y(point.net) / 1.75 + '%',
            background: point.net < 0 ? '#ff8997' : '#54eac3',
          }}
        />
      </div>
      <p>
        First nonnegative month across 0–1,000 businesses. Scales the mix, calls and lines. Other inputs
        stay fixed. Capacity warnings still apply.
      </p>
    </section>
  )
}
function RenewalOutlook({ s, r, set }) {
  const month = s.outlookMonth
  const projected = calculate(s, month)
  const noChurn = calculate({ ...s, annualChurn: 0 }, month)
  const needed = useMemo(() => threshold(s, month), [s, month])
  const impact = projected.net - noChurn.net
  return (
    <section className="panel padded outlook" aria-labelledby="outlook-title">
      <div className="spread">
        <h2 id="outlook-title">Renewal outlook</h2>
        <select
          aria-label="Projection month"
          value={month}
          onChange={(e) => set({ ...s, outlookMonth: Number(e.target.value) })}
        >
          {Array.from({ length: 24 }, (_, i) => (
            <option key={i} value={i + 2}>
              Month {i + 2}
            </option>
          ))}
        </select>
      </div>
      <ChurnControls s={s} set={set} />
      <div aria-live="polite" aria-atomic="true">
        <div className="outlook-values">
          <div>
            <small>Expected active</small>
            <b>
              {qty(projected.customers)} / {qty(r.customers)}
            </b>
          </div>
          <div>
            <small>Revenue</small>
            <b>{money(projected.revenue)}</b>
          </div>
          <div>
            <small>Expenses</small>
            <b>{money(projected.total)}</b>
          </div>
          <div>
            <small>Monthly net</small>
            <b className={sign(projected.net)}>{money(projected.net)}</b>
          </div>
        </div>
        <p>
          Month {month} break-even · {needed == null ? 'Over 1,000' : qty(needed)} starting{' '}
          {needed === 1 ? 'business' : 'businesses'}
          {' · '}
          <span className={sign(impact)}>{delta(impact)}</span> vs. no churn
        </p>
        {s.reps && (
          <p>
            Rep commission · {money(projected.commission)} monthly expense · {money(projected.renewalCash)}{' '}
            expected renewal payout this month
          </p>
        )}
      </div>
      <details>
        <summary>How renewals work</summary>
        <p>
          The monthly summary shows month 1. Every business starts a new paid term then. No new sales
          follow. Customers can leave only at renewal. Each term retains (1 − annual churn) raised to the
          term length in years. Fractional counts represent expected activity, so expenses at usage
          thresholds are estimates.
        </p>
        <p>
          Monthly equivalents use the same prices and discounts. Calls and additional line rentals follow
          active businesses. Existing inventory and other recurring inputs stay fixed. Setup, its card fee,
          partner rewards and one-time bills occur once. Each commission is spread over the collected term.
          Revised pays 10% on retained rep-led subscriptions renewing before month 13. The projection
          assumes adequate capacity.
        </p>
      </details>
    </section>
  )
}
function Forecast({ s, r, set }) {
  const [all, toggle] = useState(false)
  return (
    <div className="stack">
      <section className="panel padded">
        <div className="spread">
          <h2>Revenue & collection</h2>
          <span className="tag">USD</span>
        </div>
        <div className="split">
          <div>
            <small>Subscription / mo</small>
            <b>{money(r.sub)}</b>
          </div>
          <div>
            <small>Term cash + setup</small>
            <b>{money(r.cash + r.setup)}</b>
          </div>
          <div>
            <small>Commission due</small>
            <b>{money(r.commissionCash)}</b>
          </div>
        </div>
        <p>
          {qty(r.minutes)} / {qty(r.units)} included minutes · {money(r.over)} overage ·{' '}
          {money(s.miscRevenue)} other · {money(r.platform)} platform fees. Term cash assumes all rows
          collect together, before fees. Subscription commission and card fees are spread over the term.
        </p>
        {r.setup > 0 && (
          <p>
            One-time setup adds {money(r.setup)} to this month’s revenue and{' '}
            {money(r.setup - r.setupCardFee)} to net. Bundled at checkout, with no extra transaction or
            Billing fee assumed. Without setup, monthly net is{' '}
            <strong>{money(r.net - r.setup + r.setupCardFee)}</strong>.
          </p>
        )}
      </section>
      <section className="panel padded">
        <div className="spread">
          <h2>Projected expenses</h2>
          <button className="link" onClick={() => toggle(!all)}>
            {all ? 'Hide zero rows' : 'Show zero rows'}
          </button>
        </div>
        <div className="breakdown">
          {r.total > 0 && <i style={{ width: (r.fixed / r.total) * 100 + '%' }} />}
        </div>
        <div className="spread minor">
          <span>Recurring {money(r.fixed)}</span>
          <span>Usage & events {money(r.usage)}</span>
        </div>
        <div className="scroll">
          <table className="expenses">
            <thead>
              <tr>
                <th>Monthly estimate</th>
                <th>Fixed</th>
                <th>Variable</th>
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {r.costs
                .filter(
                  (c) =>
                    all ||
                    c.total ||
                    c.limit ||
                    (['email', 'workspace', 'voice', 'phone'].includes(c.group) &&
                      ['Resend', 'Render workspace', 'ElevenLabs', 'Twilio numbers'].includes(c.label)),
                )
                .map((c, i) => (
                  <tr key={i}>
                    <td>
                      {c.label}
                      <small>{c.detail}</small>
                    </td>
                    <td data-label="Fixed">{c.base ? money(c.base) : '–'}</td>
                    <td data-label="Variable">{c.usage ? money(c.usage) : '–'}</td>
                    <td data-label="Total">{money(c.total)}</td>
                  </tr>
                ))}
            </tbody>
            <tfoot>
              <tr>
                <td>Monthly total</td>
                <td>{money(r.fixed)}</td>
                <td>{money(r.usage)}</td>
                <td>{money(r.total)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        <p>
          Scenario only. Empty cost assumptions are excluded. Annualized deltas assume this month repeats.
          Actuals and user-entered bills are separate.
        </p>
      </section>
    </div>
  )
}
function Capacity({ r }) {
  return (
    <section className="panel padded">
      <div className="spread">
        <h2>Voice capacity</h2>
        <span className="minor">
          {r.numbers} rented lines · {r.added} new
        </span>
      </div>
      <div className="spread minor usage">
        <b>
          {qty(r.demand)} / {qty(r.quota)} min equivalent
        </b>
        <span>{money(r.voiceExtra)} extra</span>
      </div>
      <div className="meter">
        <i
          style={{
            width: Math.min(100, (r.demand / r.quota) * 100) + '%',
            background: r.voiceExtra ? '#f3c378' : '',
          }}
        />
      </div>
      <p>
        {qty(r.agent)} agent min · {money(r.voiceSpend)} voice, LLM & text value · {qty(r.creative)}{' '}
        creative credits. Shared pool estimate.
      </p>
      {r.warnings.map((w, i) => (
        <div key={i} className="warning">
          <CircleAlert size={14} />
          {w}
        </div>
      ))}
    </section>
  )
}
function Savings({ s, r, set }) {
  const rows = []
  if (s.reps) {
    const opt = s.compensation === 'Current' ? 'Revised' : 'Current'
    const next = { ...s, compensation: opt }
    const currentYear = yearSummary(s)
    const alternativeYear = yearSummary(next)
    rows.push({
      key: 'compensation',
      label: 'Commission plan',
      opt,
      next,
      base: { total: r.commission },
      alt: {
        total: calculate(next).commission,
        detail:
          'Year 1 payout · ' +
          money(currentYear.firstYearCommission) +
          ' → ' +
          money(alternativeYear.firstYearCommission),
      },
      change: 0,
      annualChange: alternativeYear.net - currentYear.net,
    })
  }
  const alternativeReuse = Math.min(s.local + s.toll, r.customers * s.perBusiness)
  if (alternativeReuse) {
    const opt = r.added && s.reuse < alternativeReuse ? alternativeReuse : 0
    const next = { ...s, reuse: opt }
    const base = r.costs.find((c) => c.label === 'Twilio numbers')
    const alt = calculate(next).costs.find((c) => c.label === 'Twilio numbers')
    alt.limit = opt
      ? 'Only if these existing lines are unassigned and suitable'
      : 'Reserve existing inventory'
    rows.push({
      key: 'reuse',
      label: 'Twilio · lines reused',
      opt,
      next,
      base,
      alt,
      change: base.total - alt.total,
    })
  }
  for (const [key, [label, options]] of Object.entries(vendors)) {
    for (const opt of options) {
      if (opt === s[key] || opt === 'Custom' || (key === 'cycle' && s.voice === 'Free')) continue
      const next = { ...s, [key]: opt },
        target = key === 'cycle' ? 'voice' : key
      const alt = calculate(next).costs.find((c) => c.group === target)
      const base = r.costs.find((c) => c.group === target)
      if (key === 'cycle')
        alt.detail += ' · ' + money(base.base * 12) + ' → ' + money(alt.base * 12) + ' annual base'
      rows.push({ key, label, opt, next, base, alt, change: base.total - alt.total })
    }
  }
  return (
    <section className="panel padded">
      <div className="spread">
        <h2>Same-usage alternatives</h2>
        <span className="tag">Forecast only</span>
      </div>
      <p>
        Each row changes one choice against your current forecast. Green is savings. Red is added cost.
        Limited plans may be unable to deliver the same service. Vendor savings repeat the monthly
        difference for 12 months. Commission compares month 1 and expected payouts across the first year.
      </p>
      <div className="scroll">
        <table className="choices">
          <thead>
            <tr>
              <th>Provider / alternative</th>
              <th>Now / mo</th>
              <th>New / mo</th>
              <th>Save / mo</th>
              <th>Save / yr</th>
              <th>Capacity & conditions</th>
              <th>Model</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ key, label, opt, next, base, alt, change, annualChange = change * 12 }) => (
              <tr key={key + opt}>
                <td>
                  {label}
                  <small>
                    {s[key]} → {opt}
                  </small>
                </td>
                <td data-label="Now / mo">{money(base.total)}</td>
                <td data-label="New / mo">{money(alt.total)}</td>
                <td data-label="Save / mo" className={sign(change)}>
                  {delta(change)}
                </td>
                <td data-label="Save / yr" className={sign(annualChange)}>
                  {delta(annualChange)}
                </td>
                <td>
                  {alt.detail}
                  {alt.limit && <small className="amber">{alt.limit}</small>}
                </td>
                <td>
                  <button onClick={() => set(next)} aria-label={'Try ' + label + ' ' + opt}>
                    Try <ArrowRight size={13} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Prioritize eligible annual savings after validating payment status and runway. Keep assigned
        numbers, confirm unused inventory before reuse and monitor parallel calls. Check spend caps, backups
        and production uptime before any downgrade. See Audit trail for switching terms.
      </p>
    </section>
  )
}
const gaps = [
  ['Supabase', 'Plan, compute, storage, traffic and add-ons unavailable.'],
  ['Render workspace', 'Plan, builds, egress and other services unbilled here.'],
  ['Resend', 'Transactional plan and overages unverified.'],
  ['OpenAI direct', 'Organization usage unavailable. No confirmed direct production charge.'],
  ['Domain & mailboxes', 'External registration, renewal dates and any organization seats unknown.'],
  [
    'Other adjustments',
    'Referral payouts, commissions, taxes, refunds, payroll and other operating expenses need reconciliation.',
  ],
]
function Actuals({ data, set }) {
  const { manual, revenue } = data
  const charges = snapshot?.charges || []
  const sum = (kind) => charges.reduce((a, [, t, v]) => a + (t === kind ? v : 0), 0)
  const bills = manual.reduce((a, b) => a + b.amount / (b.period === 'Annual' ? 12 : 1), 0)
  return (
    <div className="stack">
      <div className="metrics panel">
        <Metric
          label="Open payable"
          icon={ReceiptText}
          value={money(charges.length ? sum('Open invoice') : null)}
          note="Unpaid · not cash spent"
        />
        <Metric
          label="Posted usage"
          icon={Layers3}
          value={money(charges.length ? sum('Posted usage') : null)}
          note="Twilio · month to date"
        />
        <Metric
          label="Manual / mo"
          icon={Wallet}
          value={manual.length ? money(bills) : '—'}
          note="Separate monthly equivalents"
        />
        <Metric
          label="Actual net"
          icon={ChartNoAxesCombined}
          value="Unknown"
          note="Incomplete invoices & income"
        />
      </div>
      <section className="panel padded">
        <div className="spread">
          <h2>Actual expense evidence</h2>
          <span className="tag">{snapshot?.date || 'Snapshot unavailable'}</span>
        </div>
        <p>
          December to date unless noted. Account-wide USD observations, separate from estimates. Invoice
          dates, credit consumption and cash settlement differ. No blended total until reconciled.
        </p>
        <div className="scroll">
          <table className="actual">
            <thead>
              <tr>
                <th>Account / item</th>
                <th>Evidence</th>
                <th>Amount</th>
                <th>Scope</th>
              </tr>
            </thead>
            <tbody>
              {[
                ...charges,
                ...gaps.map(([name, desc]) => [name, 'Unverified', null, desc]),
                ...manual.map((b) => [
                  b.name || 'Manual',
                  'Entered',
                  b.amount,
                  b.period +
                    ' · ' +
                    money(b.amount / (b.period === 'Annual' ? 12 : 1)) +
                    ' monthly equivalent',
                ]),
              ].map(([name, kind, value, desc], i) => (
                <tr key={i}>
                  <td>{name}</td>
                  <td>
                    <span
                      className={'tag ' + (['Unverified', 'Open invoice'].includes(kind) ? 'amber' : '')}
                    >
                      {kind}
                    </span>
                  </td>
                  <td>{value > 0 && value < 1 ? '$' + value.toFixed(5) : money(value)}</td>
                  <td>{desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel padded manual">
        <h2>Additional actuals</h2>
        <p>Use only bills outside the recorded amounts. No entries flow into the forecast.</p>
        <label>
          Monthly revenue received ($){' '}
          <NumberBox
            label="Monthly revenue received"
            value={revenue}
            onChange={(v) => set({ ...data, revenue: v })}
          />
        </label>
        <button className="link" onClick={() => set({ ...data, revenue: '' })}>
          Mark unknown
        </button>
        <p>
          {revenue === ''
            ? 'Income unknown'
            : money(revenue) +
              ' reported income · ' +
              money(revenue - bills) +
              ' after manual expenses only'}
        </p>
        <Bills actual bills={manual} update={(manual) => set({ ...data, manual })} />
        <button onClick={() => set({ manual: [], revenue: '' })}>Clear manual actuals</button>
      </section>
    </div>
  )
}
function App() {
  const [page, go] = useState('Forecast'),
    [s, set] = useState(initial),
    [base, pin] = useState(initial)
  const [data, record] = useState({ manual: [], revenue: '' })
  const [yearly, setYearly] = useState(false)
  useEffect(() => {
    set(automaticTerms)
    pin(automaticTerms)
  }, [])
  const r = useMemo(() => calculate(s), [s]),
    b = useMemo(() => (yearly ? yearSummary(base) : calculate(base)), [base, yearly])
  const be = useMemo(() => threshold(s), [s])
  const year = useMemo(() => yearSummary(s, page === 'Payouts'), [s, page])
  const totals = yearly ? year : r
  const summaryBe = useMemo(() => (yearly ? threshold(s, 'year') : be), [s, be, yearly])
  const sim = page === 'Forecast' || page === 'Savings'
  return (
    <>
      <header>
        <div className="comp-bar">
          <div className="wrap compensation">
            <strong>Commission plan</strong>
            <div className="channels period" role="group" aria-label="Commission plan">
              {['Current', 'Revised'].map((plan) => (
                <button
                  key={plan}
                  aria-pressed={s.compensation === plan}
                  onClick={() => set({ ...s, compensation: plan })}
                >
                  {plan}
                </button>
              ))}
            </div>
            <small>
              20% initial ·{' '}
              {s.compensation === 'Revised'
                ? '10% on collected renewals in year 1 only'
                : 'No renewal commission'}
            </small>
            {sim && (
              <span aria-live="polite">
                {s.reps ? 'Expected year 1 payout' : 'Online only · no commission'}{' '}
                <b>{money(year.firstYearCommission)}</b>
              </span>
            )}
          </div>
        </div>
        <div className="wrap bar">
          <div className="brand">
            <img src="/logo/nodemere.svg" alt="" />
            Nodemere
          </div>
          <nav>
            {Object.entries(pages).map(([label, Icon]) => (
              <button key={label} className={page === label ? 'active' : ''} onClick={() => go(label)}>
                <Icon size={15} />
                {label}
              </button>
            ))}
          </nav>
          <div className="privacy">
            <LockKeyhole size={13} />
            Local only
          </div>
        </div>
      </header>
      <main className="wrap">
        {page === 'Payouts' ? (
          <Payouts s={s} year={year} edit={() => go('Forecast')}>
            <Controls s={s} r={r} set={set} showChurn />
          </Payouts>
        ) : (
          <div className="spread title">
            <div>
              <h1>Profit & loss</h1>
              <p>
                {sim
                  ? yearly
                    ? `Jan–Dec forecast · Jan 1 start · ${qty(s.annualChurn)}% annual churn at renewal · USD`
                    : 'Monthly simulation · USD · No account changes'
                  : 'Private review · ' + (snapshot?.date || 'No account snapshot')}
              </p>
            </div>
            {sim && (
              <div className="buttons">
                <div className="channels period" role="group" aria-label="Summary period">
                  <button aria-pressed={!yearly} onClick={() => setYearly(false)}>
                    Monthly
                  </button>
                  <button aria-pressed={yearly} onClick={() => setYearly(true)}>
                    Yearly
                  </button>
                </div>
                <button
                  onClick={() => {
                    setYearly(false)
                    set(initial)
                    pin(initial)
                  }}
                >
                  <RotateCcw size={14} /> Reset
                </button>
                <button className="accent" onClick={() => pin(s)} disabled={s === base}>
                  {base === s ? 'Baseline selected' : 'Set as baseline'}
                </button>
              </div>
            )}
          </div>
        )}
        {!snapshot && (
          <div className="warning">
            Account snapshot unavailable. Only public rates and manual entries are available.
          </div>
        )}
        {sim && (
          <>
            <Summary r={totals} b={b} be={summaryBe} reps={s.reps} yearly={yearly} />
            <div className="baseline">
              Baseline · {qty(b.customers)} businesses · {money(b.net)} net / {yearly ? 'yr' : 'mo'}
              {snapshot?.charges.some((c) => c[1] === 'Open invoice') && (
                <button className="link amber" onClick={() => go('Actuals')}>
                  <CircleAlert size={14} />
                  Open invoice · View actuals
                </button>
              )}
              <span>Forecast excludes unentered costs</span>
            </div>
          </>
        )}
        {page === 'Forecast' && (
          <div className="columns">
            <div className="stack">
              <Curve s={s} r={r} be={be} set={set} />
              <RenewalOutlook s={s} r={r} set={set} />
              <Capacity r={r} />
              <Forecast s={s} r={r} set={set} />
            </div>
            <Controls s={s} r={r} set={set} />
          </div>
        )}
        {page === 'Savings' && <Savings s={s} r={r} set={set} />}
        {page === 'Actuals' && <Actuals data={data} set={record} />}
        {page === 'Audit trail' && <Audit snapshot={snapshot} />}
      </main>
    </>
  )
}
createRoot(document.querySelector('#ledger')).render(<App />)
