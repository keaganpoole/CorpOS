import React from 'react'

const notes = [
  [
    'Coverage & limits',
    'Reviewed app and Partners code, dependency manifests, environment key names, Vercel rewrites, Render blueprint, backend routes, Stripe catalog, SQL and Supabase migrations, MCP function, scripts and film dependencies. Account observations are a point-in-time snapshot. Configured integrations and checked-in migrations cannot establish use, deployment or settlement. No production database access was needed. Confirm actual invoices, taxes, refunds, discounts, grants, purchased credits and billing dates before relying on net income.',
  ],
  [
    'Inbound planning evidence',
    'An independent practitioner reported 240 monthly inbound minutes at the median of 11 clients over 12 months. Ringly estimates 250–500. Vozi reports a 58-second average across 100,000 AI calls. Different populations and routing rules prevent a universal mean. The 250-minute case assumes full inbound coverage and 125 two-minute calls. Replace with measured legs and connected time. After-hours or overflow coverage may be much lower.',
    {
      '11-client sample': 'www.jahanzaib.ai/blog/how-much-does-virtual-receptionist-cost',
      Ringly: 'www.ringly.io/blog/answering-service-pricing',
      Vozi: 'vozi.com.au/blog/100000-calls',
    },
  ],
  [
    'Nodemere pricing & overages',
    'backend/stripe_manager.py and src/pages/PricingPage.jsx show $200 / $600 / $1,100 monthly and $2,160 / $6,480 / $11,880 annually. OfferPage.jsx specifies 3, 6 and 12 months prepaid. Renewals keep the selected discount in this model. Initial commission is 20% of discounted subscription cash. The offer does not prove automated Stripe collection. Online excludes reps and setup. No promotion is assumed.',
  ],
  [
    'Billing boundaries',
    'sql/2026_10_27_update_paid_plan_call_minutes.sql and backend/main.py give 200 / 1,000 / 2,500 minutes. Excess rounds up per business at $0.30. The $25 / $100 / $250 checks stop new calls, not a guaranteed invoice ceiling. Model shows demand and flags stops. Adjust collection for undelivered calls. Review annual cycle resets and billing_overage_events against Stripe invoices. Essentials outbound is restricted. The scheduler, manual retry, transfer and test paths can still incur vendor costs.',
  ],
  [
    'ElevenLabs · shared allowance',
    'Published call rates are $0.08/min, $0.16 during burst up to 3× concurrency, plus $0.01 per agent text and separate LLM use. Telephone legs are priced under Twilio. The scenario converts voice, text and LLM spend into minute equivalents and adds the fraction of published creative credits used. One allowance is deducted. Excess uses $0.08 per equivalent minute. This is a proxy for mixed usage. Provider rates, legacy entitlements, rollover and silence discounts can change it. $0.035 LLM/min is editable sensitivity, not a quoted tariff.',
    {
      Agents: 'elevenlabs.io/pricing/agents',
      Creative: 'elevenlabs.io/pricing',
      Metering: 'elevenlabs.io/docs/help-center/product/eleven-agents/how-much-does-eleven-agents-cost',
    },
  ],
  [
    'ElevenLabs · plan changes',
    'Annual scenarios pay ten months upfront with the same monthly allowance. Check payment status, top-up funding and clone eligibility first. Downgrades take effect at period end and can forfeit unused subscription credits. PAYG balance converts at the new plan rate. Legacy overage rates require account confirmation. Check voice add/edit quotas separately from saved slots. Never remove assigned voices for savings.',
    {
      'Voice slots':
        'elevenlabs.io/docs/help-center/account/general/how-many-voice-slots-do-i-get-per-tier-and-how-can-i-increase-it',
      Downgrades:
        'elevenlabs.io/docs/help-center/account/cancellation-refunds/how-can-i-downgrade-my-subscription',
      PAYG: 'elevenlabs.io/docs/overview/administration/pay-as-you-go',
      Legacy: 'elevenlabs.io/docs/help-center/account/general/what-is-the-price-for-usage-based-billing',
    },
  ],
  [
    'Audition & production media',
    'backend/voice_design.py requests three options in one design. Preview text is charged once per generation, not once per option. Repeated generations, saves, cloning, transfer speech, web demos and Intercom can consume quota outside customer calls. Enter TTS credits after model multipliers. Image and video generations depend on settings. Keep film tooling separate from SaaS delivery. Remotion is free for eligible individuals or companies up to three people. Check company licensing if that changes.',
    {
      'Preview text': 'elevenlabs.io/docs/eleven-creative/voices/voice-design/',
      'Image & video': 'elevenlabs.io/docs/eleven-creative/playground/image-video',
      Remotion: 'www.remotion.dev/license',
    },
  ],
  [
    'OpenRouter & direct models',
    'portrait_generation.py requests two images concurrently. Include failed pairs where one request completed, retries, voice prompt writing, Gemini descriptions and partner name moderation. Presets obscure the final model and token mix. Use generation logs to set effective unit prices. Standard card purchase fee 5.5% ($0.80 minimum), Business 8%. Standard BYOK has a $25k list-price allowance then 5%. No automatic top-up assumed. Direct OpenAI configuration exists but hosted GPT charges already belong in the agent meter. Verify external project usage before adding more.',
    {
      'Router plans': 'openrouter.ai/pricing',
      Fees: 'openrouter.ai/docs/faq',
      'OpenAI model': 'developers.openai.com/api/docs/models/gpt-5.4-mini',
    },
  ],
  [
    'Twilio · domestic voice',
    'backend/main.py provisions US local lines, registers incoming calls, probes forwarding and can dial a separate transfer leg. scenario_engine.py and scheduled_calls.py support outbound attempts. Model one rounded minute per started minute per leg. Streams are additional. Local and toll-free rents recur without proration. Track emergency address charges separately. No automatic number releases. Review toll-free, SIP, international, browser, AMD, branded calling and support rates before use.',
    {
      'US rates': 'www.twilio.com/en-us/voice/pricing/us',
      Rounding: 'help.twilio.com/articles/223132307-How-do-you-round-minutes-for-billing',
      Rentals: 'help.twilio.com/articles/223182908',
    },
  ],
  [
    'Recordings & messaging',
    'ElevenLabs audio is copied to Supabase call_recordings. That alone does not imply Twilio recording. Enter only billable Twilio recording, transcription, conference participant and stored minutes after allowances. Retention and downloads also affect file storage and egress. SMS in scenario_engine.py uses a placeholder. Optional US long-code SMS is $0.0083/segment plus carrier, registration, campaign and failed-message fees. MMS and short codes need separate quotes.',
    {
      'Voice add-ons': 'www.twilio.com/en-us/voice/pricing/us',
      'US messaging': 'www.twilio.com/en-us/sms/pricing/us',
    },
  ],
  [
    'Supabase · database & storage',
    'One Micro project uses the $10 compute credit on $25 Pro. Extra projects, larger instances, backups, PITR, domains and log drains add cost. Pro includes 8 GB disk, 100 GB files, 250 GB each cached and uncached traffic and 100k MAU. Excess costs $0.125, $0.0213, $0.03, $0.09 per GB respectively and $0.00325/MAU. Free has two active projects subject to ownership rules, smaller quotas and inactivity risk. Check spend cap and storage before moving down. Team adds organization controls.',
    {
      Pricing: 'supabase.com/pricing',
      Billing: 'supabase.com/docs/guides/platform/billing-on-supabase',
      'Cost control': 'supabase.com/docs/guides/platform/cost-control',
    },
  ],
  [
    'Supabase · less visible meters',
    'Review signed URL downloads, avatars, generated portraits, contracts, verification documents, consent samples, workforce MFA, visitor intelligence, audit logs and recovery retention. Live monitoring can multiply Realtime events by subscriber count. Pro includes 5M messages and 2M Edge Function invocations, then $2.50 and $2 per started million. Check peak connections, auth texts and nodemere-mcp invocations separately.',
    {
      Realtime: 'supabase.com/docs/guides/platform/manage-your-usage/realtime-messages',
      'Edge Functions': 'supabase.com/docs/guides/platform/manage-your-usage/edge-function-invocations',
    },
  ],
  [
    'Render · separate compute and team',
    'render.yaml describes one FastAPI web service. Free sleeps after 15 idle minutes with 750 workspace hours. Cold starts threaten telephony webhooks and schedules. Planned 0.5 CPU / 512 MB costs $7, 1 CPU / 2 GB costs $25. Hobby and Pro workspace scenarios include 5 / 25 GB outbound then $0.15/GB. Review build minutes, workers, disks, previews, cron, team features and legacy workspace terms before resizing.',
    {
      'Web hosting': 'render.com/hosting/web-apps',
      Instances: 'render.com/docs/compute-plans',
      Workspace: 'render.com/pricing',
      Bandwidth: 'render.com/docs/outbound-bandwidth',
    },
  ],
  [
    'Vercel & domain',
    'vercel.json serves static dist with referral rewrites to Render. Partners is separate. Hobby is non-commercial. Pro includes one deploying seat, $20 eligible usage credit and baseline CDN capacity of 1M requests / 1 TB. Extra deploying seats cost $20 each. Check builds, transfers, security, monitoring and seat auto-approval. A downgrade can remove members. Allocate shared fees once. Confirm external registrar, DNS, domain expiry and any mailbox renewals from receipts.',
    {
      Terms: 'vercel.com/legal/terms',
      Pro: 'vercel.com/docs/plans/pro-plan',
      'Domain pricing': 'vercel.com/domains/pricing',
    },
  ],
  [
    'Stripe · subscriptions & collection',
    'US card example 2.9% + $0.30, Billing 0.7% on eligible volume or $620/month annual commitment through $100k, then 0.67%. The comparison smooths prepaid collections. Actual monthly tiers use actual billing volume. Check renewal, disputes, FX, tax, separate Invoicing charges, alternative methods and cancellation terms. The 3% platform fee shown on Pricing applies to connected customer payments only. Verify configured application fee and fee payer before counting proceeds.',
    {
      Payments: 'stripe.com/pricing',
      Billing: 'stripe.com/billing/pricing',
      'Subscription policy': 'stripe.com/legal/subscription-policy',
    },
  ],
  [
    'Connect & partner payouts',
    'outbound_payments.py and checkout/invoice routes support connected payments. Gross merchant sales are excluded. Under platform pricing, model $2 per active payout account plus 0.25% and $0.25 per payout. Stripe-controlled pricing and direct merchant costs differ. The tiered partner migration dated Dec 7 sets $100 / $200 rewards after eligible paid coverage. Verify 30 paid days, migration status, attribution and eligibility before entering rewards. Keep partner and rep payments distinct.',
    { Connect: 'stripe.com/connect/pricing' },
  ],
  [
    'Resend · system mail',
    'email_delivery_service.py handles transactional links and invitations. Count recipients, verification retries, document requests and partner mail. Free allows 3k/month and 100/day. Pro $20/50k, Scale $90/100k. Paid transactional overages require opt-in and round up in 1,000-email buckets at $0.90. Check additional domains, dedicated IP, SSO and retention before switching in billing settings.',
    { Pricing: 'resend.com/pricing', 'Plan changes': 'resend.com/changelog/in-app-billing' },
  ],
  [
    'Google & Microsoft · connected mail',
    'Gmail and Microsoft Graph OAuth paths include customer-managed integrations. Check system sender mailbox licenses separately. API throttles and mailbox sending caps can trigger retries. Review Google Cloud billing ahead of Gmail scaled usage charging scheduled from April 2027. Graph metering applies to specific APIs. No separate per-send Graph charge assumed.',
    {
      'Gmail quotas': 'developers.google.com/workspace/gmail/api/guides/quotas',
      'Graph meters': 'learn.microsoft.com/en-us/graph/metered-api-overview',
      'Graph limits': 'learn.microsoft.com/en-us/graph/throttling-limits',
    },
  ],
  [
    'Legacy utilities & external dependencies',
    'Review backend/main.py track_visitor before commercial use. Its IP-API fallback targets the non-commercial HTTP tier (45 requests/min). Pro lists €160/year with HTTPS. Password tooling references Logo.dev and retired Clearbit. Free Logo.dev includes 500k CDN requests with commercial attribution. Verify route use and licensing. Remote fonts, icon CDN, placeholder images and carrier support links do not establish subscriptions. Forwarding charges may belong to customers.',
    {
      'IP-API': 'ip-api.com/',
      'Logo.dev': 'www.logo.dev/pricing',
      'Clearbit transition': 'www.logo.dev/clearbit',
    },
  ],
]
export default function Audit({ snapshot }) {
  return (
    <div className="stack">
      <section className="panel padded">
        <h2>Account observations · {snapshot?.date || 'Unavailable'}</h2>
        {snapshot?.notes.map(([name, desc]) => (
          <p key={name}>
            <strong>{name}</strong> — {desc}
          </p>
        ))}
      </section>
      <div className="spread">
        <h2>Evidence & assumptions</h2>
        <span className="minor">Sources reviewed 21 Dec 2026</span>
      </div>
      <div className="audit">
        {notes.map(([name, desc, refs]) => (
          <section className="panel padded" key={name}>
            <h2>{name}</h2>
            <p>{desc}</p>
            {refs && (
              <div className="refs">
                {Object.entries(refs).map(([title, url]) => (
                  <a key={title} href={'https://' + url} target="_blank" rel="noreferrer">
                    {title} ↗
                  </a>
                ))}
              </div>
            )}
          </section>
        ))}
      </div>
    </div>
  )
}
