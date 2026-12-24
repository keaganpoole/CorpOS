export const tiers = ['Essentials', 'Pro', 'Ultra']
export const included = [200, 1000, 2500]
export const caps = [25, 100, 250]
// term, discount, initial sales commission applies
export const terms = {
  'Online monthly': [1, 0],
  'Online annual': [12, 0.1],
  'Sales · 3 mo': [3, 0, true],
  'Sales · 6 mo': [6, 0.05, true],
  'Sales · 12 mo': [12, 0.1, true],
  'Renew · 3 mo': [3, 0],
  'Renew · 6 mo': [6, 0.05],
  'Renew · 12 mo': [12, 0.1],
}
// Legacy renewal rows remain readable by the model, but the forecast always starts with a sale.
export const salesTerms = Object.keys(terms).filter((key) => terms[key][2])
export function automaticTerms(state) {
  if (state.plans.every((p) => salesTerms.includes(p.sales))) return state
  return {
    ...state,
    plans: state.plans.map((p) => ({ ...p, sales: p.sales.replace(/^Renew ·/, 'Sales ·') })),
  }
}
// monthly USD, call minutes, concurrent, custom slots, professional clones, shared credits
export const voices = {
  Free: [0, 15, 4, 3, 0, 10000],
  Starter: [6, 75, 6, 10, 0, 30000],
  Creator: [22, 275, 10, 30, 1, 121000],
  Pro: [99, 1238, 20, 160, 1, 600000],
  Scale: [299, 3738, 30, 660, 3, 1800000],
  Business: [990, 12375, 40, 660, 10, 6000000],
}
export const vendors = {
  voice: ['ElevenLabs', Object.keys(voices)],
  cycle: ['Voice billing', ['Monthly', 'Annual']],
  render: ['Render web', ['Free', '0.5 CPU', '1 CPU']],
  workspace: ['Render workspace', ['Hobby', 'Pro']],
  database: ['Supabase', ['Free', 'Pro Micro', 'Pro Small', 'Pro Medium', 'Team Micro']],
  web: ['Vercel', ['Hobby', 'Pro']],
  email: ['Resend', ['Free', 'Pro', 'Scale']],
  router: ['OpenRouter', ['Standard', 'Business']],
  billing: ['Stripe Billing', ['Volume', 'Annual contract', 'Custom']],
}
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const quantity = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
export const money = (n) => (n == null ? 'Unknown' : currency.format(n))
export const qty = (n) => quantity.format(n)
export const defaults = (snapshot) => ({
  reps: false,
  compensation: 'Current',
  annualChurn: 6,
  outlookMonth: 13,
  processed: 0,
  platform: 3,
  plans: tiers.map((_, i) => ({
    tier: i,
    count: 0,
    online: 'Online monthly',
    sales: 'Sales · 3 mo',
    calls: 125,
    duration: 2,
  })),
  prices: [200, 600, 1100],
  growth: 0,
  overage: 0.3,
  collect: 100,
  setupEnabled: false,
  setup: 499,
  setups: null, // Follow all eligible initial sales until a count is entered.
  miscRevenue: 0,
  voice: 'Creator',
  cycle: 'Monthly',
  render: '0.5 CPU',
  workspace: 'Hobby',
  database: 'Pro Micro',
  web: 'Hobby',
  email: 'Free',
  router: 'Standard',
  billing: 'Volume',
  card: 2.9,
  transaction: 0.3,
  billingPercent: 0.7,
  payout: 0,
  accounts: 0,
  payouts: 0,
  connect: 0,
  rewards: 0,
  largeRewards: 0,
  local: 0,
  toll: 0,
  emergency: 0,
  perBusiness: 1,
  reuse: 0,
  localRate: 1.15,
  tollRate: 2.15,
  outbound: 0,
  tollShare: 0,
  legs: 0,
  streams: 100,
  extraMinutes: 0,
  record: 0,
  stored: 0,
  conference: 0,
  transcribe: 0,
  segments: 0,
  carrier: 0,
  registration: 0,
  failed: 0,
  llm: 0.035,
  nonPhone: 0,
  burst: 0,
  texts: 0,
  slots: 0,
  clones: 0,
  peak: 1,
  designs: 0,
  preview: 350,
  tts: 0,
  creative: 0,
  portraits: 0,
  imageRate: 0,
  prompts: 0,
  promptRate: 0,
  routerOther: 0,
  topup: 0,
  openai: 0,
  bandwidth: 0,
  builds: 0,
  teamUsage: 0,
  seats: 0,
  share: 100,
  webExtras: 0,
  db: 0,
  storage: 0,
  egress: 0,
  cached: 0,
  mau: 0,
  realtime: 0,
  edge: 0,
  dbExtras: 0,
  mail: 0,
  peakMail: 0,
  domains: 1,
  mailExtras: 0,
  manual: [],
  ...snapshot?.defaults,
})
const excess = (x, limit) => Math.max(0, x - limit)
const buckets = (x, limit, size) => Math.ceil(excess(x, limit) / size)
// Month 1 is the paid snapshot. Month 13 begins after twelve months have elapsed.
export function calculate(s, month = 1) {
  const elapsed = month - 1
  const costs = [],
    warnings = []
  function cost(group, label, base, usage, detail, limit = '') {
    const row = { group, label, base, usage, total: base + usage, detail, limit }
    costs.push(row)
    if (limit) warnings.push(label + ' · ' + limit)
    return row
  }
  let customers = 0,
    sub = 0,
    cash = 0,
    commission = 0,
    commissionCash = 0,
    renewalCash = 0,
    calls = 0,
    minutes = 0,
    units = 0
  let over = 0,
    transactions = 0,
    rounded = 0,
    initialSales = 0
  for (const { tier, count: starts, sales, online, calls: freq, duration } of s.plans) {
    if (!starts) continue
    const term = s.reps ? sales : online
    const [months, discount, initial] = terms[term]
    const renewals = Math.floor(elapsed / months)
    const retention = (1 - s.annualChurn / 100) ** (months / 12)
    const count = starts * retention ** renewals
    if (!count) continue
    const monthly = s.prices[tier] * (1 - discount) * count
    customers += count
    sub += monthly
    if (elapsed % months === 0) cash += monthly * months
    // Only new rep-led deals have a known first year. Manual renewal rows are established accounts.
    // Recognize each commission over its term and pay it once on the expected collection date.
    if (s.reps && initial && elapsed < 12) {
      const rate = !renewals ? 0.2 : s.compensation === 'Revised' ? 0.1 : 0
      commission += monthly * rate
      if (elapsed % months === 0) {
        const payout = monthly * months * rate
        commissionCash += payout
        if (renewals) renewalCash += payout
        else initialSales += count
      }
    }
    if (monthly) transactions += count / months
    calls += count * freq
    minutes += count * freq * duration
    rounded += count * freq * Math.ceil(duration)
    units += count * included[tier]
    const charge = Math.ceil(excess(Math.round(freq * duration * 60), included[tier] * 60) / 60) * s.overage
    over += (charge * count * s.collect) / 100
    if (charge >= caps[tier])
      warnings.push(
        tiers[tier] +
          ' · overage reaches the ' +
          money(caps[tier]) +
          ' call stop. Check delivery and collections.',
      )
  }
  const setupCount = s.reps && s.setupEnabled ? Math.min(s.setups ?? initialSales, initialSales) : 0
  const setup = s.setup * setupCount
  // Bundled with the subscription, so only the percentage fee is incremental.
  const setupCardFee = (setup * s.card) / 100
  const platform = (s.processed * s.platform) / 100
  const otherRevenue = over + setup + s.miscRevenue + platform
  const revenue = sub + otherRevenue
  const inventory = s.local + s.toll
  const added = excess(customers * s.perBusiness, Math.min(inventory, s.reuse))
  const numbers = inventory + added
  const rented = (s.local + added) * s.localRate + s.toll * s.tollRate
  cost(
    'phone',
    'Twilio numbers',
    rented,
    0,
    qty(s.local + added) +
      ' local × ' +
      money(s.localRate) +
      ' + ' +
      qty(s.toll) +
      ' toll-free × ' +
      money(s.tollRate) +
      ' · ' +
      qty(added) +
      ' new',
  )
  cost(
    'phone',
    'Emergency addresses',
    s.emergency * 0.75,
    0,
    s.emergency + ' × $0.75 · check assignment',
    s.emergency > numbers ? 'More addresses than lines' : '',
  )
  const pstn = rounded + s.extraMinutes
  const out = (pstn * s.outbound) / 100
  const toll = ((pstn - out) * s.tollShare) / 100
  const local = pstn - out - toll
  cost(
    'phone',
    'Local & toll-free inbound',
    0,
    local * 0.0085 + toll * 0.022,
    qty(local) + ' × $0.0085 + ' + qty(toll) + ' × $0.022',
  )
  cost(
    'phone',
    'Outbound & transfers',
    0,
    (out + s.legs) * 0.014,
    qty(out) + ' + ' + qty(s.legs) + ' extra leg min × $0.014',
    out && s.plans.some((p) => p.tier === 0 && p.count)
      ? 'Essentials restricts outbound calls. Check allocation.'
      : '',
  )
  cost(
    'phone',
    'Media Streams',
    0,
    ((pstn * s.streams) / 100) * 0.0044,
    qty((pstn * s.streams) / 100) + ' billed min × $0.0044',
  )
  cost(
    'phone',
    'Recording & storage',
    0,
    s.record * 0.0025 + s.stored * 0.0005,
    qty(s.record) + ' × $0.0025 + ' + qty(s.stored) + ' stored × $0.0005',
  )
  cost(
    'phone',
    'Conference & transcription',
    0,
    s.conference * 0.0018 + s.transcribe * 0.05,
    'Participant minutes × $0.0018 + transcription × $0.05',
  )
  cost(
    'phone',
    'SMS & registration',
    s.registration,
    s.segments * (0.0083 + s.carrier) + s.failed * 0.001,
    qty(s.segments) + ' segments + carrier and failed fees',
  )
  const [fee, quota, concurrent, slots, clones, credits] = voices[s.voice]
  const annual = s.cycle === 'Annual'
  const voiceBase = annual ? (fee * 10) / 12 : fee
  const agent = minutes + s.extraMinutes + s.nonPhone
  const voiceSpend = agent * (0.08 * (1 + s.burst / 100) + s.llm) + s.texts * 0.01
  const creative = s.designs * s.preview + s.tts + s.creative
  // One pool. Convert non-call credits to a proportional share of the published call allowance.
  const demand = voiceSpend / 0.08 + (creative / credits) * quota
  const voiceExtra = excess(demand, quota) * 0.08
  const limits = []
  if (!fee) limits.push('Non-commercial')
  if (slots < s.slots || clones < s.clones) limits.push('Insufficient voice slots or clones')
  if (s.peak > concurrent)
    limits.push(s.peak > concurrent * 3 ? 'Above burst limit' : 'Set expected burst share')
  if (voiceExtra) limits.push('Needs funded top-ups or eligible overage')
  cost(
    'voice',
    'ElevenLabs',
    voiceBase,
    voiceExtra,
    s.voice +
      ' · ' +
      qty(quota) +
      ' min or ' +
      qty(credits) +
      ' credits · ' +
      concurrent +
      ' concurrent · ' +
      slots +
      ' slots / ' +
      clones +
      ' PVC' +
      (annual ? ' · ' + money(fee * 10) + ' upfront' : ''),
    limits.join(' · '),
  )
  const routerUse = 2 * s.portraits * s.imageRate + s.prompts * s.promptRate + s.routerOther
  const purchaseFee = s.topup
    ? Math.max(s.topup * (s.router === 'Business' ? 0.08 : 0.055), s.router === 'Standard' ? 0.8 : 0)
    : 0
  cost(
    'router',
    'OpenRouter',
    0,
    routerUse + purchaseFee,
    s.router +
      ' · ' +
      qty(s.portraits * 2) +
      ' images + ' +
      qty(s.prompts) +
      ' text requests + other use & purchase fee',
    (s.portraits && !s.imageRate) || (s.prompts && !s.promptRate) ? 'Missing preset price' : '',
  )
  cost('other', 'OpenAI direct', 0, s.openai, 'Only direct API charges outside agent and router meters')
  const cpu = {
    Free: [0, '0.1 CPU · 512 MB'],
    '0.5 CPU': [7, '0.5 CPU · 512 MB'],
    '1 CPU': [25, '1 CPU · 2 GB'],
  }[s.render]
  cost('render', 'Render web', cpu[0], 0, cpu[1], cpu[0] ? '' : 'Sleeps after 15 idle minutes')
  const hobby = s.workspace === 'Hobby'
  cost(
    'workspace',
    'Render workspace',
    hobby ? 0 : 25,
    excess(s.bandwidth, hobby ? 5 : 25) * 0.15 + s.builds,
    s.workspace + ' · ' + (hobby ? 5 : 25) + ' GB, then $0.15/GB + builds',
  )
  const free = s.database === 'Free'
  const dbPlan = { Free: 0, 'Pro Micro': 25, 'Pro Small': 30, 'Pro Medium': 75, 'Team Micro': 599 }[
    s.database
  ]
  const dbEx =
    excess(s.storage, 100) * 0.0213 +
    excess(s.db, 8) * 0.125 +
    excess(s.egress, 250) * 0.09 +
    excess(s.cached, 250) * 0.03 +
    excess(s.mau, 100000) * 0.00325 +
    buckets(s.realtime, 5e6, 1e6) * 2.5 +
    buckets(s.edge, 2e6, 1e6) * 2
  const dbBlock =
    s.storage > 1 ||
    s.db > 0.5 ||
    s.egress > 5 ||
    s.cached > 5 ||
    s.mau > 50000 ||
    s.realtime > 2e6 ||
    s.edge > 500000
  cost(
    'database',
    'Supabase',
    dbPlan,
    free ? 0 : dbEx + s.dbExtras,
    s.database +
      (free ? ' · 500 MB database, 1 GB files, may pause' : ' · 8 GB disk, 100 GB files, 250 GB egress'),
    free && (dbBlock || s.dbExtras) ? 'Exceeds free scope' : !free && dbEx ? 'Check spend cap' : '',
  )
  const pro = s.web === 'Pro'
  cost(
    'web',
    'Vercel',
    pro ? (20 * (1 + s.seats) * s.share) / 100 : 0,
    pro ? ((excess(s.teamUsage, 20) + s.webExtras) * s.share) / 100 : 0,
    pro ? 'Pro · $20 credit shared by team · ' + s.share + '% allocated' : 'Hobby · personal use only',
    pro ? '' : 'Commercial use requires review',
  )
  const [mailBase, mailCap, domains] = {
    Free: [0, 3000, 3],
    Pro: [20, 50000, 10],
    Scale: [90, 100000, 1000],
  }[s.email]
  const mailOver = buckets(s.mail, mailCap, 1000)
  cost(
    'email',
    'Resend',
    mailBase,
    mailBase ? mailOver * 0.9 + s.mailExtras : 0,
    s.email + ' · ' + qty(mailCap) + ' emails · ' + domains + ' domains',
    s.domains > domains
      ? 'Check domain add-on'
      : !mailBase && (s.peakMail > 100 || mailOver || s.mailExtras)
        ? 'Free limit exceeded'
        : mailOver
          ? 'Enable transactional overages'
          : '',
  )
  const volume = sub + over
  cost(
    'payments',
    'Card processing',
    0,
    (volume * s.card) / 100 + transactions * s.transaction + setupCardFee,
    s.card + '% + ' + money(s.transaction) + ' per subscription payment',
  )
  const contract = s.billing === 'Annual contract'
  cost(
    'billing',
    'Stripe Billing',
    contract ? 620 : 0,
    contract
      ? excess(volume, 100000) * 0.0067
      : (volume * (s.billing === 'Custom' ? s.billingPercent : 0.7)) / 100,
    contract
      ? 'Annual commitment · $100k/mo included, then 0.67%'
      : (s.billing === 'Custom' ? s.billingPercent : 0.7) + '% of subscription volume',
  )
  cost(
    'payments',
    'Connect payouts',
    0,
    s.accounts * 2 + s.payouts * 0.25 + s.payout * 0.0025 + s.connect,
    'Platform-priced payouts only + adjustments',
  )
  cost(
    'sales',
    'Sales commission',
    0,
    commission,
    s.compensation + ' · ' + money(commissionCash) + ' due on collections this month',
  )
  cost(
    'sales',
    'Partner rewards',
    0,
    elapsed ? 0 : s.rewards * 100 + s.largeRewards * 200,
    'Eligible events only · $100 Essentials / $200 Pro or Ultra',
  )
  for (const bill of s.manual) {
    const amount = bill.amount / (bill.period === 'Annual' ? 12 : 1)
    const once = bill.period === 'Once'
    if (once && elapsed) continue
    cost(
      'manual',
      bill.name || 'Manual expense',
      once ? 0 : amount,
      once ? amount : 0,
      bill.period + ' · ' + money(bill.amount),
    )
  }
  const fixed = costs.reduce((n, r) => n + r.base, 0)
  const usage = costs.reduce((n, r) => n + r.usage, 0)
  return {
    customers,
    revenue,
    sub,
    cash,
    collected: cash + otherRevenue,
    initialSales,
    setupCount,
    setup,
    setupCardFee,
    platform,
    commissionCash,
    renewalCash,
    commission,
    over,
    calls,
    minutes,
    units,
    numbers,
    added,
    rented,
    agent,
    voiceSpend,
    creative,
    demand,
    quota,
    voiceExtra,
    voiceBase,
    costs,
    fixed,
    usage,
    total: fixed + usage,
    net: revenue - fixed - usage,
    warnings,
  }
}

// Keep January's upfront payout separate from subsequent collections and recognized expense.
export function yearSummary(s, includeSchedule = false) {
  const january = calculate(s)
  const { customers, initialSales, commissionCash } = january
  const schedule = []
  let revenue = 0,
    total = 0,
    collected = 0
  let renewalCash = 0
  for (let month = 1; month <= 12; month++) {
    const result = month === 1 ? january : calculate(s, month)
    if (includeSchedule) schedule.push(result)
    revenue += result.revenue
    collected += result.collected
    total += result.total
    renewalCash += result.renewalCash
  }
  return {
    schedule,
    collected,
    customers,
    initialSales,
    commissionCash,
    renewalCash,
    firstYearCommission: commissionCash + renewalCash,
    revenue,
    total,
    net: revenue - total,
  }
}

// Preserve the mix with largest-remainder rounding. At zero, grow the chosen row.
function scaledState(s, n) {
  const total = s.plans.reduce((sum, p) => sum + p.count, 0)
  const parts = s.plans.map((p, i) => (total ? (p.count * n) / total : i === s.growth ? n : 0))
  const counts = parts.map(Math.floor)
  const order = parts.map((x, i) => [i, x - counts[i]]).sort((a, b) => b[1] - a[1])
  for (let i = 0, left = n - counts.reduce((a, b) => a + b, 0); i < left; i++) counts[order[i][0]]++
  return { ...s, plans: s.plans.map((p, i) => ({ ...p, count: counts[i] })) }
}
export function scale(s, n, month = 1) {
  return calculate(scaledState(s, n), month)
}
export function threshold(s, period = 1) {
  const measure = period === 'year' ? yearSummary : (state) => calculate(state, period)
  for (let n = 0; n <= 1000; n++) if (measure(scaledState(s, n)).net >= -1e-8) return n
  return null
}
