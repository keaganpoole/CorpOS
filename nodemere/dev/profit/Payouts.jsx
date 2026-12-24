import React, { useState } from 'react'
import { SlidersHorizontal, ChevronLeft, ChevronRight } from 'lucide-react'
import { money, qty } from './model.mjs'
import './payouts.css'

const months = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]
const series = [
  { key: 'commissionCash', label: 'Commission', color: '#f7bc62', type: 'Cash' },
  { key: 'collected', label: 'Revenue', color: '#ad92ff', type: 'Cash' },
  { key: 'net', label: 'Net profit', color: '#58e5bc', type: 'Accrual' },
]
const axisNumber = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 })
function scale(rows, shown) {
  const values = rows.flatMap((row) => shown.map((key) => row[key]))
  const lo = Math.min(0, ...values)
  const hi = Math.max(0, ...values)
  const rough = (hi - lo || 1) / 5
  const unit = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((x) => x * unit >= rough) * unit
  const bottom = Math.floor(lo / step)
  const top = Math.ceil(hi / step) || (bottom === 0 ? 1 : 0)
  const ticks = Array.from({ length: top - bottom + 1 }, (_, i) => (bottom + i) * step)
  const y = (n) => (100 * (top - n / step)) / (top - bottom)
  return { ticks, y }
}

function MonthDetail({ row, index, select }) {
  return (
    <div className="pay-detail" aria-live="polite">
      <div className="pay-month">
        <button aria-label="Previous month" disabled={!index} onClick={() => select(index - 1)}>
          <ChevronLeft size={15} />
        </button>
        <strong>{months[index]}</strong>
        <button aria-label="Next month" disabled={index === 11} onClick={() => select(index + 1)}>
          <ChevronRight size={15} />
        </button>
      </div>
      <div>
        <small>Commission</small>
        <b>{money(row.commissionCash)}</b>
        <small>
          {money(row.commissionCash - row.renewalCash)} initial + {money(row.renewalCash)} renewals
        </small>
      </div>
      <div>
        <small>Revenue</small>
        <b>{money(row.collected)}</b>
        <small>
          {money(row.cash)} contracts + {money(row.setup)} setup +{' '}
          {money(row.collected - row.cash - row.setup)} other
        </small>
      </div>
      <div>
        <small>Net profit</small>
        <b className={row.net < 0 ? 'negative' : 'positive'}>{money(row.net)}</b>
        <small>
          {money(row.revenue)} earned − {money(row.total)} costs, incl. {money(row.commission)} commission
        </small>
      </div>
    </div>
  )
}

function jumpTo(ref) {
  ref.current.focus({ preventScroll: true })
  ref.current.scrollIntoView({ block: 'start' })
}

export default function Payouts({ s, year, edit, children }) {
  const controls = React.useRef(null)
  const chart = React.useRef(null)
  const [cumulative, setCumulative] = useState(false)
  const [shown, setShown] = useState(series.map((item) => item.key))
  const [selected, select] = useState(0)
  const [hover, preview] = useState(null)
  const active = hover ?? selected
  const running = { commissionCash: 0, collected: 0, net: 0 }
  const rows = year.schedule.map((row) => {
    if (!cumulative) return row
    for (const key in running) running[key] += row[key]
    return { ...running }
  })
  const totals = { ...year, commissionCash: year.firstYearCommission }
  const { ticks, y } = scale(rows, shown)
  const bars = series.slice(0, 2).filter((item) => shown.includes(item.key))
  const payouts = year.schedule.flatMap((row, i) =>
    row.commissionCash ? [months[i].slice(0, 3) + ' ' + money(row.commissionCash)] : [],
  )
  return (
    <div className="pay-page">
      <div className="spread title">
        <div>
          <h1>Payout timeline</h1>
          <p>
            Jan–Dec · {s.reps ? 'Sales reps' : 'Online only'} · {qty(year.customers)} starting{' '}
            {year.customers === 1 ? 'business' : 'businesses'} · {qty(s.annualChurn)}% annual churn at
            renewal
          </p>
        </div>
        <div className="buttons">
          <div className="channels period" role="group" aria-label="Chart period">
            <button aria-pressed={!cumulative} onClick={() => setCumulative(false)}>
              Monthly
            </button>
            <button aria-pressed={cumulative} onClick={() => setCumulative(true)}>
              Cumulative
            </button>
          </div>
          <button className="pay-wide-edit" onClick={edit}>
            <SlidersHorizontal size={14} />
            Edit forecast
          </button>
          <button className="pay-jump" onClick={() => jumpTo(controls)}>
            <SlidersHorizontal size={14} />
            Forecast controls
          </button>
        </div>
      </div>
      <div className="pay-layout">
        <section className="panel pay-panel" ref={chart} tabIndex={-1} aria-label="Payout chart">
          <div className="pay-totals" role="group" aria-label="Year totals and chart series">
            {series.map(({ key, label, color, type }) => {
              const on = shown.includes(key)
              return (
                <button
                  key={key}
                  style={{ '--ink': color }}
                  aria-label={label}
                  aria-pressed={on}
                  disabled={on && shown.length === 1}
                  onClick={() => setShown(on ? shown.filter((k) => k !== key) : [...shown, key])}
                >
                  <span>
                    <i />
                    {label}
                  </span>
                  <strong>{money(totals[key])}</strong>
                  <small>Year total · {type}</small>
                </button>
              )
            })}
          </div>
          <div className="pay-hint">
            <span>{cumulative ? 'Year to date' : 'Monthly'} · USD</span>
            <span>Toggle a series above · Select a month for details</span>
          </div>
          <div className="pay-chart" onPointerLeave={() => preview(null)}>
            {ticks.map((tick) => (
              <div
                key={tick}
                className={'pay-grid' + (tick === 0 ? ' zero' : '')}
                style={{ top: y(tick) + '%' }}
              >
                <span>{axisNumber.format(tick)}</span>
              </div>
            ))}
            <div className="pay-bars">
              {rows.map((row, i) => (
                <div key={i} className={active === i ? 'highlight' : ''}>
                  {bars.map(({ key, color }) => (
                    <i
                      key={key}
                      style={{ '--ink': color, top: y(row[key]) + '%', height: y(0) - y(row[key]) + '%' }}
                    />
                  ))}
                </div>
              ))}
            </div>
            {shown.includes('net') && (
              <>
                <svg viewBox="0 0 1200 100" preserveAspectRatio="none" aria-hidden="true">
                  <polyline
                    points={rows.map((row, i) => i * 100 + 50 + ',' + y(row.net)).join(' ')}
                    vectorEffect="non-scaling-stroke"
                    stroke={series[2].color}
                    strokeWidth="2.5"
                    fill="none"
                    strokeLinejoin="round"
                  />
                </svg>
                {rows.map((row, i) => (
                  <i
                    key={i}
                    className={'profit-dot' + (active === i ? ' current' : '')}
                    style={{ top: y(row.net) + '%', left: ((i + 0.5) / 12) * 100 + '%' }}
                  />
                ))}
              </>
            )}
            <div className="pay-targets" role="group" aria-label="Choose month">
              {rows.map((row, i) => (
                <button
                  key={i}
                  aria-label={months[i]}
                  aria-pressed={selected === i}
                  onPointerEnter={(e) => {
                    if (e.pointerType === 'mouse') preview(i)
                  }}
                  onClick={() => {
                    select(i)
                    preview(null)
                  }}
                  onKeyDown={(e) => {
                    const direction = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0
                    if (direction) {
                      const next = Math.min(11, Math.max(0, i + direction))
                      select(next)
                      preview(null)
                      e.currentTarget.parentNode.children[next].focus()
                    }
                  }}
                >
                  <span>{months[i].slice(0, 3)}</span>
                </button>
              ))}
            </div>
            {hover !== null && (
              <div
                className="pay-tooltip"
                style={{
                  [active < 6 ? 'left' : 'right']:
                    ((active < 6 ? active + 1 : 12 - active) / 12) * 100 + '%',
                }}
              >
                <strong>
                  {months[active]}
                  {cumulative ? ' · YTD' : ''}
                </strong>
                {series
                  .filter((item) => shown.includes(item.key))
                  .map(({ key, label, color }) => (
                    <div key={key}>
                      <span>{label}</span>
                      <b style={{ color }}>{money(rows[active][key])}</b>
                    </div>
                  ))}
              </div>
            )}
          </div>
          {cumulative && (
            <div className="pay-ytd">
              <strong>Through {months[active]}</strong>
              {series.map(({ key, label, color }) => (
                <span key={key}>
                  {label} <b style={{ color }}>{money(rows[active][key])}</b>
                </span>
              ))}
            </div>
          )}
          <MonthDetail row={year.schedule[active]} index={active} select={select} />
          <div className="pay-notes">
            <strong>
              {!year.customers
                ? 'Add businesses in the forecast controls to model contracts.'
                : !s.reps
                  ? 'Online only · No rep commission.'
                  : payouts.length
                    ? 'One rep · ' + payouts.join('  ·  ')
                    : 'No rep payments expected.'}
            </strong>
            <p>
              Contracts start Jan 1 and renew automatically. Only customers who renew pay the next term.
              Revenue shows cash collected, including setup and other monthly income. Net profit spreads
              subscription revenue, card fees and commissions over the paid term. Setup counts once. Month
              details always show that month alone.
            </p>
          </div>
        </section>
        <div
          className="pay-controls"
          ref={controls}
          tabIndex={-1}
          role="region"
          aria-label="Forecast controls"
        >
          <button className="pay-jump link" onClick={() => jumpTo(chart)}>
            ↑ Back to chart
          </button>
          {children}
        </div>
      </div>
    </div>
  )
}
