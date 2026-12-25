import React from 'react';
import { CalendarDays, CreditCard, Flag, Goal, Users } from 'lucide-react';
import './OfferPage.css';

// All prices are in dollars. Annual plans use their discounted monthly price.
const products = [
  { name: 'Essentials', monthly: 200, annualMonthly: 180 },
  { name: 'Pro', monthly: 600, annualMonthly: 540 },
  { name: 'Ultra', monthly: 1100, annualMonthly: 990 },
];
const upfrontRate = 100;
const residualRate = 10;
const residualMonths = 6;
const setupRate = 50;
const setupFee = 500;
const setupCommission = setupFee * setupRate / 100;
const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 0,
});
const money = (value) => dollars.format(value);

const rates = [
  ...products.map(({ name }) => [name, `${upfrontRate}%`, `${residualRate}%`]),
  ['Setup services', `${setupRate}%`, '—'],
];

const monthly = products.map(({ name, monthly: price }) => {
  const first = price * upfrontRate / 100;
  const upfront = first + setupCommission;
  const renewal = price * residualRate / 100;
  const residuals = renewal * residualMonths;
  return [
    name,
    <>{money(upfront)}<small>= {money(first)} + {money(setupCommission)}</small></>,
    <>Up to {money(residuals)}<small>= {money(renewal)} × {residualMonths}</small></>,
    money(upfront + residuals),
  ];
});

const annual = products.map(({ name, annualMonthly: price }) => {
  const first = price * upfrontRate / 100;
  const remaining = price * 11 * residualRate / 100;
  return [
    name,
    <>{money(first + remaining + setupCommission)}
      <small>= {money(first)} + {money(remaining)} + {money(setupCommission)}</small>
    </>,
  ];
});

function BillingIcon() {
  return (
    <span className="offer-icon" aria-hidden="true">
      <svg viewBox="0 0 44 50" fill="currentColor">
        <path d="M2 32 22 42 42 32v7L22 50 2 39Z" />
        <path fill="#1761ff" d="M2 20 22 30 42 20v7L22 38 2 27Z" />
        <path fill="#418aff" d="M2 11 22 0l20 11v5L22 27 2 16Z" />
        <path fill="#86baff" d="M2 11 22 0l20 11-20 11Z" />
        <path fill="#0052fa" d="M22 0l20 11v5L22 27v-5l13-8-13-7Z" />
      </svg>
    </span>
  );
}

function PlanTable({ title, columns, rows }) {
  return (
    <table className="offer-table" aria-label={title}>
      <thead>
        <tr>
          <th scope="col">Product</th>
          {columns.map(([label, detail]) => (
            <th key={label} scope="col">{label}{detail && <small>({detail})</small>}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, ...values]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            {values.map((value, index) => (
              <td key={columns[index][0]}>{value}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function OfferPage() {
  const planRef = React.useRef(null);

  React.useLayoutEffect(() => {
    const plan = planRef.current;
    const viewport = plan.parentElement;
    const fit = () => {
      // Layout dimensions exclude the transform, so repeated measurements stay stable.
      const scale = Math.min(
        viewport.clientWidth / plan.offsetWidth,
        viewport.clientHeight / plan.offsetHeight,
      );
      plan.style.setProperty('--offer-scale', String(scale));
    };

    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(viewport);
    observer.observe(plan);
    return () => observer.disconnect();
  }, []);

  return (
    <main className="offer-page">
      <div className="offer-plan" ref={planRef}>
        <header className="offer-header">
          <div className="offer-title">
            <span>Nodemere</span>
            <h1>Sales Compensation Plan</h1>
          </div>
        </header>

        <section className="offer-panel offer-purpose">
          <h2><span>01</span>Plan status &amp; purpose</h2>
          <div className="offer-intro">
            <span className="offer-icon"><Goal aria-hidden="true" /></span>
            <p>
              This Sales Compensation Plan is a draft for discussion and may be updated.
              It outlines how we reward sales performance, the products covered, and key terms and conditions.
            </p>
          </div>
          <div className="offer-note">
            <Flag aria-hidden="true" fill="currentColor" />
            <div>
              <h3>The role</h3>
              <p>Follow up on company-provided leads, win new customers, and support their continued success and growth.</p>
            </div>
          </div>
        </section>

        <section className="offer-panel offer-rates">
          <h2><span>02</span>Commission rates</h2>
          <p>Earn upfront and ongoing residual commissions based on product and term.</p>
          <PlanTable
              title="Commission rates"
              columns={[['Upfront rate', '1st payment'], ['Residual rate', 'subsequent payments']]}
              rows={rates}
          />
          <p className="offer-fine">
              Residual commissions ({residualRate}%) apply only to the next {residualMonths} successfully paid monthly renewals for monthly subscriptions.
          </p>
        </section>

        <section className="offer-panel offer-examples">
          <div className="offer-heading">
            <h2><span>03</span>Worked examples</h2>
            <p className="offer-fine">These examples show how commissions are calculated. Actual earnings will vary based on deal details.</p>
          </div>
          <div className="offer-billing">
            <div className="offer-example">
              <h3><BillingIcon />Monthly billing</h3>
              <PlanTable
                title="Monthly billing"
                columns={[
                  ['Upfront commission', '1st month + setup'],
                  ['Residuals', `up to ${residualMonths} months`],
                  ['Max total earnings'],
                ]}
                rows={monthly}
              />
            </div>
            <div className="offer-example">
              <h3><BillingIcon />Annual billing</h3>
              <PlanTable
                title="Annual billing"
                columns={[['Upfront commission', `first month + ${residualRate}% of next 11 + setup`]]}
                rows={annual}
              />
            </div>
          </div>
        </section>

        <section className="offer-panel">
          <h2><span>04</span>When commissions are earned &amp; paid</h2>
          <div className="offer-intro">
            <span className="offer-icon"><CalendarDays aria-hidden="true" /></span>
            <p>
              Upfront commissions are earned after a customer’s payment is successfully collected.
              For annual deals, the full annual commission is paid upfront after successful collection.
              For monthly subscriptions, residual commissions ({residualRate}%) are earned on each of the next {residualMonths} successfully paid monthly renewals while the customer remains active.
            </p>
          </div>
          <div className="offer-note offer-payroll">
            <CreditCard aria-hidden="true" />
            <p>Monthly residual commissions are typically paid in arrears, through our standard payroll process.</p>
          </div>
        </section>

        <section className="offer-panel">
          <h2><span>05</span>Eligible sales</h2>
          <div className="offer-intro">
            <span className="offer-icon"><Users aria-hidden="true" /></span>
            <p>
              Commissions apply to net new customers and expansions of existing customers, including additional seats, upgrades, and new products.
              Ordinary renewals do not restart commissions. Only the defined {residualMonths}-month residual ({residualRate}% for monthly subscriptions) applies.
              Expansion commissions require separate rules.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}
