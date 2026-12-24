import React from 'react'
import {
  ChevronDown,
  Plus,
  Minus,
  X,
  Users,
  SlidersHorizontal,
  AudioLines,
  Phone,
  Database,
  CreditCard,
  Receipt,
  Mail,
} from 'lucide-react'
import { money, qty, tiers, terms, salesTerms, included, vendors } from './model.mjs'

export function NumberBox({ id, label, value, onChange, max = 1000000000, integer = false }) {
  return (
    <input
      id={id}
      type="number"
      aria-label={label}
      min="0"
      max={max}
      step={integer ? 1 : 'any'}
      value={value}
      onFocus={(e) => e.target.select()}
      onChange={(e) => {
        const num = Math.max(0, Math.min(max, Number(e.target.value) || 0))
        onChange(integer ? Math.floor(num) : num)
      }}
    />
  )
}
const termLabel = (term) => (salesTerms.includes(term) ? terms[term][0] + ' months' : term)
function Select({ label, value, options, onChange, display = (value) => value }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map((item) => (
        <option key={item} value={item}>
          {display(item)}
        </option>
      ))}
    </select>
  )
}
function Section({ icon: Icon, title, total, children, show = false }) {
  return (
    <details open={show} className="section">
      <summary>
        <Icon size={16} />
        {title}
        <span>{total}</span>
        <ChevronDown className="chev" size={15} />
      </summary>
      <div className="body">{children}</div>
    </details>
  )
}
export function Bills({ bills, update, actual = false }) {
  function change(i, data) {
    update(bills.map((b, j) => (j === i ? { ...b, ...data } : b)))
  }
  return (
    <>
      {bills.map((b, i) => (
        <div key={i} className="bill">
          <input
            aria-label="Expense name"
            type="text"
            maxLength={80}
            placeholder="Expense name"
            value={b.name}
            onChange={(e) => change(i, { name: e.target.value })}
          />
          <NumberBox label="Bill USD" value={b.amount} onChange={(amount) => change(i, { amount })} />
          <Select
            label="Billing frequency"
            options={['Monthly', 'Annual', 'Once']}
            value={b.period}
            onChange={(period) => change(i, { period })}
          />
          <button aria-label="Remove expense" onClick={() => update(bills.filter((_, j) => j !== i))}>
            <X size={14} />
          </button>
        </div>
      ))}
      <button
        className="link"
        onClick={() => update([...bills, { name: '', amount: 0, period: 'Monthly' }])}
      >
        <Plus size={14} /> Add {actual ? 'actual' : 'forecast'} expense
      </button>
      <p>
        Annual bills are divided by 12. One-time bills apply in full this month. Edits stay in this tab
        until reset or reload.
      </p>
    </>
  )
}
export function ChurnControls({ s, set }) {
  const setRate = (annualChurn) => set({ ...s, annualChurn })
  return (
    <div className="presets churn">
      <label>
        Annual churn %
        <NumberBox label="Annual churn %" max={100} value={s.annualChurn} onChange={setRate} />
      </label>
      <button aria-pressed={s.annualChurn === 6} onClick={() => setRate(6)}>
        6% optimistic
      </button>
      <button aria-pressed={s.annualChurn === 15} onClick={() => setRate(15)}>
        15% conservative
      </button>
    </div>
  )
}
export default function Controls({ s, r, set, showChurn = false }) {
  const termKey = s.reps ? 'sales' : 'online'
  const choices = s.reps ? salesTerms : Object.keys(terms).filter((t) => t.startsWith('Online'))
  const update = (key, value) => {
    const next = { ...s, [key]: value }
    next.reuse = Math.min(next.local + next.toll, next.reuse)
    set(next)
  }
  const change = (i, data) =>
    update(
      'plans',
      s.plans.map((row, j) => (i === j ? { ...row, ...data } : row)),
    )
  const fields = (items) => (
    <div className="fields">
      {Object.entries(items).map(([key, title]) => (
        <label key={key}>
          {title}
          <NumberBox
            label={title}
            value={s[key]}
            onChange={(v) => update(key, v)}
            max={title.endsWith('%') ? 100 : key === 'reuse' ? s.local + s.toll : 1e9}
            integer={
              !title.includes('$') &&
              !title.endsWith('%') &&
              !title.includes('GB') &&
              !title.includes('min')
            }
          />
        </label>
      ))}
    </div>
  )
  const grouped = (...groups) =>
    money(r.costs.filter((c) => groups.includes(c.group)).reduce((a, c) => a + c.total, 0))
  return (
    <aside className="panel">
      <div className="channels" role="group" aria-label="Sales channel">
        {[true, false].map((rep) => (
          <button key={String(rep)} aria-pressed={s.reps === rep} onClick={() => update('reps', rep)}>
            {rep ? 'Sales reps' : 'Online only'}
          </button>
        ))}
      </div>
      {s.reps && (
        <div className="setup">
          <button
            type="button"
            role="switch"
            aria-label="One-time setup fee"
            aria-checked={s.setupEnabled}
            onClick={() => update('setupEnabled', !s.setupEnabled)}
          >
            <i aria-hidden="true" />
            One-time setup fee
            <span>{money(s.setup).replace(/\.00$/, '')} each</span>
          </button>
          {s.setupEnabled && (
            <>
              <div className="fields">
                <label>
                  Fee per business ($)
                  <NumberBox
                    label="Setup fee per business"
                    value={s.setup}
                    onChange={(v) => update('setup', v)}
                  />
                </label>
                <div>
                  <div className="spread">
                    <label htmlFor="setup-count">Charged / {qty(r.initialSales)}</label>
                    <button
                      className="link"
                      aria-pressed={s.setups === null}
                      onClick={() => update('setups', null)}
                    >
                      All
                    </button>
                  </div>
                  <NumberBox
                    id="setup-count"
                    label="Businesses charged"
                    integer
                    max={r.initialSales}
                    value={r.setupCount}
                    onChange={(v) => update('setups', v)}
                  />
                </div>
              </div>
              <small>
                {money(r.setup)} this month · {money(r.setupCardFee)} card fee · Initial sales only, no
                commission
              </small>
            </>
          )}
        </div>
      )}
      <Section title="Customer mix" icon={Users} total={qty(r.customers) + ' businesses'} show>
        <div className="spread subrow">
          <span>
            {s.reps
              ? '20% initial · ' + (s.compensation === 'Revised' ? '10% year 1 renewals' : 'renewals 0%')
              : 'Annual −10% · no promo or setup'}
          </span>
          <select
            aria-label="Set all terms"
            value={s.plans.every((p) => p[termKey] === s.plans[0][termKey]) ? s.plans[0][termKey] : ''}
            onChange={(e) =>
              update(
                'plans',
                s.plans.map((p) => ({ ...p, [termKey]: e.target.value })),
              )
            }
          >
            <option value="" disabled>
              Mixed terms
            </option>
            {choices.map((t) => (
              <option key={t} value={t}>
                All · {termLabel(t)}
              </option>
            ))}
          </select>
        </div>
        {s.reps && <p>All contracts start Jan 1 and renew automatically at the same price and term.</p>}
        <div className="spread presets">
          <span>Min / business</span>
          {[100, 250, 500].map((n) => (
            <button
              key={n}
              aria-pressed={s.plans.every((p) => p.calls * p.duration === n)}
              onClick={() =>
                update(
                  'plans',
                  s.plans.map((p) => ({ ...p, calls: n / 2, duration: 2 })),
                )
              }
            >
              {n}
            </button>
          ))}
        </div>
        <div className="mix labels">
          <span>Plan</span>
          <span>Businesses</span>
          <span>Calls / biz</span>
          <span>Min / call</span>
        </div>
        {s.plans.map((row, i) => {
          const name = tiers[row.tier]
          return (
            <div className="cohort" key={i}>
              <div className="mix">
                <strong>
                  {i < 3 ? (
                    name
                  ) : (
                    <Select
                      label="Additional plan"
                      options={tiers}
                      value={name}
                      onChange={(v) => change(i, { tier: tiers.indexOf(v) })}
                    />
                  )}
                </strong>
                <div className="count">
                  <button
                    aria-label={'Remove one ' + name}
                    disabled={!row.count}
                    onClick={() => change(i, { count: row.count - 1 })}
                  >
                    <Minus size={12} />
                  </button>
                  <NumberBox
                    integer
                    label={name + ' businesses'}
                    value={row.count}
                    onChange={(count) => change(i, { count })}
                  />
                  <button
                    aria-label={'Add one ' + name}
                    onClick={() => change(i, { count: row.count + 1 })}
                  >
                    <Plus size={12} />
                  </button>
                </div>
                <NumberBox
                  integer
                  label={name + ' calls per business'}
                  value={row.calls}
                  onChange={(calls) => change(i, { calls })}
                />
                <NumberBox
                  label={name + ' duration'}
                  value={row.duration}
                  onChange={(duration) => change(i, { duration })}
                />
              </div>
              <div className="spread subrow">
                <span>
                  {money(s.prices[row.tier] * (1 - terms[row[termKey]][1])).replace('.00', '')}/mo ·{' '}
                  {qty(included[row.tier])} min
                </span>
                <Select
                  label={name + ' contract'}
                  options={choices}
                  display={termLabel}
                  value={row[termKey]}
                  onChange={(term) => change(i, { [termKey]: term })}
                />
                {i >= 3 && (
                  <button
                    aria-label="Remove group"
                    onClick={() => set({ ...s, growth: 0, plans: s.plans.filter((_, j) => j !== i) })}
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
            </div>
          )
        })}
        <div className="spread">
          <button
            className="link"
            onClick={() => update('plans', [...s.plans, { ...s.plans[0], count: 1 }])}
          >
            <Plus size={14} /> Split by term
          </button>
          <span className="minor">
            {qty(r.calls)} calls · {qty(r.minutes)} min
          </span>
        </div>
        {showChurn && <ChurnControls s={s} set={set} />}
        <p>
          Presets assume two-minute calls. 250 min is a planning case near a small sample’s 240 min median.
          See Audit trail for sources.
        </p>
      </Section>
      <Section title="Provider plans" icon={SlidersHorizontal} total="Simulation" show>
        <div className="plans">
          {Object.entries(vendors).map(([key, [title, options]]) => (
            <label key={key}>
              <span>{title}</span>
              <Select label={title} value={s[key]} options={options} onChange={(v) => update(key, v)} />
              <b>{key === 'cycle' ? (s.cycle === 'Annual' ? '10×' : '1×') : grouped(key)}</b>
            </label>
          ))}
        </div>
        <p>
          Planned Render compute and Supabase Pro. Workspace, mail and billing tiers are assumptions. See
          Savings for constraints.
        </p>
      </Section>
      <Section title="Prices & revenue" icon={Receipt} total={money(r.revenue)}>
        <div className="fields">
          {tiers.map((name, i) => (
            <label key={name}>
              {name} $ / mo
              <NumberBox
                label={name + ' price'}
                value={s.prices[i]}
                onChange={(v) =>
                  update(
                    'prices',
                    s.prices.map((p, k) => (k === i ? v : p)),
                  )
                }
              />
            </label>
          ))}
        </div>
        {fields({
          overage: 'Extra $ / min',
          collect: 'Overage collected %',
          processed: 'Connected volume $',
          platform: 'Platform fee %',
          miscRevenue: 'Other net revenue $',
        })}
        <p>
          Online annual and 12-month sales save 10%. Six months saves 5%. Three months pays list. Renewals
          retain the selected discount. Other revenue is net of fees.
        </p>
      </Section>
      <Section title="Numbers & call legs" icon={Phone} total={r.numbers + ' lines'}>
        {fields({
          local: 'Existing local',
          toll: 'Existing toll-free',
          perBusiness: 'Lines / business',
          reuse: 'Reusable lines',
          localRate: 'Local $ / line',
          tollRate: 'Toll-free $ / line',
          emergency: 'Emergency addresses',
          outbound: 'Outbound PSTN %',
          tollShare: 'Toll-free inbound %',
          extraMinutes: 'Test / retry min',
          legs: 'Transfer leg min',
          streams: 'Streamed %',
          record: 'Twilio record min',
          stored: 'Stored min',
          conference: 'Participant min',
          transcribe: 'Transcription min',
        })}
        <p>
          Reuse only confirmed available lines. Transfer, test and retry minutes are already rounded. Calls
          use the ceiling of each row’s average duration for Twilio. Agent minutes use duration. Enter
          billed storage after any free tier.
        </p>
      </Section>
      <Section title="Voice & AI usage" icon={AudioLines} total={grouped('voice', 'router', 'other')}>
        {fields({
          llm: 'Agent LLM $ / min',
          nonPhone: 'Web / test agent min',
          burst: 'Burst min %',
          texts: 'Agent texts',
          peak: 'Concurrent calls',
          slots: 'Custom voices',
          clones: 'Pro clones',
          designs: 'Design attempts',
          preview: 'Credits / preview',
          tts: 'Other TTS credits',
          creative: 'Video + other credits',
        })}
        <p>
          One preview charge per design attempt. Include paid retries and transfer speech. Voice capacity is
          shared across products. Agent text is separate from SMS.
        </p>
        {fields({
          portraits: 'Portrait pairs',
          imageRate: '$ / image',
          prompts: 'Prompt requests',
          promptRate: '$ / prompt',
          routerOther: 'Other router use $',
          topup: 'Card top-up $',
          openai: 'Direct OpenAI $',
        })}
        <p>
          Replace the router allowance when itemizing the same requests. Only the fee on one credit purchase
          is added. Direct OpenAI excludes hosted agent models.
        </p>
      </Section>
      <Section
        title="Messages & email"
        icon={Mail}
        total={money(
          r.costs
            .filter((c) => c.group === 'email' || c.label === 'SMS & registration')
            .reduce((a, c) => a + c.total, 0),
        )}
      >
        {fields({
          segments: 'SMS segments',
          carrier: 'Carrier $ / segment',
          failed: 'Failed SMS',
          registration: 'A2P / other SMS $',
          mail: 'Emails / mo',
          peakMail: 'Peak emails / day',
          domains: 'Sending domains',
          mailExtras: 'Email add-ons $',
        })}
      </Section>
      <Section
        title="Cloud & storage"
        icon={Database}
        total={grouped('render', 'workspace', 'database', 'web')}
      >
        {fields({
          bandwidth: 'Render outbound GB',
          builds: 'Builds & workers $',
          seats: 'Extra Vercel seats',
          teamUsage: 'Credit-eligible use $',
          webExtras: 'Other team fees $',
          share: 'Team allocation %',
          db: 'DB disk GB',
          storage: 'Stored files GB',
          egress: 'Uncached GB',
          cached: 'Cached GB',
          mau: 'Active users',
          realtime: 'Realtime messages',
          edge: 'Edge calls',
          dbExtras: 'DB extras $',
        })}
        <p>
          Enter Vercel usage after product allowances, before team credit. Supabase models one project.
          Include additional compute, backups, drains and add-ons separately.
        </p>
      </Section>
      <Section
        title="Payments & referrals"
        icon={CreditCard}
        total={grouped('billing', 'payments', 'sales')}
      >
        {fields({
          card: 'Card fee %',
          transaction: 'Per payment $',
          ...(s.billing === 'Custom' ? { billingPercent: 'Billing rate %' } : {}),
          accounts: 'Active payout accts',
          payouts: 'Payout count',
          payout: 'Payout volume $',
          connect: 'Other fees $',
          rewards: 'Essentials rewards',
          largeRewards: 'Pro / Ultra rewards',
        })}
        <p>
          Only enter platform-paid Connect activity. Count rewards once on eligibility. Use Other fees for
          FX, disputes, refunds or separate invoice fees.
        </p>
      </Section>
      <Section title="Manual expenses" icon={Plus} total={grouped('manual')}>
        <Bills bills={s.manual} update={(v) => update('manual', v)} />
      </Section>
    </aside>
  )
}
