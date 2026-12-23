# Nodemere personalized sales demos

**Master blueprint · Phases 1–8 implemented locally · First industry — Salons**

Keagan authorized Phases 1–8. Production migration, provisioning, private plugin activation and remote verification remain pending. The workflow below describes the eventual product.

## What a rep should be able to do

A rep opens ChatGPT and asks, “Prepare a demo for Judy's Salon in Portland, Maine. Here's their website.” The rep gets a working Nodemere account tailored to that location, with two receptionists and enough connected history to demonstrate the product across People, Calendar, Intercom and Call Logs. A human tests and approves the result. If the salon becomes a customer, it can bring its verified setup into its own account without importing fictional activity.

### A handoff from Pat's Pizza to Judy's Salon

1. Pat's Pizza is still loaded. The skill can receive the new request and check readiness. It must stop there. No prospect lookup, crawling, generation, paid calls to providers or account edits yet.
2. The rep uses **Settings → Account → Request Demo Reset** in the shared demo account. Keagan receives a notification and opens **/locker**. The AI offering to send the same request on the rep's behalf is a proposed convenience.
3. Locker identifies the active business and its save state. Keagan can deny the request, save changes, choose **Save & Reset**, or approve the reset. A denial leaves the account untouched. The rep never needs a reset code.
4. Approval starts the reset. Only a successful reset makes the account **Ready for Preparation**. If cleanup fails, preparation stays blocked. A saved Pat's Pizza demo and its custom voice survive the reset.
5. The skill can now prepare Judy's Salon. It verifies the location, combines public research with the rep's information, asks about important gaps or conflicts, and applies the salon template. It hires both receptionists and prepares the report.
6. The rep reviews, corrects and tests the result. Save the approved starting point before presenting. The rep can demonstrate a real booking in the demo calendar or ask Intercom who called last weekend. Presentation activity must not silently replace the saved starting point.
7. For a repeat meeting, restore the saved salon after the same reset gate, refresh relative dates and reuse the original receptionist. For a sale, the customer uses **Settings → Import from Demo** in their own account.

### Terms that must stay distinct

| Term | Purpose |
|---|---|
| Industry template | Reusable fictional records, fields and Calendar Drop-ins for an industry. Salons come first. |
| Active demo | The one business currently loaded in the shared, working Nodemere account. One presentation at a time. |
| Prospect snapshot | Saved configuration for one prospect, including its tailored data and references to preserved assets. Many can be saved. |
| Locker | Internal owner control panel at `nodemere.ai/locker`. It manages saved demos, permissions and reset requests. |
| Reset | Clears the active workspace for reuse. Only the owner authorizes it. |
| Delete Demo | Permanently removes one prospect's saved data and exclusively owned assets after confirmation. |
| Import | Copies eligible, approved setup into a customer's separate production account. Uses a Demo ID and fixed eight-digit code. |

## Delivery and approval

Work one phase at a time. Get Keagan's explicit go-ahead to begin implementation and again before advancing to each subsequent phase. Keep unrelated edits intact. Do not enlist other agents without Keagan's explicit permission. Ask one material question at a time and use the settled decisions here without reopening them.

Phase requirements reflect the agreed product direction. **Engineering checks** describe recommended proof for each phase. **Open decisions** and **suggested implementation details** remain proposals. Earlier ideas superseded by later decisions are recorded at the end.

| Phase | Deliverable | Depends on | Status |
|---|---|---|---|
| 1 | Shared demo infrastructure and owner control | Approval to start | Implemented and tested locally, activation pending |
| 2 | Single-business research engine | 1 | Implemented and tested locally, Apify configuration and live actor validation pending |
| 3 | Salon industry template and linked history | 1–2 | Expanded salon-v2 tested locally with 200 fictional clients and 18 months of history. Account writes belong to Phase 4. |
| 4 | AI preparation skill and private ChatGPT plugin | 1–3 | Implemented and packaged locally. Hosted connection and device verification pending. |
| 5 | Catalog and custom Audition receptionists | 1–4 | Implemented and tested locally. Live provider generation and call verification pending. |
| 6 | Locker, snapshot management and permanent cleanup | 1–5 | Implemented locally. Live storage and provider cleanup verification pending. |
| 7 | Preparation report, human review and approval | 1–6 | Implemented and verified locally. Hosted account and real demo approval pending. |
| 8 | Customer import and persistent conflict review | 1–7 | Implemented locally. Hosted customer import and provider knowledge verification pending. |

Phase 1 establishes the owner gate and safe reset boundary. Phase 6 adds full snapshot-aware reset and restore. Keep real prospects out of partial workflows until those protections work together. Demonstration order differs from development order. A human approves the prepared demo before it becomes the presentation baseline.

## Design rules for every phase

- Use existing Nodemere components and visual references throughout Locker, reports, Settings, modals, the persistent panel and all controls. Preserve the existing font family, weights, sizes, line heights, letter spacing and hierarchy.
- Match colors, backgrounds, borders, radii, shadows, spacing, icons, dropdowns, menus, tooltips, fields, buttons, tables, status indicators, notifications, loading states, hover, focus and motion. Preserve the existing mobile and desktop conventions. No core redesign or unrelated restyling.
- Check the actual checkout serving `http://localhost:5173` before editing frontend code. Compare rendered work against the relevant existing UI on desktop and phone layouts. The floating audio player is the reference for persistence and placement in Phase 8.

## Phase 1 — Shared demo infrastructure and owner control

**Outcome** — One reusable account behaves like Nodemere while protecting customer accounts, money, recipients and the active presentation.

### Account and reset authority

- Use a server-controlled `businesses.is_demo` boolean in Supabase, default `false`. Resolve the business from authenticated or trusted call context. Keep production behavior unchanged. The shared demo login cannot grant itself owner access or change this flag.
- Keagan retains owner access through his own authenticated identity, separate from the shared demo login. He controls any delegated Locker permissions and can revoke them. Regular customers cannot access Locker. Reps can request a reset without entering Locker.
- In the demo account only, add **Request Demo Reset** under **Settings → Account**. Notify Keagan. In Locker show the affected demo, request details, **Approve** and **Deny**. Keagan can also initiate a reset directly. Record requests, decisions and results.
- Enforce the gate on the backend for every way to clear or replace an active demo, including the skill, direct tools and restore. A request or approval alone does not grant readiness. Prevent two preparation requests from taking the same ready account.
- Starting a presentation requires no code. The approved reset flow supersedes the proposed static and rotating reset PINs. Customer import credentials are entirely separate.

### Safe actions

| Action | Demo behavior |
|---|---|
| People, scheduling and notes | Perform real writes scoped to the demo. Changes appear in the normal dashboard and can be retrieved by the receptionist. |
| Inbound calls and Intercom | Use the existing Nodemere experience with the active business's facts, voice, permissions and records. |
| Outbound calls | Route exclusively to one dedicated Twilio **Demo Line**. Cover direct calls, Intercom, scheduled calls, Drop-ins and transfers. No prospect or fictional contact can become the actual destination. |
| Email | Deliver applicable messages, including document-upload links, only to the dedicated **Demo Email** inbox. No new reminder, confirmation or SMS features. |
| Payments and subscriptions | Disable real subscription billing and customer charges. Use supported sandbox actions or safe simulations. Never issue a live charge or chargeable link. |
| Tool results | Preserve normal response formats and natural dialogue when a safe demo action succeeds. A successful HTTP status alone proves nothing. Never claim a failed action worked or an unintended recipient was contacted. |

Provisioning the Demo Line and Demo Email is still outstanding. Until configured, block external delivery rather than falling back to a customer destination. Provider usage for calls, research and generations may still incur costs.

### Existing call architecture

Reuse the existing ElevenLabs agents. Initially leave prompts unchanged. Personalize with the business context, scoped knowledge, voice, identity and existing tools. No separate demo agent. Revisit a prompt only if testing identifies a specific need.

- **Inbound** routes callers to the business receptionist. Activation verification is a separate flow.
- **Outbound Agent** handles ordinary outbound missions. **Intercom** serves the authenticated internal user. Preserve normal lookup and confirmation behavior.
- **Scenarios Agent** remains existing infrastructure. Do not create demo Scenarios. Ensure account changes cannot accidentally trigger uncontrolled external activity.
- Use only the active demo's knowledge and records. Never use another prospect's cached facts or the shared provider attachment list as a fallback. Account for queued jobs, delayed transcripts, audio and webhooks arriving after reset.

**Engineering checks** — Demonstrate that a rep cannot reset or replace a demo, owner denial preserves it, a failed reset blocks preparation and a completed reset permits only one preparation. Check actual delivery targets in a controlled environment, disabled live billing, tenant isolation and unchanged behavior for ordinary accounts. Keep simulated results distinct from observed provider delivery.

## Phase 2 — Single-business research engine

**Outcome** — A complete, sourced account of one location that can populate Nodemere and later support safe customer import.

1. Accept the rep's business name, URL, location and any supplied information. Match the exact branch using name, address, phone, domain, city, state, ZIP and listing identifiers. Ask if ambiguous before combining sources.
2. Reuse X Lead's approach to Google Maps identity checks, direct website retrieval, deduplication, caching, evidence and provider usage tracking. Keep X Lead independent. No X Lead campaign, CRM delivery, private runtime database, credential copying or dependency on a running X Lead desktop service.
3. Follow every relevant accessible page on the business site, including individual services and stylist profiles. Respect source policies, rate limits and bounded requests. Avoid unrelated pages and loops. X Lead's normal 2, 6 or 10 page crawl budgets and optional four-page contact pass are reference behavior, not Nodemere's coverage target.
4. Detect official external booking links. Use a specialized actor only when ordinary retrieval misses useful public information. Verify the linked location independently. Do not book appointments or contact the business as part of research.
5. Retain source links, observation dates, values and unresolved disagreements. Distinguish missing information from evidence that something is unavailable. Show incomplete retrieval honestly.

### Research inventory

| Area | Gather and map |
|---|---|
| Identity | Business name, industry and subindustry, site, public phone and email, street, city, state, ZIP and timezone. |
| Operations | Weekly hours, closures, published exceptions, location-specific requirements and scheduling rules. Keep business, inbound, outbound, staff working and escalation schedules distinct. |
| Services | Full menu with categories, names, descriptions, options, units, minimum and maximum prices, fixed, starting, range, free and quote pricing. Capture published duration, requirements and booking guidance where available. |
| Staff | Public names, roles, specialties, bios, service relationships, individual guidance and published schedules. Availability displayed on a booking page alone does not establish a regular shift. |
| About | Business history, specialties, operations, distinguishing characteristics and customer experience. |
| Policies | Cancellations, rescheduling, deposits, refunds, lateness, no-shows, payments, consultations, service restrictions and other relevant rules. |
| FAQs | Useful answers grounded in the gathered facts, including the questions a caller is likely to ask. |

**Source strategy** — X Lead uses Compass for targeted Maps matching and Alfalfa for broader discovery. Prefer a precise location lookup. Skip reviews, Indeed, hiring and owner prospecting, qualification and sales scoring. No additional general-purpose Apify crawler by default. Fresha, Booksy and Vagaro actors are candidates only. Verify direct location support, actual fields, completeness, permissions and cost before adoption.

**Engineering checks** — Compare a salon's extracted catalog, price variants, staff and policies with actual permitted sources. Cover same-name businesses, multiple locations, duplicate pages, unavailable pages and booking-only prices. Record live evidence separately from fixtures. No paid actor was tested during planning.

## Phase 3 — Salon industry template and connected history

**Outcome** — An established-looking salon with coherent records that support a broad presentation.

- Prepare a reusable salon template for People fields, intake configuration, fictional customers, notes, preferences, service history and meaningful custom fields. Keep template data separate from facts about the prospect.
- Link appointments to valid customers, actual loaded services and appropriate staff. Include past, current-day and future bookings, completed, cancelled and rescheduled examples, and useful notes. Respect business hours, staff schedules and conflicts. Leave usable openings for live demonstrations.
- Generate fictional call history with names, customer links, direction, timestamps, duration, written transcripts, summaries, outcomes and related bookings where appropriate. No generated playable audio for fictional calls. Normal live demonstration calls may have their own history.
- Refresh dates on creation and restoration in the business timezone. Keep relative references consistent across history, notes, transcripts and calendar entries. Include meaningful activity last weekend, last week, yesterday, today, tomorrow and upcoming weeks.
- Supply reusable **Calendar Drop-ins** by industry and appointment status. Preserve Nodemere's existing names, eligibility and behavior where applicable. No prospect-by-prospect invention of Drop-ins. No Scenarios.
- Support longer-term reporting with approximately 200 customers, 1,500–2,000 bookings and 300–500 phone transcripts across 18 months where capacity permits. Include detailed notes for every customer. Mix regulars, new clients, occasional visitors and people who stop coming back. Vary staff and service demand, seasonal patterns and missed visits. Include ordinary days and occasional memorable positive and negative events, with realistic follow-up outcomes. Keep the histories phone-centered and omit texting. Later industries need their own fictional people and notes.

**Engineering checks** — A human can ask Intercom who called last weekend, retrieve the matching transcript and find the linked customer and appointment. Check for orphaned records, stale relative dates, impossible schedules and accidental real contact destinations.

## Phase 4 — AI preparation skill and private ChatGPT plugin

**Outcome** — An authorized rep can request a tailored demo in ordinary language without repeating the preparation instructions.

- Build the **Nodemere Demo Preparation** skill. Package it with authenticated tools as a private ChatGPT plugin. Target phone, desktop and web. Verify actual account availability, permissions and remote tool operation before rep rollout. A local-only skill cannot meet the mobile goal by itself.
- The skill describes the workflow. Its tools perform research and narrowly scoped operations. The backend enforces the demo boundary. The first allowed operation is a readiness check. Keep prospect work blocked until Phase 1's successful reset.
- Accept manual requests. No calendar trigger or automatic presentation detection. Coordinate the research engine, industry template, profile, knowledge, People, schedules, services, calls, Drop-ins, receptionist setup, report and snapshot steps as those phases become available.
- Use existing Nodemere handlers and supported field formats. Preserve business ownership and relationships when translating research into records. Do not redirect the existing private test-workspace connection to a sales demo.
- Track **researched**, **user-provided**, **user-confirmed**, **fictional** and **industry preset** origins at field or record level as needed. Keep source evidence and approval distinct. A rep approving a demo does not turn fictional content into a verified customer fact.

### How the AI handles uncertainty

Research first. Ask the person preparing the demo about important missing details, without interrupting for every small omission. When two sources disagree, present the alternatives and let that person resolve the conflict. Neither the rep nor the website wins automatically. If the person lacks the information, use realistic fictional details where needed. Mark them in the report and keep them out of production imports, including fictional text mixed into otherwise genuine content.

**Engineering checks** — Show the skill stops before research when the workspace is occupied, prevents duplicate writes on retries, asks useful questions, records answers and never silently reclassifies fiction. Verify the intended ChatGPT surfaces with an authorized account. Keep any unsupported surface listed as unverified.

## Phase 5 — Two hired receptionists

**Outcome** — Every demo has an existing catalog receptionist and a custom Audition receptionist. Both are hired and usable. **The custom receptionist is the default.**

| Receptionist | Preparation |
|---|---|
| Existing catalog | Evaluate the available Nodemere catalog against the prospect's actual business, industry, tone and customer experience. Select and hire the best fit. |
| Custom Audition | Use the full research to design a suitable name, age, appearance, portrait, personality, traits, accent, tone, speaking style and vocal characteristics. Create a carefully tailored voice-generation prompt. Generate, save and hire through Nodemere Audition. |

- Keep the Audition voice-generation prompt separate from the shared ElevenLabs conversation prompts. Use the existing call agent with the selected voice.
- Account for the difference between saving a private creation and hiring it. Verify capacity, direction, voice availability and actual default selection. A catalog entry by itself is insufficient.
- Preserve the created receptionist record, original voice ID, voice-generation details, personality, portrait and associated assets. Keep the original provider voice available across resets. Retained custom voices consume provider capacity.
- Restore the same assets without paying to regenerate them. Protect assets in use by another snapshot or a converted customer's account. The rule excluding fictional call audio does not remove the custom voice or its Audition preview.

**Engineering checks** — Check both hires, the default actually selected for calls, voice and portrait references, and retries after partial generation. In Phase 6, verify the same identifiers survive reset and restoration. Test customer ownership and deletion protection in Phase 8.

## Phase 6 — Locker, saving, restoring and deleting demos

**Outcome** — Keagan can see exactly what is saved, protect a presentation and manage a prospect's entire demo from one place.

### Locker at /locker

Keep the owner controls from Phase 1. Show the active prospect and pending reset requests separately from the list of saved businesses. For each applicable entry, show business name and logo, Demo ID, concealed eight-digit import code with authorized reveal, creation date, last presentation date, last save time, preparation report and management controls. Indicate whether assets are still available. Keep permission management owner-controlled.

| Save state | Meaning and action |
|---|---|
| **Not Saved** | No saved snapshot exists. Show **Save**. |
| **Saved** | The prepared state was stored and verified. Show the last successful save time. |
| **Unsaved Changes** | The current prepared configuration differs from the saved version. Show **Save Changes**. |
| **Save Failed** | The latest save failed. Show the problem, allow retry and preserve any last good version. |

Before reset or replacement, surface unsaved work and offer **Save & Reset**. Save and verify first. If saving fails, keep the current demo and surface the failure. Do not label a manual draft as human-approved. Distinguish intentional preparation edits from incidental calls, bookings and notes created during the presentation.

### Save

The proposed storage is a Supabase `demo_snapshots` table with a `JSONB` payload per saved prospect version and searchable metadata. The exact schema is an implementation detail.

- Capture the approved pre-presentation configuration, industry template reference, profile, pricing, services, staff, schedules, knowledge source fields, CRM schema, fictional People, appointments, transcripts, call metadata, Drop-ins, receptionist references, relevant settings, provenance and relationships.
- Retain the report association, asset references, approval state and enough date information to refresh fictional records. Preserve the personalized version if the industry template later changes.
- Exclude credentials, access tokens, payment information, real call recordings and unapproved presentation activity. Avoid copying voice or portrait binaries into JSON. Keep import credentials outside the ordinary snapshot payload and exported reports.

### Reset

Clear the active prospect's profile, services, staff, schedules, knowledge, active assignments, People, appointments, notes, history, transcripts, generated activity and temporary state. Remove old prospect data from active views, searches and call context. Prevent pending tasks, callbacks or stale caches from crossing into the next presentation.

Preserve the shared account, its sign-in, demo flag, routing restrictions, Demo Line, Demo Email, shared agents, industry templates, saved snapshots and their referenced voices, portraits and private creations. Keep the workspace unavailable for new preparation until reset completes.

### Restore

Select an approved saved prospect. Apply the owner gate if a demo is active. Recreate the records and remap their links, rebase date-dependent fiction, reconnect both receptionists and restore the custom default. Rebuild the correct business knowledge and invalidate stale context. No repeat research or asset generation should be necessary for an intact snapshot. Surface missing assets or failed steps instead of silently substituting a different voice or business.

### Delete Demo

Provide one confirmed action to permanently remove a prospect. Show what will be removed and what must be retained. Remove exclusively owned snapshots, reports, data, private receptionist records, portraits, preview assets, provider voices and prospect-specific knowledge documents. Include any other exclusively owned files or references. Apply the owner reset rules if the prospect is currently loaded.

Never delete shared templates, catalog receptionists, shared ElevenLabs agents, another demo's resources or anything needed by a real customer. Verify each storage and provider operation. Report partial failures and allow safe retry without requiring manual hunting. Automatic expiration is deferred.

**Engineering checks** — Save prospect A, interrupt a save, recover the last good version, reset, load B and verify no A data appears. Restore A and verify links, dates, exact assets and knowledge. Check deletion with shared and transferred assets, plus a provider cleanup failure. Distinguish verified removal from an accepted deletion request.

## Phase 7 — Preparation report and human approval

**Outcome** — The rep can understand what is ready, what was invented and what still needs attention before presenting.

- Deliver a polished, easily scanned **interactive webpage with PDF download**. Follow Nodemere's design throughout. Link it from the relevant Locker entry.
- Include business overview, contact details, hours and timezone, complete services and prices, staff profiles and schedules, policies, FAQs, both receptionists and the selected default.
- Summarize prepared CRM data, appointment activity, fictional call history and Calendar Drop-ins. Clearly mark fictional information, source-backed facts, corrections, gaps, unresolved disagreements and items requiring review. Provide access to supporting sources.
- Let the human inspect the account, correct details, provide missing information, evaluate both receptionists and test the experience. Refresh the report after corrections. Require human approval before presentation and preserve the approved starting state.
- Do not add an autonomous AI rehearsal or automatic demo-testing step. Engineering verification of the product and its safeguards is still required.

**Engineering checks** — Compare the webpage and downloaded PDF with the same saved version. Check long catalogs, missing fields, fictional labels, page breaks, readability and mobile layout. Verify that pending review, failed save and human approval remain distinct states.

## Phase 8 — Customer conversion and persistent import review

**Outcome** — A new customer can import the verified business setup in one operation while protecting existing account data.

### Entry and access

1. The customer signs into their own ordinary Nodemere account and chooses **Settings → Import from Demo**.
2. A standard Nodemere modal asks for **Demo ID** and a **fixed eight-digit numeric code unique to that demo**. Preserve leading zeroes. No rotating code or routine expiry. Keep reset approval separate.
3. Verify the authenticated user's permissions, code and authorized destination before showing prospect information. Do not expose a browsable list of other businesses. Recommended safeguards include limiting failed attempts and protecting stored codes while allowing authorized owner retrieval.
4. Keep the user informed while checking access, gathering eligible records and comparing them against the destination. Use real stage names and progress indicators. Show a percentage only when measurable.

### Persistent review panel

Use the existing detached audio player as the behavioral reference. Keep the comparison available across dashboard pages. Allow minimize and reopen without losing progress. A user should be able to inspect Settings, change an existing bio and return to the same import.

- Show a compact list of categories, counts and readiness. Distinguish ready items, conflicts, skipped items and anything requiring attention.
- Include **Recheck** to read current customer data again, identify new or resolved conflicts, refresh counts and preserve decisions only where the underlying values are unchanged.
- Import all eligible categories together. Do not require a checklist of individual categories. Only genuine conflicts need a choice.
- Preview the existing and proposed values. Offer **Keep existing**, **Overwrite**, and **Append** where compatible. A partial bio counts as existing content. Never silently splice, duplicate or replace it. Append applies to suitable text, not prices, identifiers or scheduling values.
- Require final confirmation before any writes. Revalidate changed data before applying decisions. Show progress and a final summary of added, updated, retained, skipped and failed items. Make retries safe.

### Transfer boundary

| Eligible after verification | Always exclude |
|---|---|
| Real business identity, contact details, About, hours, timezone, policies and FAQs | Invented facts, unverified placeholders and generic example text |
| Actual services, pricing, staff, verified schedules and business-specific settings | Fictional People, preferences, notes, appointments, call logs, transcripts and presentation activity |
| Custom receptionist, associated voice and portrait | Demo Line, Demo Email, demo routing, demo flag, import secrets, billing details and demo-only restrictions |

Use explicit eligibility and provenance, including for mixed text. Do not copy the full snapshot into production. Customer approval of a genuine correction can establish a verified value. Approval to present the demo alone cannot. Preserve customer ownership, plans and existing relationships. Transfer or safely reference the custom assets so later demo deletion cannot break the customer's receptionist. Rebuild knowledge for the destination business.

**Engineering checks** — Exercise wrong credentials and unauthorized access, an empty account, a partially completed account, duplicate records, navigation and recheck, edits after scanning, all conflict choices, cancellation before confirmation, retry and summary accuracy. Verify the resulting customer records and receptionist. Delete the source demo in a controlled test and verify the customer assets remain usable.

## Technical evidence and implementation risks

Planning review used the Nodemere production-branch checkout at `43dcf37`, X Lead's separate v4 checkout at `70dc6cb`, and read-only ElevenLabs configuration inspection. Recheck the active provider branches and deployed backend revision before implementation. The Render revision was not confirmed. No live end-to-end call, demo preparation or customer import was proven by that inspection.

| Area | Reference and implication |
|---|---|
| Settings and onboarding | [SettingsPage.jsx](../src/sonar/pages/SettingsPage.jsx) and [Onboarding2Page.jsx](../src/pages/Onboarding2Page.jsx). Settings supports service JSON and schedule imports. Staff profiles have separate management. Do not assume a complete staff roster importer exists. The onboarding service save can replace existing rows. Avoid reusing it blindly for customer import. |
| Persistent UI | [SonarDashboard.jsx](../src/sonar/SonarDashboard.jsx) mounts [PersistentAudioPlayer](../src/sonar/contexts/AudioPlayerContext.jsx) outside individual pages. Inspect the live behavior before building the floating review. |
| Calls and tools | [main.py](../backend/main.py) contains `twilio_inbound_webhook`, `route_call_compat`, `legacy_server_tool`, `gate_intercom_write` and `persist_elevenlabs_event`. Trace registration, the separate startup webhook, tool authorization, asynchronous outcomes and actual database changes. |
| Outbound paths | [scenario_engine.py](../backend/scenario_engine.py), [scheduled_calls.py](../backend/scheduled_calls.py), [drop_ins.py](../backend/drop_ins.py), [outbound_payments.py](../backend/outbound_payments.py) and [email_delivery_service.py](../backend/email_delivery_service.py). Verify restrictions at final delivery points, including delayed actions. |
| Agent routing | At inspection, Inbound and Intercom routed 100% to branches named `testing`. Outbound Agent, Activations and Scenarios Agent used Main. Inspect live tool schemas rather than assuming Main represents production. |
| Appointment tools | The active inbound availability schema lacked a time field. The update tool lacked the status field expected for cancellation. The backend can return a skipped result even with an OK status. Verify exact-time bookings and cancellation before promising them. Treat unrelated production fixes as separate decisions. |
| Knowledge | [intercom_knowledge.py](../backend/intercom_knowledge.py) renders About, policies, FAQ, services, staff, hours and receptionist stories. Refresh is asynchronous. Inbound may use an empty override and outbound may omit its override on a cache miss. Confirm effective business isolation and freshness across calls and Intercom. These are risks, not evidence of a leak. |
| Receptionist lifecycle | [Private catalog](private-receptionist-catalog.md), [receptionist_catalog.py](../backend/receptionist_catalog.py) and [voice_design.py](../backend/voice_design.py). Saved creations and hired records have distinct ownership and lifecycle rules. Verify restore, default routing, quota and production transfer. |
| Templates | [Drop-ins](drop-ins.md) and [drop_in_templates.py](../backend/drop_in_templates.py) describe the existing industry and status grouping. Reuse compatible presets. |
| X Lead reference | In the separate X Lead repo inspect `backend/xlead/research.py`, `collection.py`, `identity.py`, `maps_discovery.py` and `apify_metering.py`. Existing evidence extraction can omit short menu lines. Preserve individual names, prices and variants in the demo extractor. |
| Workspace boundaries | Follow [repository instructions](../AGENTS.md) for private test records. The existing loopback test connection is scoped to workspace 21. It is not authorization to use that workspace as the shared sales account. |

## Decision record

| Earlier discussion | Current direction |
|---|---|
| One account per rep or simultaneous demos | One shared account, one active presentation. |
| A reset PIN, rotating reset key or code to start presenting | Owner approves or denies a reset in Locker. No rep reset code or presentation-start code. |
| Preparing the next prospect while the current one is active | The skill can check status only. No prospect preparation before successful reset. |
| Six-digit or expiring customer import code | Demo ID plus a fixed eight-digit code for each saved demo. |
| Leaving the call history empty or generating recordings | Fictional transcripts and metadata with current relative dates. No fictional audio. |
| Researching customer reviews, hiring or sales pain points | Excluded. Focus on operating facts relevant to Nodemere. |
| Industry Scenarios and Drop-ins | Keep Calendar Drop-ins. Exclude Scenarios. |
| Automatically testing each prepared account | Human testing and approval. No automated demo rehearsal. |
| Separate ElevenLabs agents and custom conversation prompts | Reuse existing agents and prompts initially. Tailor the Audition voice prompt. |
| Automatically filling blanks only or overwriting everything | Import all eligible information together after a conflict review and confirmation. |
| Automatic deletion after a fixed period | Deferred. Provide owner-controlled permanent cleanup. |

## Open decisions and setup checklist

Resolve items when their phase needs them. Do not treat suggested answers as approved requirements.

| Phase | Outstanding work or question |
|---|---|
| 1 | Keagan identified his personal owner login and chose notifications in Locker and on the owner dashboard. The separate login has not been created. Requests record the signed-in identity. The initial policy blocks reset during known active calls. |
| 1 | Purchase and configure the **Demo Line**, determine how the presenting rep answers it, and create the **Demo Email** inbox. Confirm how inbound demonstration calls reach the shared receptionist. |
| 2 | Configure Nodemere's own Apify token and validate the Compass adapter live. Validate any specialized booking actor before enabling it. Research receipts retain provider usage. Decide later whether to expose usage in the interface. |
| 3 | Initial salon defaults are in the Phase 3 handoff. Check them against the first approved demo business when provisioned. |
| 4 | Manual reset request and resume are the initial behavior. Verify the hosted connection, roles, actual account availability and each ChatGPT surface before distributing to reps. |
| 5–6 | Verify voice capacity, default receptionist selection, report and portrait storage, and what counts as a save-worthy edit during a presentation. |
| 6 | Locker uses existing owner/viewer roles, owner-only code reveal, saved version recovery, retryable cleanup, and a manual Mark presented action. Verify actual hosted storage and provider deletion in the dedicated demo. |
| 8 | Set duplicate matching rules for staff and services, destination account linking, import-code reuse after conversion, treatment of production plan limits and whether the premade receptionist also transfers. |

## Phase handoff record

After each authorized phase, update its status above and append an entry below. Keep the next phase pending until Keagan approves it.

| Record | What to capture |
|---|---|
| Scope | Phase, owner approval, settled changes, remaining questions and next authorized action |
| Changes | Files, migrations, configuration, external resources and rollback steps without secrets |
| Proof | Exact checks and outcomes, distinguishing code inspection, automated tests, browser verification, saved records, provider delivery and deployed behavior |
| Gaps | Failed or unverified paths, dependencies, blockers and follow-up decisions |
| Release | Commit and environment if applicable, deployed revision, and what was actually verified there |

**Initial entry** — Planning and research consolidated. No implementation phase started. Next decision is authorization for Phase 1.

### Phase 1 handoff · v208.10

**Scope** — Local implementation only. The owner signs in separately. The rep requests a reset in Settings → Account. Locker and the owner's dashboard show pending requests on load, on focus and every 20 seconds while visible. The owner can deny, confirm a reset, reset directly, or grant and revoke read-only Locker access. A shared login identifies the account that requested a reset. It cannot establish which human used it.

**Activation order**

1. Apply `sql/2026_12_22_demo_control.sql` to the intended Nodemere database before releasing the API. It extends the existing workforce session RPC and defaults every business to ordinary operation. Verify session authorization and service-only access to the controls. Deploy the matching backend and dashboard together. Restart workers to discard pre-activation caches.
2. Run `scripts/configure-demo.sql` via an administrative psql connection with the `owner_email` variable set to the confirmed personal login Keagan provided. This resolves a verified Auth UUID. With that variable alone Locker shows an unassigned workspace. No email address or password belongs in the repository.
3. After Keagan creates the dedicated login and empty business, verify their IDs. Run the same script with `owner_email`, `demo_login` and `demo_business_id`. Do not repurpose an existing customer or private test workspace. The script checks the login, membership, absence of billing identifiers and operational records. Only one business can be designated.
4. Set server variables `NODEMERE_DEMO_LINE` (one E.164 destination) and `NODEMERE_DEMO_EMAIL` (one inbox) when provisioned. Unset or invalid destinations block delivery. Arrange the inbound and outbound originating line separately from the destination. Verify routing, active branches, tool behavior, prompt overrides, actual receipts and billing isolation with controlled contacts before use. No live provider configuration was changed.
5. In Locker confirm the workspace, end calls, then reset. An unsaved-work warning precedes approval. This phase clears active records without a prospect snapshot. Reserve real presentations until Phase 6 adds snapshot protection. A busy or failed cleanup leaves preparation blocked. Check call status or the recorded database error code before retrying.

**Implementation** — The backend uses authenticated membership and signed call context. It simulates payments with existing local handlers, uses Pro feature access for the demo without subscribing, and blocks live billing, connected mailboxes, Scenarios and ordinary account reset. Outbound calls and transfers use the configured destination. Document and verification mail uses the dedicated inbox. Knowledge, call bindings and Intercom rows are scoped to a reset generation. A successful transaction increments it and preserves the login, memberships, routing, audit trail and generated receptionist assets. The service-only `nodemere_claim_demo` RPC consumes readiness once. No preparation worker, research or restore path has been added.

**Local proof** — The offline Python suite passed 214 checks including middleware, role boundaries, synthetic People and appointment writes, payment simulation, provider request interception, TwiML, stale tool tokens and delayed webhook bindings. Existing test fixtures now support the current paginated synchronous appointment reader and raw Twilio form body. `python -m backend.check_demo_postgres` ran the migration and both operator setup steps on an isolated PostgreSQL 17 fixture, including forced rollback, cross-business preservation and one winner among eight claim attempts. `npm run build` passed with existing CSS import order, bundle size and browser data warnings. `python scripts/verify-demo-ui.py` exercised the actual Vite components at localhost:5173 in Chrome at 1366 and 390 pixels with simulated authentication and API responses. This is component testing. No live login, actual delivery, production migration or end-to-end provider call was tested.

**Rollback** — Stop access and workers for the dedicated workspace before reverting the application. Keep its login disabled and retain its demo marker and audit records. Never run an older backend against an accessible demo account. If reverting the session RPC, use the preceding workforce session migration after draining the new code. Review retained assets separately. No automatic down migration deletes customer or demo records.

**Next authorized work** — None beyond Phase 1. The demo account, destinations and live verification remain outstanding. Await Keagan's explicit green light for Phase 2.

### Phase 2 handoff · v208.11

**Scope** — Keagan authorized Phase 2. The result is a backend research engine and versioned structured evidence report. Phase 4 will provide its authorized ChatGPT workflow and write operations.

**Implementation**

- `backend/demo_research.py` provides `research_demo(store, generation, target)`. The service-side caller must have claimed the ready generation via Phase 1's `nodemere_claim_demo` RPC. The function verifies the generation, preparing state and absence of a pending reset before provider work, throughout research and before returning. If approval or generation changes, the result is discarded. There is no public research endpoint yet.
- `ResearchTarget` accepts the business name, website, location, phone, listing ID and supplied facts. Set the website and single-location confirmation flags only after the human confirms those details. The engine asks for an exact location when competing candidates or uncertain identities remain. A user-confirmed website can be researched when Maps is unavailable, and that limitation is recorded.
- `backend/demo_research_web.py` retrieves public HTTP(S) pages using pinned public IP addresses, redirect restrictions, robots policies and crawl delays. It follows relevant site links, detail pages and sitemaps, preserves short price lines and supports text PDFs. It excludes account, transaction and review routes. External booking pages must be verified independently by public address or phone and matching business name. Public catalog links within the same verified venue can be followed.
- The default run budgets are 150 website pages, 12 sitemaps, 15 linked booking sources, up to 20 catalog detail pages per verified venue, 160 extraction chunks and 15 minutes. These are resource limits, not a claim of complete coverage. Unavailable URLs, duplicate content, incomplete extraction, unverified locations and outstanding URLs are reported. Image-only PDFs and unsupported documents require human review.
- `backend/demo_research_facts.py` and `backend/demo_research_providers.py` retain evidence for exact values, each service and variant, prices, durations, operational hours, staff, policies and FAQs. Price representation preserves fixed, starting, range, free, quote, and explicitly unavailable forms. Published schedules and appointment-slot availability remain distinct. Conflicting options and their sources are retained. The rep may confirm the correct option, and missing important details are grouped for review. Fictional filling remains a later preparation step.
- A bounded 24-hour in-process cache deduplicates successful public results and provider extraction work, retaining original observation timestamps. It does not persist across process restarts. Per-run receipts expose Maps run IDs, reported charges, extraction model, token usage, failures with unconfirmed usage and cache hits. The report is JSON-serializable and returned to the trusted caller for later snapshot/report handling.

**Provider setup** — Set `NODEMERE_APIFY_TOKEN` on the Nodemere backend using a separately authorized Apify token. The adapter also recognizes `APIFY_API_TOKEN` and `APIFY_TOKEN`. It uses [Compass Google Maps Scraper](https://apify.com/compass/crawler-google-places/input-schema), with one precise query or listing ID, no reviews or contact enrichment, and a $0.50 actor-run charge parameter. Paid actor requests are pending credential provisioning. Keagan subsequently selected the Business Scraper preset (`@preset/business-scraper`) in the Nodemere OpenRouter workspace. Configure `NODEMERE_DEMO_OPENROUTER_API_KEY` with an inference key created in that workspace. The backend checks the key's workspace identity before extraction and sends the full existing extraction prompt in every request, along with the strict JSON schema. The preset controls model routing. The normal OpenRouter key belongs to a different workspace and cannot resolve the preset. Direct website retrieval remains the default. [Apify run options](https://docs.apify.com/api/client/js/reference/interface/ActorStartOptions). [OpenRouter preset configuration](https://learn.openrouter.ai/courses/control-routing/use-a-preset).

**Booking actor review** — [Fresha venue scraper](https://apify.com/spacetime_actor/fresha-venues-scraper/input-schema) documents direct venue URLs and service details. [Booksy Business Scraper](https://apify.com/piotrv1001/booksy-business-scraper) documents profile input and service pricing. A suitable direct-location Vagaro actor remains unverified. These candidates need actual exact-venue results, complete menus, acceptable pricing and source permission checks before adoption. The engine records unavailable catalogs and review questions, so an untested paid actor cannot silently supply facts.

**Verification** — 238 offline automated checks passed, including 24 new Phase 2 checks and the 214 Phase 1/regression checks. The synthetic full-engine test followed 35 individual service links beyond X Lead's standard page budgets and handled alternate branches, distinct stylist price tiers, duplicate content, robots blocking, incorrect booking locations, prices available exclusively from a linked booking provider, PDF text, and human confirmation of conflicting values. Public-source testing on Avant Hair independently retrieved policy, haircut/style, color and staff pages and used Nodemere's configured OpenAI model to extract grounded facts. The matching published examples included the $50 starting haircut, 13 color-menu prices, staff names and the cancellation notice. The first bounded four-page live engine run returned 90 fact groups and correctly reported its partial result. It also revealed that historical sitemap posts were taking priority over navigation. The correction prioritizes navigation and skips archival sitemap posts. A fresh read-only traversal retrieved the haircut/style, appointment-information, color and wedding/event service pages without visiting those old posts. A GlossGenius service page exposed price and duration lines. [Avant haircut/style](https://avanthair.com/haircutstyle/), [color menu](https://avanthair.com/colortexture/), [team](https://avanthair.com/meet-our-team/), [policies](https://avanthair.com/policies/), [GlossGenius catalog](https://4d.glossgenius.com/services). All public tests used read-only retrieval. No appointment was created or contact made.

**Gaps** — An Apify token is not configured in Nodemere, so the Compass actor input, polling, deduplication, failure handling and receipts were exercised with synthetic responses. A live paid Maps result, specialized actor results, and full production workflow remain unverified. Phase 1 activation is still pending. The engine does not provision or populate a business during this phase.

**Next authorized work** — Phase 3 remains pending Keagan's explicit approval.

### Phase 2 provider update · v208.12

Keagan selected the Business Scraper OpenRouter preset and supplied a dedicated inference credential for the Nodemere workspace. The local backend environment now contains the verified credential. Production configuration remains pending. The preset receives Nodemere's full research system prompt and strict structured-output schema on each extraction call. The backend validates the workspace before sending a request and records the routed model and token usage.

The updated extraction contract and 240 total automated regression checks passed. A live request through the configured preset returned 32 source-grounded facts from Avant Hair's public haircut and styling menu, including the published $50 starting haircut. [Avant Hair menu](https://avanthair.com/haircutstyle/). Phase 3 remains pending approval.

### Phase 3 handoff · v208.13

**Scope** — Keagan authorized the salon template and connected history. [demo_salon.py](../backend/demo_salon.py) generates a read-only, JSON-serializable plan for one successfully reset and claimed demo. It shares the preparation check in [demo.py](../backend/demo.py) with Phase 2 and rechecks before returning. A pending reset, expired generation or unclaimed account stops generation.

**Initial defaults** — The following sizes and fields are implementation choices. A fully available test salon produced 12 fictional clients, 35 appointments, 8 calls and 13 Calendar Drop-ins. Limited availability can reduce those counts.

- People intake asks for first name, last name, phone and preferred stylist. The four salon fields are hair texture, styling goal, preferred stylist and last service. Completed visits supply the last service and stylist. Fictional contacts use reserved 555 numbers and `.invalid` addresses. The plan labels industry presets and fictional activity separately. It contains no prospect profile, service or staff writes, Scenarios, live destinations, consent evidence or recordings.
- The calendar uses the actual business timezone, business hours, staff shifts, supplied closures and existing appointments. It leaves a slot open for a live booking when possible. Missing opportunities appear in warnings. A reschedule pairs a cancelled original with a confirmed replacement and a transcript referencing both. The prior weekend means the most recent completed Saturday and Sunday. Calls use structured turns, summaries and outcomes. An early-morning run skips a call that could not yet have finished.
- Drop-ins share the dashboard's starter identifiers and prompts. Pending gets Confirm, Reschedule and Cancel. Confirmed gets Reschedule and Cancel. Cancelled gets Reschedule. Completed gets Rebook, Google Review, Check In, Thank You and Request Feedback. Missed gets the existing Reschedule and Rebook templates. Opening the dashboard twice did not duplicate them in the isolated API test.

**Integration contract** — Call `salon_demo(store, generation, offerings, closed_dates=..., now=...)` with the trusted server store, resolved `Offering(service_id, staff_id, minutes)` values, ISO closure dates and an optional timezone-aware presentation time. Service rows lack duration and staff relationships. Resolve those from research or human input before calling, retaining their origins. Unknown shifts are unavailable. The test salon pairs a 45-minute haircut, 90-minute highlights and 60-minute blowout with three different team members. No staff names or service durations are assumed for prospects.

Phase 4 must check authority at write time, save the plan through scoped operations and map the returned People rows by local reference. `link_history(plan, saved_people)` checks identities and resolves the numeric customer IDs for appointments and calls. Save appointments before their linked calls. Phase 6 must keep the template version and resolved inputs, remap IDs and rebuild the dated activity when restoring. The generator itself does not save, reset or restore an account.

**Proof** — 301 focused offline checks passed, including 52 in [test_demo_salon.py](../backend/test_demo_salon.py). The tests exercised scoped inserts in memory, actual intake and Intercom handlers with a simulated database, weekend inbound filtering, transcript retrieval, customer and booking lookups, audio denial, schedule conflicts, DST, local midnight, time refresh and reset interruptions. A separate seeded sweep passed 365 presentation dates across seven timezones with varied closures, shifts and one to three stylists. No external calls, browser sessions, live account changes or production deployments were part of this phase.

Run the focused suite from the project root in PowerShell. This environment needs plugin autoload disabled and plain assertions for its older pytest version. Avoid unfiltered discovery because some older scripts contact providers.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest --assert=plain -q -p no:cacheprovider backend/test_phase1_security.py backend/test_phase2_security.py backend/test_demo_control.py backend/test_demo_research.py backend/test_drop_ins.py backend/test_intercom_knowledge.py backend/test_outbound_payments.py backend/test_overage_billing.py backend/test_scheduled_calls.py backend/test_workforce_session_fast_path.py backend/test_schedule_rules.py backend/test_appointment_tool_read.py backend/test_people_import.py backend/test_demo_salon.py
```

**Separate regression finding** — The older `backend/test_phase4_security.py` suite had 43 passes and 25 failures involving logging, authentication and authorization checks. The same 25 test names failed on an isolated copy of commit `2daf033` and the working tree. These need separate investigation before deployment. That suite predates the sales-demo roadmap.

**Release and rollback** — Local only. No new migration, credentials or provider setup. Reverting the Phase 3 commit removes the generator and restores the prior inline preparation and Drop-in helpers. The dedicated demo login, production provisioning and live Intercom verification remain outstanding. Await Keagan's explicit approval for Phase 4.

### Phase 3 expansion · v208.14

**Scope** — Keagan authorized a larger salon dataset only. [Salon history](../backend/demo_salon_history.py) supplies the fictional people, booking patterns, phone conversations and dated notes for [salon-v2](../backend/demo_salon.py). This supersedes the original volume defaults. The first 12 clients still anchor recent activity. Seeded variation keeps identical inputs repeatable. Staff, services and schedules come from the loaded catalog and approved pairings. The generator checks existing bookings across the full history window and preserves a live booking opportunity where possible.

**Reference run** — With the three-stylist fixture dated December 22, 2026, the plan contained 200 distinct clients, 1,799 appointments, 400 phone transcripts and 13 Drop-ins. There were 1,405 completed, 252 cancelled, 83 missed, 34 confirmed and 25 pending visits. The cancellation count includes the original slots for 48 reschedules. Profiles included nine customers added in the past 30 days and longer-standing clients whose records predate the activity window. Notes ranged from 250 to 586 characters. Some no-shows have a reason tied to a phone call. Others remain unexplained. Two concerns or recovery calls had a subsequent completed visit and six did not. All incidents are fictional.

**Verification** — 314 checks passed using the focused suite above plus `backend/test_business_intelligence.py`. The 63 salon checks cover detailed profiles, call and appointment chronology, cancellations and moves, attribution of completed haircuts across stylists, report counts, closures, existing bookings, relative dates, call playback denial and account isolation. An additional sweep checked 42 combinations of dates, time zones, shifts and one to three stylists. Valid schedules produced 1,310–1,802 bookings per plan. When capacity is tight, the generator skips visits and reports shortages.

**Local performance** — One warm-up and ten timed runs produced identical compact JSON (1,370,078 UTF-8 bytes). Median generation took 338 ms, serialization 12 ms, customer linking 1.5 ms and the existing business report 44 ms. These measurements use the in-memory test store. Live Supabase paging, network overhead, dashboard rendering and provider latency remain unmeasured. The shared-service test counts completed haircuts directly from the fixture. It does not establish that a live voice agent can answer that question.

**Release** — Local commit only. No migrations, provider activity, production writes or changes to Intercom. Reverting this expansion returns to the small salon-v1 plan. The earlier security suite findings and live provisioning gaps remain open. Phase 4 has no authorization.

### Phase 4 handoff · v208.15

**Scope** — Keagan authorized the manual salon preparation workflow. This supersedes the Phase 3 hold. Phase 5 remains on hold. No receptionist selection, Audition generation, snapshot service, presentation approval system or customer import was added.

**Rep workflow** — The [private skill](../plugin/nodemere-demo/skills/prepare-nodemere-demo/SKILL.md) starts with `demo_readiness`. If blocked, use Settings → Account → Request Demo Reset and wait for Locker approval. There is no automatic reset, background prospect work before reset or automatic restart. Use the shared demo sign-in. The initial permission is a signed-in OWNER or MANAGER of the dedicated demo, subject to the existing workforce and MFA checks. A shared sign-in identifies the account, not the individual human.

- The [MCP function](../supabase/functions/nodemere-demo/handler.ts) forwards the user bearer only to five fixed [preparation routes](../backend/demo_preparation.py). It contains no general CRM, Locker, reset or delete tool. The ordinary Nodemere plugin and the local private workspace connection are unchanged.
- `demo_research` claims one successful reset and starts Phase 2 in a backend background task. Poll readiness for the latest revision. Inspect the current target before resuming. A new request cannot replace it. Resolve ambiguous locations first. A verified listing can be used without another lookup when the preparer confirms there is no official website.
- `demo_inspect` pages through questions, facts and evidence, supplied details, answers, choices, services, staff, assignments and fictional fields. `demo_preview` records a complete review. Use zero-based conflict choices and confirmed corrections. The [catalog adapter](../backend/demo_catalog.py) keeps evidence, decisions, preset fields and fictional defaults separate. A fictional gap requires authorization. Review any ambiguous shift, unsupported currency, calendar exception or uncertain assignment. No consent, real billing or direct outreach is generated.
- `demo_apply` requires confirmation of the latest preview. The [service-only migration](../sql/2026_12_23_demo_preparation.sql) shares the Phase 1 lock order. It rechecks the actor, workspace, generation, pending requests, draft revision and empty workspace. The native salon renderer and encryption adapter prepare one transaction. Database-issued People IDs resolve local references before appointments and linked calls are inserted. A successful load requests the existing generation-specific knowledge refresh. Verify its result separately. Prepared data still requires human testing and approval.
- A stale revision must be checked again. On an uncertain apply response, inspect the prepared summary before retrying. A failed research job is retryable with the same inputs. If a worker disappears, the revision can be reclaimed after 20 minutes. Ask before incurring new provider costs. A reset removes the encrypted working draft and invalidates previous revisions. This draft cannot restore a prior prospect.

**Local verification**

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest --assert=plain -q --disable-warnings --tb=short -p no:cacheprovider backend/test_phase1_security.py backend/test_phase2_security.py backend/test_demo_control.py backend/test_demo_research.py backend/test_drop_ins.py backend/test_intercom_knowledge.py backend/test_outbound_payments.py backend/test_overage_billing.py backend/test_scheduled_calls.py backend/test_workforce_session_fast_path.py backend/test_schedule_rules.py backend/test_appointment_tool_read.py backend/test_people_import.py backend/test_demo_salon.py backend/test_business_intelligence.py backend/test_demo_preparation.py backend/test_manager_permissions.py backend/test_workforce_mfa_policy.py backend/test_sensitive_field_encryption.py backend/test_phase57_security.py
python -m backend.check_preparation_postgres
Push-Location supabase/functions/nodemere-demo
deno fmt --check
deno lint
deno check --frozen index.ts
deno test --frozen --allow-net=127.0.0.1 index_test.ts
Pop-Location
python scripts/package-demo-plugin.py "$env:TEMP/nodemere-demo-0.1.0.zip"
```

The selected backend suite passed 368 checks. Seven MCP checks passed, along with Deno lint and type checking. The final concurrent database test produced one load with 200 People, 1,798 appointments, 400 call transcripts, 13 Drop-ins, four custom fields, three services and three staff. It took 1.85 seconds locally. The deliberately corrupted call failed and rolled back the entire load.

The packager uses PyYAML and a new output filename. The skill validator and archive inspection passed. The ZIP contains only the plugin manifest, OAuth configuration, Nodemere icon and skill. MCP tests use a local HTTP listener and a simulated upstream. PostgreSQL tests use a throwaway cluster, representative columns, real envelope guards, synthetic research and test keys. They exercise permissions, competing claims, lost workers, rejected stale writes, a broken call link, concurrent apply and owner reset. They do not contact providers.

**Release gates** — Local implementation only. Supabase function inventory access was denied and the public demo resource metadata URL returned HTTP 404. The private plugin is packaged locally. It has not been saved to ChatGPT, shared or installed. No hosted migration, provider action or deployment was run.

1. Complete the Phase 1 setup and Phase 2 provider configuration. Verify the actual schema and encryption bindings against the migration, then apply it after Phase 1 in an authorized environment. Deploy the matching backend and dedicated `nodemere-demo` Edge Function with [its config](../supabase/config.toml). Keep signing and provider credentials server-side.
2. Verify remote OAuth discovery, the five-tool list, bearer handling, ordinary-account rejection, owner-approved reset and a synthetic load with the correct account. Verify network payload limits, live knowledge isolation and delivery safeguards. Save the private plugin only after verifying the hosted connection. Check real phone, desktop and web sessions before rep distribution. All three remain unverified.
3. For rollback, disconnect the demo plugin, stop new requests and let workers drain. Revert the dedicated function and backend changes together. Disable the new RPC grant, preserving encrypted working data for review. Keep the Phase 1 owner controls and existing plugins in place. Never reset unsaved work as a deployment shortcut.

### Phase 5 handoff · v208.16

**Scope** — Keagan authorized catalog and Audition receptionist preparation, following a successful Phase 4 load. Phase 6 remains on hold.

- The private plugin 0.2.0 adds three authenticated tools for catalog selection, receptionist status and preparation. The skill instructs the agent to review the salon research and catalog, select a premade receptionist, then design an original personality, appearance, voice description and audition script tailored to the prospect.
- The [worker](../backend/demo_receptionists.py) uses Nodemere's existing Studio Voice Design, Audition quota, portrait generation and native save flow. It selects the first returned valid preview and portrait option. The rep can listen and inspect those assets during the required human review. The standard provider audio-quality guidance is applied to the voice prompt, independently of the shared conversation agents.
- The [migration](../sql/2026_12_23_demo_receptionists.sql) records encrypted progress against the prepared generation and signed-in rep. Explicit preparation claims prevent overlapping external work. The final transaction verifies the catalog voice, saved creation, portrait, preview and active hire count, then inserts the premade hire and uses the existing private Audition hire RPC. It sets the custom hire to Online with direction all and the catalog hire to Idle with direction none, matching Nodemere's normal exclusive routing. A rep can switch the call assignment through the existing interface.
- The worker verifies provider voice availability before hiring and requests the normal knowledge refresh after committing. It persists voice ID, portrait, audition preview, voice description, generation and design details in the native creation record. The reset archives saved created receptionists and preserves provider references. Future saved-demo restoration and permanent deletion are Phase 6 work.
- Provider operations are checkpointed. On a safe failure, resume the same design from the persisted stage. Previously saved voices are reused. A provider save whose outcome is uncertain stays blocked until its original record is reconciled. After a candidate ticket expires, an explicit retry can regenerate the same design only if no voice save is pending or completed. A lost worker's lease expires after 20 minutes. Owner approval can reset once the current provider operation finishes. An owner reset request stops further provider steps.
- The dedicated demo receives its existing simulated Pro quota of 15 Audition creations per month. The migration aligns the native quota RPCs with those server-side entitlements. Ordinary account quotas and subscription billing remain unchanged. Retained voices continue to occupy provider voice slots.

**Verification** — The regression suite passed 416 backend tests, including native Audition save and retry tests and the Phase 1–4 checks. The subsequent focused Phase 5 suite passed all 13 tests. The isolated PostgreSQL migration test uses synthetic catalog and Audition records, real native hiring SQL and the actual reset controls. It checks concurrent claims, pending resets, stale workers, expired preview restart, failed hire rollback, exactly two hires, default routing, distinct ordinary quotas and preserved assets after reset. A second local test exercises the FastAPI endpoints, real encrypted checkpoints, simulated provider responses, native pair transaction and successful retry without another save. The routing tests verify both voices through the existing inbound, outbound and Intercom selectors. Seven MCP tests passed, verifying all eight tools, OAuth discovery, input validation, bearer forwarding and error handling using a loopback listener. Deno type checking and lint, the skill validator and private ZIP package also passed.

Reproduce the checks with `python -m backend.check_demo_receptionists_postgres`, the Phase 4 backend suite plus `backend/test_voice_design.py backend/test_receptionist_catalog.py backend/test_created_receptionist_archive.py backend/test_demo_receptionists.py`, and the Phase 4 Deno and package commands with a new 0.2.0 output path. The older catalog hire retry test now models the normal endpoint's existing routing update.

**Activation** — Local commit and private plugin package only. Production still needs the dedicated login, Demo Line, demo inbox, Phase 1 and Phase 4 migrations and Phase 5 migration. Verify the native Audition reservation, claim and hire RPCs in the target schema before migration. Confirm ElevenLabs design/save/read permissions, voice-library capacity, OpenRouter portrait generation, real media payload sizes and storage access. Then verify the actual two hires, preview playback, portrait rendering and inbound/outbound/Intercom selected voice in an authorized dedicated demo. Hosted ChatGPT installation and all live calls remain unverified. No provider voice was created during offline testing. Phase 6 awaits separate approval.

### Phase 6 handoff · v208.17

**Scope** — Keagan authorized Locker, snapshot persistence, reset, restoration and permanent prospect cleanup. Phase 7 remains on hold.

- Locker retains the existing owner and viewer permissions. It separates the active workspace, reset cleanup, saved businesses and reset history. Owners can save, save changes, save and reset, reveal the fixed eight-digit code, check assets, mark the presentation date, restore and confirm deletion. Viewers see metadata without import credentials or management actions. Preparation reports show their pending association until Phase 7.
- The [migration](../sql/2026_12_23_demo_snapshots.sql) keeps versioned encrypted JSONB prospect records and a separately sealed import credential with a salted hash. A server-calculated setup fingerprint drives Not Saved, Saved, Unsaved Changes and Save Failed. A failed or conflicting save retains the last successful version. Save and Reset verifies the same fingerprint again within the reset transaction.
- The [snapshot service](../backend/demo_snapshots.py) freezes the salon-v2 prepared history, source evidence, fictional origins, service/staff pairings, catalog, configuration, schedules, CRM schemas, Drop-ins and exact receptionist references. Manual configuration changes retain separate unverified provenance. Presentation call activity, incidental People edits, appointments and recordings are excluded from the saved baseline. Deliberately reviewed changes to fictional activity can be handled in Phase 7's approval flow. The stored template version and frozen baseline must be retained when adding future versions.
- Owner-confirmed restore requires a successfully cleared workspace, matching saved version and intact catalog/custom voice, portrait and preview references. The salon-v2 renderer rebuilds dated fictional activity using the saved inputs, remaps service and staff identifiers, links database-issued People IDs, reactivates the exact custom creation and its existing hire, and selects that voice for both directions. Preparation and receptionist checkpoints are recreated for the demo login. The restored account requests the existing generation-specific knowledge refresh. Saved drafts retain draft status pending human approval.
- An owner-approved reset captures managed activity file references and signed-generation provider conversations before deleting database records. The [cleanup worker](../backend/demo_snapshot_cleanup.py) removes generation-specific provider knowledge, verified owned conversations and exclusively linked uploaded files, confirming absence. It does not delete shared agents. The readiness and claim RPCs block new work while cleanup is pending. A failed cleanup stays visible and retryable. A reset without saving retains an unsaved cleanup entry when prepared data or custom assets need management.
- Delete Demo shows scope and shared-resource retention. For an active saved demo, the same confirmation first invokes the existing owner reset, then runs cleanup and deletion. For other demos, it checks saved-version identity and references. The worker verifies the original custom voice and storage location, protects references in other snapshots, native catalog records and real customer workspaces, and verifies absence after each removal. A partial failure preserves the management entry for retry. An ambiguous native Audition save requires reconciliation before deletion. A future customer import must honor the deletion state and protect transferred assets.
- Knowledge synchronization checks the current generation before creating, updating or attaching demo documents. Reset cleanup clears generation-specific cache entries. Provider-dependent operations, including knowledge generation, storage and deletion, require live verification after deployment.

**Local verification** — `python -m backend.check_demo_snapshots_postgres` runs a disposable PostgreSQL cluster with Phase 1–6 migrations, actual service-only RPCs and encryption, and mocked provider calls. It covers save/failure/retry, fixed codes and viewer access, blocked preparation during cleanup, generation reset, a second prospect, the first prospect's exact assets and linked current-dated history after restoration, protected shared customer assets, failed cleanup/retry and active-prospect deletion. The regression suite passed 429 backend tests, including the new cleanup and signed-conversation tests. The Vite production build passed with existing stylesheet/chunk-size warnings. The local Chrome browser fixture exercised desktop and mobile Locker layouts at 1280 and 390 pixels, concealed and revealed credentials, save/reset, restore, deletion confirmations for both active and inactive snapshots, and viewer restrictions. The fixture uses synthetic state through the actual Locker component and never contacts user accounts or providers.

**Activation** — Apply the Phase 6 migration only after the preceding demo migrations and matching native Audition/knowledge schemas. Deploy the matching backend and frontend. Verify actual provider permissions and signed-context conversation responses, live storage sizes and cleanup behavior using the dedicated testable demo account. The hosted private plugin, dedicated login, Demo Line, Demo Email, provider setup and production calls remain unverified. No live snapshot, voice, document, conversation or customer data was deleted. Phase 7 awaits explicit approval.

### Phase 7 handoff · v208.18

**Scope** — Keagan authorized the preparation report and human approval workflow. Phase 8 remains on hold.

- The [report page](../src/sonar/components/DemoPreparationReport.jsx) opens from each saved Locker entry and the dedicated demo account's Settings. The Locker owner first saves the prepared demo as a draft. The report matches that exact saved version, and it can be searched, navigated by section, expanded to inspect public source references, and downloaded as a PDF. Both views use the same server-derived document model.
- The report covers business overview, contacts, hours and timezone, services and pricing, staff and schedules, policies and FAQs, both receptionist choices and the custom default, saved fictional People/calendar/call summary, Calendar Drop-ins, source options and selections, gaps, fictional defaults and unverified manual corrections. It summarizes synthetic CRM and call data without exporting individual contact records or transcripts. A restored demo refreshes dates in the active account while its saved-version report retains the original reference date.
- The [migration](../sql/2026_12_23_demo_reports.sql) associates a stable report ID with each saved prospect, and approves only the exact version after a manual human attestation. The Locker owner and authorized owner/manager members of the designated demo can approve the current saved setup. Viewers and staff-only members can read their permitted reports but cannot approve. The report requires that the active configuration still matches the saved fingerprint, no reset or cleanup is pending, both receptionists remain hired, and the saved custom voice remains the default. Saving a new version clears prior approval. Recording a presentation is rejected if the active version is unapproved or no longer matches.
- The reviewer can inspect and test the actual demo, correct details using the existing dashboard, and coordinate saving the revised version in Locker. Report approval attests to the demo as reviewed. Fictional and unverified fields retain those labels and are not promoted to transferable facts. There is no automated rehearsal.
- The private plugin package 0.2.1 explains the owner save and report review steps to the preparer. No new MCP tools or provider configuration are needed for Phase 7. The private plugin remains packaged locally pending hosted activation.

**Verification** — 433 backend regression tests passed. The disposable PostgreSQL report fixture applies the real Phase 1–7 migrations, creates and saves a synthetic prospect, verifies PDF content for the saved version, exercises owner/rep/viewer/staff access, rejects stale versions, rejects attempts to record a presentation before approval or after configuration changes, clears approval on a new save, restores the second version and rejects an incorrect default receptionist. The report unit tests cover missing information, selected conflicting evidence, origins, no export of individual fictional contacts/transcripts, and complete pagination of a 100-service catalog. The local Chrome fixture exercises the actual report component and Locker at 1280 and 390 pixel widths, section searches, source links, PDF download, approval confirmation, and read-only viewer access. The downloaded PDFs match the server report model. Poppler rendering was inspected for the first report page and the long catalog page. The Vite build passed with existing stylesheet and chunk-size warnings. Plugin manifest, skill and ZIP validation passed.

**Activation** — Apply the Phase 7 migration after Phase 6 and deploy the matching frontend and backend. Existing saved snapshots receive a report association. Verify account access, real reviewer experience and PDF downloads in the dedicated hosted demo once provisioned. No production report, approval or real call was created during local verification. Phase 8 awaits explicit approval.

### Phase 8 handoff · v208.19

**Scope** — Keagan authorized customer conversion and persistent import review, completing the eight local implementation phases.

- [Settings → Account](../src/sonar/components/AccountLifecycleSection.jsx) exposes Import from Demo for the ordinary account owner. The [review panel](../src/sonar/components/DemoImport.jsx) verifies the Demo ID and fixed eight-digit code before showing the prospect. The dashboard-level provider keeps the panel and choices available during navigation, including minimized state and recheck after saved edits. It previews actual existing and proposed data, defaults conflicts to Keep existing, offers Overwrite and compatible text Append, and asks for confirmation before applying all eligible changes.
- The [conversion service](../backend/demo_import.py) reads the approved immutable snapshot and the customer's native records. It requires field-level genuine research, user-supplied or user-confirmed evidence and excludes fictional values, mixed text, manual unverified changes, dedicated demo contacts, history and internal settings. Verified partial hours can merge into an existing complete schedule. The destination retains its independent call-routing layers. Duplicate service or staff names require resolution. A new service lacking a verified price or a new staff member lacking a verified role is flagged for completion in Settings. Existing records can receive other verified fields.
- The [Phase 8 migration](../sql/2026_12_23_demo_import.sql) binds each review to the authenticated ordinary account owner and a saved approved version. Credentials retain leading zeroes and their existing fixed hashes. The backend limits attempts, prevents conversion of the same saved prospect into a different customer account after successful import, and retains the committed summary for safe retries. The final comparison and native writes run atomically with a fresh fingerprint. Sensitive profile and staff data are encrypted for the destination's own record bindings.
- The custom receptionist is copied as a ready, customer-owned native creation with its original voice, portrait and preview references. It is available in the customer's existing private hiring catalog, through the normal hiring and plan checks. The source deletion plan protects those references. Customer ownership, subscription, routing and existing relationships are preserved. The backend requests a destination-only knowledge rebuild after the transaction and records its request state to avoid repeated submissions; canceled or unfinished reviews are removed with their source snapshot.

**Verification** — 441 backend regression tests passed. See [unit tests](../backend/test_demo_import.py), [disposable PostgreSQL integration](../backend/check_demo_import_postgres.py) and [desktop and mobile browser checks](../tests/check_demo_import_ui.py). The isolated customer tests cover incorrect credentials, rate limits, unauthorized accounts, unapproved sources, empty and populated destinations, duplicate detection, cancellation, stale comparisons, all conflict choices, a forced transaction rollback, concurrent retries, verified-only encrypted writes, destination knowledge refresh dispatch and native receptionist hiring after source deletion. The browser checks exercise the actual import component at 1280 and 390 pixels using synthetic API responses, including cross-page persistence, minimization, recheck, conflict selection, confirmation and summary. The production frontend build passed with existing stylesheet and bundle-size warnings. Native service records have no per-service duration field. Verified service durations and calendar exceptions are flagged for manual review. No real customer records or provider assets were changed.

**Activation** — Apply the Phase 8 migration after Phase 7 and deploy the matching backend and frontend. Verify the hosted workflow with the dedicated demo and a controlled ordinary customer account, including the actual knowledge refresh and original provider assets. Existing production provisioning and private plugin activation remain pending.
