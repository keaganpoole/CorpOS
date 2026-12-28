import React from 'react';
import {
  BriefcaseBusiness, ChevronLeft, ChevronRight, ContactRound, CreditCard, Flag, Headset,
  Layers, Lightbulb, MessageSquareText, Mountain, Star, UserRound,
} from 'lucide-react';
import devinAvatar from '../assets/offer/devin.png';
import './OfferPage.css';

// Base subscription prices in dollars. Rep-assisted discounts are set by contract term.
const products = [
  { name: 'Essentials', monthly: 200 },
  { name: 'Pro', monthly: 600 },
  { name: 'Ultra', monthly: 1100 },
];
const initialRate = 25;
const renewalRate = 5;
const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 0,
});
const dollarsAndCents = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 2,
});
const money = (value) => (Number.isInteger(value) ? dollars : dollarsAndCents).format(value);

const rates = [
  { label: 'Initial subscription', value: `${initialRate}%` },
  { label: 'First-year renewals', value: `${renewalRate}%` },
];

const terms = [
  { months: 3, discount: 0 },
  { months: 6, discount: 5 },
  { months: 12, discount: 10 },
].map(({ months, discount }) => {
  const renewals = [];
  for (let month = 1 + months; month <= 12; month += months) renewals.push(month);
  return { months, discount, renewals };
});

const discountLabel = ({ discount }) => discount ? `${discount}% off` : 'Full price';
const renewalLabel = ({ renewals }) => renewals.length === 0 ? 'No first-year renewal'
  : `Renews in month${renewals.length > 1 ? 's' : ''} ${renewals.join(', ')}`;
const assumption = 'First-year earnings assume every renewal is collected at the same price and term.';
const eligibility = 'Only renewals collected before the first anniversary of the customer’s first paid subscription qualify. Renewing never extends that period.';
const exclusions = 'Setup fees and overages earn no commission. Upgrades, added seats and new products follow separate expansion rules.';

function TermLabel({ term }) {
  return (
    <>
      {term.months} months <span className="offer-discount">{discountLabel(term)}</span>
      <small>{renewalLabel(term)}</small>
    </>
  );
}

function payoutFor(monthly, { months, discount, renewals }) {
  const prepaid = monthly * months * (100 - discount) / 100;
  const initial = prepaid * initialRate / 100;
  const renewal = prepaid * renewalRate / 100;
  const total = initial + renewals.length * renewal;
  const formula = `${money(initial)} initial` + (renewals.length ? ` + ${renewals.length} × ${money(renewal)}` : '');
  return { prepaid, initial, renewal, total, formula };
}

function CommissionExample({ monthly, term }) {
  const { total, formula } = payoutFor(monthly, term);
  return (
    <td>
      <div className="offer-mobile-term" aria-hidden="true"><TermLabel term={term} /></div>
      <div className="offer-payout">
        <strong>{money(total)}</strong>
        <span>{formula}</span>
      </div>
    </td>
  );
}

function PlanTable() {
  return (
    <table className="offer-table" aria-label="Commission Breakdown by product and contract term">
      <thead>
        <tr>
          <th scope="col">Plan<small>List price</small></th>
          {terms.map((term) => (
            <th key={term.months} scope="col"><TermLabel term={term} /></th>
          ))}
        </tr>
      </thead>
      <tbody>
        {products.map(({ name, monthly }) => (
          <tr key={name}>
            <th scope="row">{name}<small>{money(monthly)}/month</small></th>
            {terms.map((term) => (
              <CommissionExample key={term.months} monthly={monthly} term={term} />
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function PlanConditions() {
  return (
    <footer className="offer-conditions">
      <section>
        <h3>Commission-only role</h3>
        <p>Follow up on company leads, close contracts for 3, 6 or 12 months, and support customer success.</p>
      </section>
      <section>
        <h3>Earnings and payroll</h3>
        <p>You earn commission on subscription payments collected after discounts. Unpaid invoices earn nothing. We pay through standard payroll. {exclusions}</p>
      </section>
      <section>
        <h3>Renewal eligibility</h3>
        <p>{eligibility}</p>
      </section>
      <section>
        <h3>Uncapped earnings</h3>
        <p>Your earning potential grows with every successful sale, without a commission ceiling.</p>
      </section>
    </footer>
  );
}

function ComparisonHeading({ children, showAssumption = true }) {
  return (
    <div className="offer-comparison-heading">
      <div>
        <h2>Commission Breakdown</h2>
        {showAssumption && <p>{assumption}</p>}
      </div>
      {children}
    </div>
  );
}

function ContractComparison() {
  return (
    <section className="offer-contracts">
      <ComparisonHeading>
        <dl>{rates.map(({ label, value }) => (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}</dl>
      </ComparisonHeading>
      <div className="offer-contract-grid">
        {terms.map((term) => (
          <article key={term.months}>
            <header>
              <h3><b>{term.months}</b> months</h3>
              <span>{discountLabel(term)}</span>
              <p>{renewalLabel(term)}</p>
            </header>
            {products.map(({ name, monthly }) => {
              const { formula, total } = payoutFor(monthly, term);
              return (
                <section key={name} className="offer-contract-quote">
                  <h4>{name} <small>{money(monthly)}/mo</small></h4>
                  <strong>{money(total)}</strong>
                  <span>{formula}</span>
                </section>
              );
            })}
          </article>
        ))}
      </div>
    </section>
  );
}

// Show only months with a possible commission. Month 1 is the initial purchase.
const paymentMonths = [...new Set([1, ...terms.flatMap((term) => term.renewals)])].sort((a, b) => a - b);

function PaymentCells({ monthly, term }) {
  const { initial, renewal, total } = payoutFor(monthly, term);
  return (
    <>
      {paymentMonths.map((month) => (
        <td key={month}>
          <span>Month {month}</span>
          {month === 1 ? money(initial) : term.renewals.includes(month) ? money(renewal) : '—'}
        </td>
      ))}
      <td><span>Year 1 max</span>{money(total)}</td>
    </>
  );
}

function ScheduleMatrix() {
  const plans = [...products].reverse();
  return (
    <table className="offer-matrix" aria-label="First-year commission by contract and product">
      <thead>
        <tr>
          <th rowSpan={2} scope="col">Contract</th>
          {plans.map(({ name, monthly }) => (
            <th key={name} colSpan={paymentMonths.length + 1} scope="colgroup">
              {name} <span>{money(monthly)}/month</span>
            </th>
          ))}
        </tr>
        <tr>
          {plans.map(({ name }) => (
            <React.Fragment key={name}>
              {paymentMonths.map(month => <th key={month} scope="col">Month {month}</th>)}
              <th scope="col">Year 1 max</th>
            </React.Fragment>
          ))}
        </tr>
      </thead>
      <tbody>
        {terms.map(term => (
          <tr key={term.months}>
            <th scope="row">{term.months} months <small>{discountLabel(term)}</small></th>
            {plans.map(({ name, monthly }) => <PaymentCells key={name} monthly={monthly} term={term} />)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ProductSchedule({ matrix = false, compactTerms = false, waveHeaders = false }) {
  return (
    <section className="offer-schedule">
      <ComparisonHeading showAssumption={false}>
        <div className="offer-month-key">
          <span>{initialRate}% on initial sales</span>
          <span>{renewalRate}% on eligible renewals</span>
        </div>
      </ComparisonHeading>
      {matrix && <ScheduleMatrix />}
      {[...products].reverse().map(({ name, monthly }) => (
        <article key={name}>
          <header>
            <h3>{waveHeaders ? <><span className="offer-plan-family-brand">Nodemere</span>{" "}<span className="offer-plan-family-tier">{name}</span></> : name}</h3>
            <p>{money(monthly)}/month</p>
            {waveHeaders && <svg className="offer-plan-header-waves" viewBox="0 0 525 525" preserveAspectRatio="none" aria-hidden="true">
              {Array.from({ length: 16 }, (_, i) => {
                const y = i * 5.4;
                return <path key={i} d={'M -10 ' + (480 + y) + ' C 80 ' + (438 + y) + ' 146 ' + (445 + y) + ' 221 ' + (480 + y) + ' C 314 ' + (529 + y) + ' 381 ' + (530 + y) + ' 535 ' + (409 + y)} />;
              })}
            </svg>}
          </header>
          <table aria-label={`${name} commission by collection month`}>
            <thead>
              <tr>
                <th scope="col">Contract</th>
                {paymentMonths.map((month) => <th key={month} scope="col">Month {month}</th>)}
                <th scope="col">Year 1 max</th>
              </tr>
            </thead>
            <tbody>
              {terms.map((term) => (
                <tr key={term.months}>
                  <th scope="row">{term.months} months <small>{discountLabel(term)}</small></th>
                  <PaymentCells monthly={monthly} term={term} />
                </tr>
              ))}
            </tbody>
          </table>
        </article>
      ))}
      {compactTerms ? (
        <p className="offer-schedule-note offer-market-a-terms">Uncapped, commission-only earnings are paid through standard payroll on subscription payments collected after discounts. First-year totals assume renewals at the same price and term, collected before the first anniversary of the customer's first paid subscription. Setup fees and overages earn no commission; expansion rules apply to upgrades, added seats and new products. Reps follow up on company leads, close contracts and support customer success.</p>
      ) : <p className="offer-schedule-note">{assumption} A dash means no commission is due that month.</p>}
    </section>
  );
}

const maxPayout = Math.max(...products.flatMap(({ monthly }) => terms.map((term) => payoutFor(monthly, term).total)));

function CommissionJourney() {
  return (
    <section className="offer-journey">
      <ol aria-label="Commission stages">
        <li><b>{initialRate}%</b> Initial purchase</li>
        <li><b>{renewalRate}%</b> First-year renewals</li>
        <li><b>0%</b> From month 13</li>
      </ol>
      <ComparisonHeading>
        <div className="offer-bar-key"><span>Initial commission</span><span>Renewal commission</span></div>
      </ComparisonHeading>
      {terms.map((term) => (
        <article key={term.months}>
          <h3><TermLabel term={term} /></h3>
          <ul>
            {products.map(({ name, monthly }) => {
              const { formula, initial, total } = payoutFor(monthly, term);
              return (
                <li key={name}>
                  <h4>{name} <small>{money(monthly)}/mo</small></h4>
                  <div className="offer-bar" aria-hidden="true">
                    <i style={{ width: `${100 * initial / maxPayout}%` }} />
                    <i style={{ width: `${100 * (total - initial) / maxPayout}%` }} />
                  </div>
                  <span>{formula}</span>
                  <strong>{money(total)}</strong>
                </li>
              );
            })}
          </ul>
        </article>
      ))}
    </section>
  );
}

const compactLayouts = ['Duet', 'Panorama', 'Briefing'];
const devinLayouts = ['Duet A', 'Duet B', 'Duet C'];
const marketLayouts = ['Market A', 'Market B', 'Market C'];
const offerFinishes = { 'Market E': 'graphite', 'Market F': 'satin', 'Market G': 'mineral', 'Market H': 'midnight' };
const layouts = ['Stacked', 'Products', ...compactLayouts, ...devinLayouts, ...marketLayouts, 'Market D', ...Object.keys(offerFinishes)];
const comparisons = { Stacked: ProductSchedule, Contracts: ContractComparison, Products: ProductSchedule, Journey: CommissionJourney };


const marketMetrics = [
  {
    label: 'Nodemere Pro', value: '$42K', tag: 'Wages ↑22% since 2020',
    detail: 'Estimated annual savings over full-time receptionist compensation',
    source: 'BLS wages & benefits (2025–26); estimated annual costs $7,200 vs. $49,200.',
    url: 'https://www.bls.gov/news.release/ocwage.t01.htm',
  },
  {
    label: 'AI receptionists', value: '28%', tag: '$31B market by 2035 (forecast)',
    detail: 'Forecast annual growth in the AI receptionist market',
    source: 'Market.us, AI receptionist market (27.8%, to 2035); Grand View Research software/services (2027–35). Forecasts.',
    url: 'https://market.us/report/ai-receptionist-market/',
  },
  {
    label: 'Voice AI market', value: '39%', tag: '2026 funding ↑67% vs. 2025',
    detail: 'Forecast annual growth in the AI voice agent market',
    source: 'Grand View Research voice agents (2026–33) and software/services (2027–35). Forecasts.',
    url: 'https://www.grandviewresearch.com/industry-analysis/ai-voice-agents-market-report',
  },
];

function MarketAHorizontalCallouts() {
  return (
    <section className="offer-market offer-market-horizontal" aria-label="Market opportunity">
      <h2>Market Opportunity</h2>
      <div className="offer-market-horizontal-grid">
        {marketMetrics.map(({ label, value, detail }) => (
          <article className="offer-market-horizontal-card" key={label}>
            <div className="offer-market-horizontal-stat">
              <h3>{label}</h3>
              <strong>{value}</strong>
            </div>
            <p>{detail}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

function MarketCallouts() {
  return (
    <section className="offer-market" aria-label="Market opportunity">
      <h2>Market Opportunity</h2>
      <div className="offer-market-grid">
        {marketMetrics.map(({ label, value, tag, detail, source, url }) => (
          <article className="offer-market-card" key={label}>
            <div className="offer-market-artwork">
              <header className="offer-market-top"><h3>{label}</h3><span>{tag}</span></header>
              <strong className="offer-market-value">{value}</strong>
              <p>{detail}</p>
              <small><a href={url} target="_blank" rel="noreferrer">{source}</a></small>
              <svg className="offer-market-wave" viewBox="0 0 525 525" aria-hidden="true">
                {Array.from({ length: 22 }, (_, i) => {
                  const y = i * 2.35;
                  return <path key={i} d={`M -15 ${484 + y} C 80 ${447 + y} 133 ${441 + y} 218 ${481 + y} C 324 ${537 + y} 359 ${500 + y} 537 ${429 + y}`} />;
                })}
              </svg>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function LayoutPicker({ index, onStep }) {
  React.useEffect(() => {
    const handleArrow = (event) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
      event.preventDefault();
      onStep(event.key === 'ArrowRight' ? 1 : -1);
    };
    window.addEventListener('keydown', handleArrow);
    return () => window.removeEventListener('keydown', handleArrow);
  }, [onStep]);

  return (
    <div className="offer-picker" role="group" aria-label="Document layout" aria-roledescription="carousel">
      <button type="button" aria-label="Previous layout" aria-keyshortcuts="ArrowLeft" onClick={() => onStep(-1)}>
        <ChevronLeft aria-hidden="true" />
      </button>
      <span role="status" aria-atomic="true">
        {layouts[index]} <small>{index + 1} / {layouts.length}</small>
      </span>
      <button type="button" aria-label="Next layout" aria-keyshortcuts="ArrowRight" onClick={() => onStep(1)}>
        <ChevronRight aria-hidden="true" />
      </button>
    </div>
  );
}

export default function OfferPage() {
  const [index, setIndex] = React.useState(() => layouts.indexOf('Market E'));
  const layout = layouts[index];
  const offerFinish = offerFinishes[layout];
  const singleColumn = layout === 'Market D' || !!offerFinish;
  const marketVariant = singleColumn ? 'Market A' : marketLayouts.includes(layout) ? layout : null;
  const devinVariant = devinLayouts.includes(layout) ? layout : marketVariant ? 'Duet A' : null;
  const compact = compactLayouts.includes(layout) || !!devinVariant;
  const Comparison = compact ? ProductSchedule : comparisons[layout];
  const step = React.useCallback((delta) => {
    setIndex((current) => (current + delta + layouts.length) % layouts.length);
  }, []);

  return (
    <main className="offer-page" data-layout={devinVariant ? "Duet" : layout} data-devin-variant={devinVariant || undefined} data-market-variant={marketVariant || undefined} data-single-column={singleColumn || undefined} data-offer-finish={offerFinish || undefined} data-compact={compact || undefined}>
      <div className="offer-plan">
        <header className="offer-header">
          <div className="offer-title">
            <span>Nodemere</span>
            <h1>Sales Compensation &amp; Benefits</h1>
          </div>
          <LayoutPicker index={index} onStep={step} />
        </header>

        {marketVariant && (
          <section className="offer-market-intro" aria-labelledby="offer-overview-heading">
            <h2 id="offer-overview-heading">{singleColumn ? "Sell the future with us." : "Overview"}</h2>
            {singleColumn ? (<p>The AI receptionist market is still in its early stages, and the opportunity ahead is enormous. Nodemere is at the forefront of this emerging industry, giving sales professionals the opportunity to capitalize on its growth{offerFinish === 'graphite' ? ' with potential earnings of ' : ' and earn '}<strong>over $120,000 annually</strong>. You're not just selling software; you're introducing businesses to what could become one of the most transformative cost-saving innovations in modern business. <strong>This is the future of the front desk.</strong></p>) : (<p>The race for the AI receptionist market is on. Nodemere has built the most advanced platform on the market to capitalize on this extraordinary growth, with <strong>$120K+ in annual earning potential</strong> for sales reps. You're selling a breakthrough with the potential to become one of the greatest cost-saving innovations in business history. <strong>This is the future of the front desk.</strong></p>)}
          </section>
        )}
        {marketVariant === 'Market C' && <MarketCallouts />}
        {Comparison ? (
          <div className="offer-comparison">
            {marketVariant === 'Market A' && <MarketAHorizontalCallouts />}
            <Comparison matrix={layout === 'Briefing'} compactTerms={marketVariant === 'Market A'} waveHeaders={singleColumn} />
            {marketVariant !== 'Market A' && <PlanConditions />}
            {marketVariant === 'Market B' && <MarketCallouts />}
          </div>
        ) : <OriginalPlan />}
        {(layout === 'Stacked' || compact) && <LeadIntelligence variant={devinVariant} rating={offerFinish === "graphite" ? 4.1 : 4.6} />}
      </div>
    </main>
  );
}

function PlanIntro() {
  return (
    <>
      <section className="offer-panel offer-purpose">
        <h2><span>01</span>How the plan works</h2>
        <p>This role is commission-only. You earn on new subscriptions and eligible renewals in year one.</p>
        <div className="offer-note">
          <Flag aria-hidden="true" fill="currentColor" />
          <p>Follow up on company leads, close contracts for 3, 6 or 12 months, and support customer success.</p>
        </div>
      </section>

      <section className="offer-panel offer-rates">
        <h2><span>02</span>Commission rates</h2>
        <p>For all three plans, we calculate commission on the subscription amount collected after discounts.</p>
        <dl className="offer-rate-list">
          {rates.map(({ label, value }) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </section>

    </>
  );
}

function LeadIndicators({ rating = 4.6 }) {
  const frontDeskRating = 3.2;
  const pulse = 'M1 20H20Q24 20 28 17T36 20H46L51 24 57 5 63 31 69 17 74 20H86Q91 20 96 15T109 20H124';
  return (
    <dl className="offer-lead-metrics">
      <div>
        <dt>Google rating</dt>
        <dd>
          <span className="offer-lead-stars" aria-hidden="true">
            {Array.from({ length: 5 }, (_, i) => (
              <span key={i}>
                <Star />
                <i style={{ width: `${Math.min(1, Math.max(0, rating - i)) * 100}%` }}><Star fill="currentColor" /></i>
              </span>
            ))}
          </span>
          <strong>{rating}</strong>
        </dd>
        <dd>218 reviews</dd>
      </div>
      <div>
        <dt>Front desk health</dt>
        <dd>
          <svg className="offer-lead-pulse" viewBox="0 0 125 38" aria-hidden="true">
            <path d={pulse} />
            <path d={pulse} pathLength="100" />
          </svg>
          <strong>{Math.round(frontDeskRating * 20)}<small>/100</small></strong>
        </dd>
        <dd>Needs attention</dd>
      </div>
      <div>
        <dt>Temperature</dt>
        <dd className="offer-lead-heat">
          <span aria-hidden="true"><i /></span>
          <strong>Hot</strong>
        </dd>
        <dd>High priority</dd>
      </div>
    </dl>
  );
}

function LeadPreview({ rating = 4.6 }) {
  return (
    <article className="offer-lead-preview" aria-labelledby="offer-lead-name offer-lead-example">
      <div className="offer-lead-record">
        <div className="offer-lead-business">
          <Mountain aria-hidden="true" />
          <div>
            <h3 id="offer-lead-name">Summit &amp; Vale Dental</h3>
            <p>Family dentistry</p>
          </div>
          <span id="offer-lead-example">Fictional example</span>
        </div>
        <LeadIndicators rating={rating} />
        <div className="offer-lead-signals">
          <div>
            <h4><MessageSquareText aria-hidden="true" />Front desk reviews</h4>
            <p>Two patient reviews mention long holds when rescheduling.</p>
          </div>
          <div>
            <h4><BriefcaseBusiness aria-hidden="true" />Hiring activity</h4>
            <p>The receptionist job is still advertised on Indeed after seven weeks.</p>
          </div>
        </div>
        <div className="offer-lead-person">
          <span>Likely decision-maker</span>
          <div className="offer-lead-identity">
            <UserRound aria-hidden="true" />
            <div>
              <strong>Alicia Ellis</strong>
              <bdi className="offer-lead-phone">(207) 555-0138</bdi>
            </div>
          </div>
          <span className="offer-lead-role">Business owner</span>
        </div>
      </div>
      <div className="offer-lead-opener">
        <h4>
          <span className="offer-brad-avatar"><img src={devinAvatar} alt="" /></span>
          <span>Devin <small>· AI Sales Assistant</small></span>
        </h4>
        <p>Their receptionist posting has been sitting on Indeed for nearly two months, and the practice closes at 3 p.m. on Fridays. Talk to Alicia about how Nodemere’s 24/7 AI receptionists could help cover calls when the front desk is busy or the office is closed.</p>
      </div>
    </article>
  );
}

const presentationCopy = "Take your presentations to another level with a demo prepared around the prospect’s actual business, even featuring a receptionist whose voice and personality are tailored specifically to their brand. Decision-makers can experience Nodemere in a setting they already understand. A presentation of this caliber could take days or even weeks to prepare. Nodemere does it in under an hour.";

function LeadIntelligence({ variant = null, rating = 4.6 }) {
  return (
    <section className={variant ? "offer-research devin-duet" : "offer-research"} aria-labelledby="offer-research-title">
      <div className="offer-research-copy">
        <h2 id="offer-research-title">Lead Intelligence</h2>
        <p className="offer-research-headline">No prospecting.<br /><em>No going in blind.</em></p>
        {variant ? (
          <p><strong>X Lead</strong> is our AI-powered sales intelligence platform. Selling is more rewarding when the person on the other end appreciates why you’re calling.</p>
        ) : (
          <p>With <strong>X Lead</strong>, our AI-powered sales intelligence platform, you’ll spend your time speaking with businesses that have a genuine reason to hear from you. Selling is more rewarding when the person on the other end appreciates why you’re calling.</p>
        )}
        <dl>
          <div>
            <dt><Headset aria-hidden="true" />Front desk analysis</dt>
            <dd>Our algorithm puts thousands of businesses through an extensive filtering and scoring process daily, evaluating customer reviews, receptionist hiring activity, and other indicators of front desk performance.</dd>
          </div>
          <div>
            <dt><ContactRound aria-hidden="true" />Decision-maker research</dt>
            <dd>We identify business owners and key decision-makers, gathering their names, roles, and available contact information whenever possible.</dd>
          </div>
          <div>
            <dt><Lightbulb aria-hidden="true" />Meet Devin, your AI wingman.</dt>
            <dd>If there’s a weakness behind the front desk, Devin is already looking into it. From neglected customers to overwhelmed receptionists, he uncovers what conventional prospecting never could. Before you dial, he’ll make sure you’re exceptionally well-informed. Perhaps even unfairly so.</dd>
          </div>
          {variant && (
            <div className="devin-presentation-feature">
              <dt><Layers aria-hidden="true" />Hyper-Personalized Product Demos</dt>
              <dd>{presentationCopy}</dd>
            </div>
          )}
        </dl>
      </div>
      <LeadPreview rating={rating} />
    </section>
  );
}

function OriginalPlan() {
  return (
    <>
      <PlanIntro />
      <section className="offer-panel offer-examples">
        <div className="offer-heading">
          <h2><span>03</span>Commission Breakdown</h2>
          <p>{assumption}</p>
        </div>
        <PlanTable />
      </section>

      <section className="offer-panel offer-payment">
        <h2><span>04</span>When you earn commission</h2>
        <p>You earn commission when we collect the initial payment and each eligible renewal. Unpaid invoices earn no commission.</p>
        <div className="offer-note">
          <CreditCard aria-hidden="true" />
          <p>We pay earned commissions through standard payroll.</p>
        </div>
      </section>

      <section className="offer-panel offer-eligibility">
        <h2><span>05</span>Eligibility and exclusions</h2>
        <p>{eligibility}</p>
        <div className="offer-note">
          <Layers aria-hidden="true" />
          <p>{exclusions}</p>
        </div>
      </section>
    </>
  );
}
