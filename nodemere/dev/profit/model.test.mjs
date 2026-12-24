import { test } from 'node:test'
import assert from 'node:assert/strict'
import { defaults, calculate, yearSummary, threshold, scale, automaticTerms, salesTerms } from './model.mjs'

const close = (x, y) => assert.ok(Math.abs(x - y) < 1e-7, x + ' ≠ ' + y)
const cost = (s, name) => calculate(s).costs.find((row) => row.label === name)
test('forecast offers only new terms and converts legacy renewal selections without modifying the source', () => {
  const s = defaults()
  assert.deepEqual(salesTerms, ['Sales · 3 mo', 'Sales · 6 mo', 'Sales · 12 mo'])
  assert.equal(automaticTerms(s), s)
  Object.assign(s.plans[1], { sales: 'Renew · 6 mo', count: 2 })
  const updated = automaticTerms(s)
  assert.equal(updated.plans[1].sales, 'Sales · 6 mo')
  assert.equal(updated.plans[1].count, 2)
  assert.equal(s.plans[1].sales, 'Renew · 6 mo')
})
test('automatic collection calendar separates rep cash, business cash and accrual profit', () => {
  for (const months of [3, 6, 12]) {
    const s = { ...defaults(), reps: true, compensation: 'Revised' }
    Object.assign(s.plans[1], { count: 1, sales: 'Sales · ' + months + ' mo' })
    const year = yearSummary(s, true)
    const current = yearSummary({ ...s, compensation: 'Current' }, true)
    const dates = year.schedule.flatMap((row, i) => (row.commissionCash ? [i + 1] : []))
    assert.deepEqual(dates, months === 3 ? [1, 4, 7, 10] : months === 6 ? [1, 7] : [1])
    assert.deepEqual(
      current.schedule.flatMap((row, i) => (row.commissionCash ? [i + 1] : [])),
      [1],
    )
    close(
      year.schedule.reduce((n, row) => n + row.net, 0),
      year.net,
    )
    close(
      year.schedule.reduce((n, row) => n + row.commissionCash, 0),
      year.firstYearCommission,
    )
    close(year.collected, year.revenue)
    close(year.schedule[1].collected, 0)
    assert.ok(year.schedule[1].revenue > 0)
    if (months === 6) {
      close(year.schedule[0].collected, 3420)
      close(year.schedule[0].commissionCash, 684)
      close(year.schedule[6].collected, 3420 * Math.sqrt(0.94))
      close(year.schedule[6].commissionCash, 331.5813022472769)
      close(year.firstYearCommission, 1015.5813022472769)
    }
  }
})
test('calendar includes setup only once, keeps other income separate and excludes online commission', () => {
  const s = { ...defaults(), reps: true, compensation: 'Revised', setupEnabled: true, miscRevenue: 30 }
  s.plans[0].count = 1
  const year = yearSummary(s, true)
  close(year.schedule[0].collected, 600 + 499 + 15 + 30)
  close(year.schedule[1].collected, 15 + 30)
  close(year.schedule[0].commissionCash, 120)
  for (const online of ['Online monthly', 'Online annual']) {
    s.plans[0].online = online
    const web = yearSummary({ ...s, reps: false }, true)
    assert.equal(web.schedule.length, 12)
    assert.ok(web.schedule.every((row) => !row.commissionCash && !row.setup))
    close(web.collected, web.revenue)
  }
})
test('yearly summary retains prepaid terms and charges one initial commission across renewals', () => {
  for (const annualChurn of [0, 6]) {
    for (const [months, price] of [
      [3, 600],
      [6, 570],
      [12, 540],
    ]) {
      const s = { ...defaults(), reps: true, annualChurn }
      const pro = s.plans[1]
      Object.assign(pro, { count: 10, sales: 'Sales · ' + months + ' mo' })
      const result = yearSummary(s)
      const retention = (1 - annualChurn / 100) ** (months / 12)
      let expected = 0
      for (let k = 0; k < 12 / months; k++) expected += 10 * price * months * retention ** k
      close(result.revenue, expected)
      close(result.commissionCash, 10 * price * months * 0.2)
      close(result.net, result.revenue - result.total)
      pro.sales = 'Renew · ' + months + ' mo'
      const renewals = yearSummary(s)
      close(renewals.commissionCash, 0)
      close(renewals.revenue, expected)
      close(result.total - renewals.total, result.commissionCash)
    }
  }
})
test('yearly online monthly renews eleven times and online annual stays prepaid through December', () => {
  for (const annualChurn of [0, 6]) {
    const s = { ...defaults(), annualChurn, setupEnabled: true }
    s.plans[1].count = 1
    const online = yearSummary(s)
    const retained = (1 - annualChurn / 100) ** (1 / 12)
    close(
      online.revenue,
      Array.from({ length: 12 }, (_, i) => 600 * retained ** i).reduce((a, b) => a + b),
    )
    close(online.commissionCash, 0)
    s.plans[1].online = 'Online annual'
    const prepaid = yearSummary(s)
    close(prepaid.revenue, 6480)
    close(prepaid.total, calculate(s).total * 12)
    close(prepaid.commissionCash, 0)
  }
})
test('yearly summary includes each one-time fee, reward and manual expense once', () => {
  const s = { ...defaults(), reps: true }
  Object.assign(s.plans[1], { count: 1, sales: 'Sales · 12 mo' })
  const plain = yearSummary(s)
  close(plain.revenue, 6480)
  close(plain.commissionCash, 1296)
  const result = yearSummary({
    ...s,
    setupEnabled: true,
    rewards: 1,
    manual: [
      { period: 'Once', amount: 50 },
      { period: 'Annual', amount: 120 },
      { period: 'Monthly', amount: 2 },
    ],
  })
  close(result.revenue, 6979)
  close(result.total - plain.total, 499 * 0.029 + 100 + 50 + 120 + 24)
  close(result.commissionCash, 1296)
})
test('yearly break-even searches for businesses needed at the start of January', () => {
  const s = { ...defaults(), manual: [{ period: 'Once', amount: 500 }] }
  assert.ok(threshold(s) > 1)
  assert.equal(threshold(s, 'year'), 1)
  s.annualChurn = 100
  assert.ok(threshold(s, 'year') > 1)
})
test('planned hosting, empty portfolio and no private snapshot', () => {
  const s = defaults()
  assert.equal(cost(s, 'Render web').total, 7)
  assert.equal(cost(s, 'Supabase').total, 25)
  assert.equal(calculate(s).revenue, 0)
  assert.equal(calculate(s).net, -54)
  assert.equal(threshold(s), 1)
  assert.equal(calculate({ ...s, render: 'Free', database: 'Free', voice: 'Free' }).total, 0)
})
test('discounted prepaid terms, cash, renewals, setup and channel isolation', () => {
  const s = defaults()
  Object.assign(s, { setupEnabled: true, setup: 50, setups: 1, reps: true })
  const p = s.plans[1]
  p.count = 1
  for (const [term, amount] of [
    [3, 1800],
    [6, 3420],
    [12, 6480],
  ]) {
    p.sales = 'Sales · ' + term + ' mo'
    const r = calculate(s)
    close(r.cash, amount)
    close(r.revenue, amount / term + 50)
    close(r.commissionCash, amount * 0.2)
    close(r.commission, (amount * 0.2) / term)
    close(cost(s, 'Card processing').total, (amount / term + 50) * 0.029 + 0.3 / term)
    p.sales = 'Renew · ' + term + ' mo'
    assert.equal(calculate(s).commissionCash, 0)
    assert.equal(calculate(s).setup, 0)
  }
  p.sales = 'Sales · 6 mo'
  s.reps = false
  assert.equal(calculate(s).revenue, 600)
  p.online = 'Online annual'
  assert.equal(calculate(s).cash, 6480)
  assert.equal(calculate(s).commissionCash, 0)
  assert.equal(calculate(s).revenue, 540)
})
test('one-time setup follows new sales only, with a manual cap and no second transaction', () => {
  const s = { ...defaults(), reps: true }
  s.plans[0].count = 2
  Object.assign(s.plans[1], { count: 1, sales: 'Renew · 6 mo' })
  const base = calculate(s)
  assert.equal(base.setup, 0)
  s.setupEnabled = true
  const r = calculate(s)
  assert.equal(r.setupCount, 2)
  close(r.setup, 998)
  close(r.cash + r.setup, 1200 + 3420 + 998)
  close(r.revenue - base.revenue, 998)
  close(r.total - base.total, 998 * 0.029)
  close(r.net - base.net, 998 * 0.971)
  close(r.commissionCash, base.commissionCash)
  close(scale(s, 6).setup, 499 * 4)
  close(calculate({ ...s, reps: false }).setup, 0)
  close(calculate({ ...s, setups: 1 }).setup, 499)
  close(calculate({ ...s, setups: 0 }).setup, 0)
  close(calculate({ ...s, setups: 8 }).setup, 998)
  close(calculate({ ...s, setupEnabled: false }).net, base.net)
})
test('overages accrue per business and do not consume idle allowances', () => {
  const s = defaults()
  s.plans[0].count = 2
  s.plans[2].count = 1
  assert.equal(calculate(s).over, 30)
  s.plans[0].calls = 1
  s.plans[0].duration = 200.2
  close(calculate(s).over, 0.6)
  s.plans[0].duration = 300
  assert.match(calculate(s).warnings.join(' '), /call stop/)
})
test('growth retains all rented lines and models incremental rentals', () => {
  const s = { ...defaults(), local: 6, toll: 2 }
  assert.equal(scale(s, 0).numbers, 8)
  assert.equal(scale(s, 3).numbers, 11)
  close(scale(s, 3).rented, 9 * 1.15 + 2 * 2.15)
  s.reuse = 2
  s.perBusiness = 2
  assert.equal(scale(s, 1).numbers, 8)
  assert.equal(scale(s, 3).numbers, 12)
  s.plans[0].count = 2
  s.plans[1].count = 3
  close(scale(s, 5).net, calculate(s).net)
  s.localRate = 1000
  assert.equal(threshold(s), null)
})
test('shared creative and agent limits, burst, annual savings and slots', () => {
  const s = { ...defaults(), nonPhone: 275, llm: 0, slots: 14 }
  close(calculate(s).voiceExtra, 0)
  s.creative = 121000
  close(calculate(s).voiceExtra, 22)
  s.burst = 100
  close(calculate(s).voiceExtra, 44)
  close((calculate(s).total - calculate({ ...s, cycle: 'Annual' }).total) * 12, 44)
  assert.match(cost({ ...s, voice: 'Starter' }, 'ElevenLabs').limit, /Insufficient/)
})
test('separate agent duration and rounded phone legs', () => {
  const s = defaults()
  Object.assign(s.plans[0], { count: 1, calls: 3, duration: 1.1 })
  close(calculate(s).agent, 3.3)
  close(cost(s, 'Local & toll-free inbound').total, 6 * 0.0085)
  close(cost(s, 'Media Streams').total, 6 * 0.0044)
})
test('platform revenue excludes merchant volume, manual annual and single fees', () => {
  const s = {
    ...defaults(),
    processed: 1000,
    manual: [
      { name: 'A', period: 'Annual', amount: 120 },
      { name: 'B', period: 'Once', amount: 15 },
    ],
  }
  close(calculate(s).revenue, 30)
  close(calculate(s).total, 79)
  close(cost(s, 'Card processing').total, 0)
})
test('cloud buckets, shared credit, spend warnings and card funding fee', () => {
  const s = {
    ...defaults(),
    email: 'Pro',
    mail: 50001,
    web: 'Pro',
    share: 50,
    teamUsage: 33,
    edge: 2000001,
    realtime: 7000001,
    topup: 5,
  }
  close(cost(s, 'Supabase').total, 25 + 2 + 7.5)
  close(cost(s, 'Resend').total, 20.9)
  close(cost(s, 'Vercel').total, 16.5)
  close(cost(s, 'OpenRouter').total, 0.8)
  assert.match(cost({ ...s, email: 'Free' }, 'Resend').limit, /limit/)
  assert.match(cost({ ...s, database: 'Free' }, 'Supabase').limit, /free/)
})

test('annual churn applies only at renewal boundaries across all tiers and cadences', () => {
  for (const annualChurn of [0, 6, 15, 100]) {
    const retained = 1 - annualChurn / 100
    for (const [term, months] of [
      ['Online monthly', 1],
      ['Online annual', 12],
      ['Sales · 3 mo', 3],
      ['Sales · 6 mo', 6],
      ['Sales · 12 mo', 12],
      ['Renew · 3 mo', 3],
      ['Renew · 6 mo', 6],
      ['Renew · 12 mo', 12],
    ]) {
      const reps = !term.startsWith('Online')
      const s = { ...defaults(), annualChurn, reps }
      for (const row of s.plans) {
        row.count = 100
        row[reps ? 'sales' : 'online'] = term
      }
      const first = calculate(s)
      assert.equal(first.customers, 300)
      close(calculate(s, months).customers, 300)
      const renewal = calculate(s, months + 1)
      close(renewal.customers, 300 * retained ** (months / 12))
      close(renewal.commission, 0)
      close(renewal.cash, first.cash * retained ** (months / 12))
      const year = calculate(s, 13)
      close(year.customers, 300 * retained)
      close(year.sub, first.sub * retained)
      close(year.over, first.over * retained)
      close(year.minutes, first.minutes * retained)
      close(calculate(s, 25).customers, 300 * retained ** 2)
    }
  }
})

test('mixed renewals preserve prepaid coverage and never repeat initial setup or rewards', () => {
  const s = {
    ...defaults(),
    reps: true,
    annualChurn: 15,
    setupEnabled: true,
    rewards: 1,
    manual: [
      { name: 'One off', period: 'Once', amount: 88 },
      { name: 'Year', period: 'Annual', amount: 120 },
    ],
  }
  Object.assign(s.plans[0], { count: 10, sales: 'Sales · 3 mo' })
  Object.assign(s.plans[1], { count: 10, sales: 'Renew · 6 mo' })
  Object.assign(s.plans[2], { count: 10, sales: 'Sales · 12 mo' })
  const first = calculate(s)
  close(first.setup, 20 * 499)
  close(first.commissionCash, (200 * 3 + 990 * 12) * 10 * 0.2)
  close(first.net, calculate({ ...s, annualChurn: 0 }).net)
  close(calculate(s, 2).cash, 0)
  close(calculate(s, 2).commission, first.commission)
  const next = calculate(s, 4)
  close(next.customers, 20 + 10 * 0.85 ** 0.25)
  close(next.commission, 990 * 10 * 0.2)
  close(next.commissionCash + next.setup + next.setupCardFee, 0)
  close(next.costs.find((c) => c.label === 'Partner rewards').total, 0)
  close(
    next.costs.filter((c) => c.group === 'manual').reduce((a, c) => a + c.total, 0),
    10,
  )
  close(calculate(s, 7).customers, 10 + 20 * 0.85 ** 0.5)
  close(calculate(s, 13).commission, 0)
})

test('projected expenses and break-even scale with expected customers but keep inventory', () => {
  const s = { ...defaults(), local: 8, manual: [{ name: 'Rent', period: 'Monthly', amount: 130 }] }
  s.plans[0].count = 10
  const p = calculate(s, 13)
  close(p.numbers, 8 + 9.4)
  close(p.net, p.revenue - p.total)
  assert.ok(p.total < calculate(s).total)
  const high = { ...s, annualChurn: 90 }
  assert.ok(threshold(high, 13) > threshold(s, 13))
  assert.equal(threshold(high), threshold(s))
  assert.equal(threshold({ ...s, annualChurn: 100 }, 13), null)
})

test('Revised pays 10% only on retained subscription renewals within year one', () => {
  const s = { ...defaults(), reps: true }
  assert.equal(s.compensation, 'Current')
  const p = s.plans[1]
  p.count = 1
  for (const [months, upfront, expected] of [
    [3, 360, 883.5911846692766],
    [6, 684, 1015.5813022472769],
    [12, 1296, 1296],
  ]) {
    p.sales = 'Sales · ' + months + ' mo'
    const revised = { ...s, compensation: 'Revised' }
    const a = yearSummary(s),
      b = yearSummary(revised)
    close(a.commissionCash, upfront)
    close(a.firstYearCommission, upfront)
    close(b.commissionCash, upfront)
    close(b.firstYearCommission, expected)
    close(b.renewalCash, expected - upfront)
    close(a.net - b.net, expected - upfront)
    close(a.revenue, b.revenue)
    close(calculate(s).net, calculate(revised).net)
    for (let month = 1; month <= 25; month++) {
      const r = calculate(revised, month)
      const renewal = month > months && month <= 12
      const collected = renewal && (month - 1) % months === 0
      close(r.renewalCash, collected ? r.cash * 0.1 : 0)
      close(r.commissionCash, month === 1 ? upfront : r.renewalCash)
      close(r.commission, month <= months ? r.sub * 0.2 : renewal ? r.sub * 0.1 : 0)
    }
  }
})
test('Revised renewal payout boundaries, exclusions and churn', () => {
  const s = { ...defaults(), reps: true, compensation: 'Revised', setupEnabled: true, annualChurn: 0 }
  Object.assign(s.plans[0], { count: 1, sales: 'Sales · 3 mo', calls: 300 })
  Object.assign(s.plans[1], { count: 1, sales: 'Renew · 6 mo' })
  Object.assign(s.plans[2], { count: 1, sales: 'Sales · 6 mo' })
  const a = yearSummary(s)
  close(a.commissionCash, (600 + 6270) * 0.2)
  close(a.renewalCash, (600 * 3 + 6270) * 0.1)
  close(yearSummary({ ...s, setupEnabled: false }).firstYearCommission, a.firstYearCommission)
  close(yearSummary({ ...s, reps: false }).firstYearCommission, 0)
  close(yearSummary({ ...s, annualChurn: 100 }).renewalCash, 0)
  close(
    yearSummary({ ...s, annualChurn: 99 }).renewalCash,
    60 * (0.01 ** 0.25 + 0.01 ** 0.5 + 0.01 ** 0.75) + 627 * 0.01 ** 0.5,
  )
  close(calculate(s, 13).commission, 0)
  close(calculate(s, 13).commissionCash, 0)
  for (const row of s.plans) row.sales = 'Renew · 3 mo'
  close(yearSummary(s).firstYearCommission, 0)
})
test('Revised affects renewal and yearly break-even but not the first term', () => {
  const s = { ...defaults(), reps: true, annualChurn: 0, manual: [{ period: 'Monthly', amount: 480 }] }
  s.plans[1].count = 1
  const revised = { ...s, compensation: 'Revised' }
  assert.equal(threshold(s), threshold(revised))
  assert.equal(threshold(s, 4), 1)
  assert.equal(threshold(revised, 4), 2)
  assert.equal(threshold(s, 'year'), 1)
  assert.equal(threshold(revised, 'year'), 2)
})
