# Nodemere Features

Nodemere is an AI front desk for businesses. Receptionists handle phone calls, manage customers and appointments, collect payments, and run follow-ups. Teams manage the operation through a web dashboard.

[Customer] Customers interact directly. [Internal] Only the team uses it. [Both] The team configures or initiates it and customers experience it. Here, customers are the business's callers and clients.

Access depends on workspace role, plan, connected services, and calling hours. Scenarios are in beta. Outbound calling requires Pro or Ultra. Stripe payments are available on paid plans. Automated texting is disabled at launch.

## Phone calls

- **24/7 answering [Customer]** — Set inbound hours independently of business hours so the receptionist can answer questions and book appointments after closing.
- **Multiple conversations [Customer]** — Handle simultaneous callers without making each customer wait for the previous call to finish.
- **Multilingual calls [Customer]** — Detect the caller's language and respond in that language. The homepage advertises 30+ languages.
- **Caller recognition [Both]** — Match a caller by phone, email, or name. Use their record, preferences, notes, and appointment history to continue the conversation.
- **Customer intake [Both]** — Collect missing details, create a new People record, or update an existing one during the call.
- **Business questions [Customer]** — Explain services, prices, policies, hours, and service areas. Recommend a service or staff member based on the customer's needs.
- **Outbound calling [Both]** — A salesperson can ask the AI receptionist to follow up on a requested estimate, confirm a consultation, or share a service update with a customer who has given permission. Start from Calendar, Tasks, Intercom, or a Scenario. Launch terms exclude cold calling, telemarketing, marketing outreach, and debt collection.
- **Live Handoff [Both]** — Privately brief the available escalation contact on the caller's request. The staff member can accept or decline before joining the caller.
- **Call outcomes [Internal]** — Record the reason for the call, result, missed calls, callback needs, and escalations. Link activity to the customer where possible.
- **Calling controls [Both]** — Identify the AI receptionist, respect Do Not Call, enforce calling windows and usage limits, and require acknowledgment for late outbound hours. Businesses must document permission for operational calls.

## Team and receptionists

- **Receptionist Collection [Internal]** — Browse ready-to-hire receptionists, preview voices and video portraits, and explore age, accent, backstory, and MBTI personality profiles.
- **Nodemere Audition [Internal]** — Name a receptionist, choose gender and age range, refine regional accents, and blend personality traits. Edit the generated voice prompt, set guidance strength, and audition three voices using your own script.
- **Portrait and review [Internal]** — Generate portrait options, review the voice and profile together, and save the receptionist to your private collection for later hiring.
- **Voice Catalog [Internal]** — Search, filter, sort, and preview available voices. Inspect voice details and copy voice IDs.
- **Call roles [Internal]** — Set each receptionist to Inbound, Outbound, All, or Off. See availability and inbound, outbound, failed, and missed call counts.
- **Staff profiles [Internal]** — Add names, roles, photos, contact details, specialties, and booking guidance. Mark staff active or inactive and designate them as team members, managers, or both.
- **Staff schedules [Internal]** — Set bookable hours and escalation coverage separately. Assign one escalation contact at a time.

## Business setup and activation

- **Getting Started [Internal]** — Follow a guided checklist for business setup, hiring, staff availability, phone activation, intake fields, and account security.
- **Business profile [Internal]** — Manage the business name, avatar, industry, contact details, address, time zone, and branding.
- **Knowledge Base [Internal]** — Teach receptionists the business story, operations, service area, credentials, policies, and FAQs. Include rules for deposits, cancellations, warranties, and payment terms.
- **Services & Pricing [Internal]** — Organize services by category with descriptions, suggested wording, prices, and billing units. Support fixed prices, starting prices, ranges, free quotes, and free services. Import services from JSON.
- **Hours [Internal]** — Set independent business, inbound, and outbound schedules. Copy days, review weekly coverage, import or export schedules, and use colorblind-friendly colors.
- **Phone activation [Internal]** — Choose a receptionist number by area code or number pattern. Keep an existing business number by forwarding all or missed calls using carrier-specific instructions.
- **Line verification [Internal]** — Test incoming forwarding, verify outbound caller ID by phone, and manage or release the receptionist number.

## Calendar and appointments

- **Booking [Both]** — Search existing appointments, check business hours and staff conflicts, then book, confirm, reschedule, update, or cancel during a call.
- **Staff matching [Both]** — Match the requested service to staff expertise, availability, and existing bookings.
- **Booking CRM [Internal]** — Link each appointment to a customer, service, staff member, receptionist, source, and notes. Track date, start time, duration, and scenario origin.
- **Appointment status [Internal]** — Track Pending, Confirmed, Completed, Missed, and Cancelled visits.
- **Calendar views [Internal]** — Browse a month, open a day's agenda, and expand a booking to see selected details. Resize the calendar and appointment table or switch between them on smaller screens.
- **Appointment table [Internal]** — Search, edit, assign staff, change status, and manage bookings in a configurable table.
- **Follow-ups [Both]** — Use Drop-ins, scheduled calls, or Scenarios for confirmations, reminders, appointment changes, and post-visit outreach.

## Drop-ins

- **Appointment call buttons [Both]** — Open a booking's actions, choose a Drop-in, and confirm the call. The business's outbound receptionist receives the prompt, customer, service, and appointment details. The appointment's assigned receptionist supplies context.
- **Custom Drop-ins [Internal]** — Give a button a name, purpose, and prompt. Preview it on an appointment and choose which statuses show it.
- **Templates [Internal]** — Search industry-specific suggestions by category. Examples include Confirm, Reschedule, Missing Information, Thank You, Check In, Rebook, Request Feedback, and Google Review.
- **Management [Internal]** — Search, edit, enable, reorder, or remove Drop-ins. Apply the same action to multiple statuses or remove it from one.
- **Call tracking [Internal]** — Link the call to its appointment and Drop-in. Prevent duplicate calls while a request is active or awaiting confirmation.

## People CRM

- **Customer records [Internal]** — Store names, contact details, addresses, preferences, preferred language, best contact time, source, notes, and special instructions.
- **Activity and routing [Internal]** — Track recent calls, messages, outcomes, missed calls, callback deadlines, escalations, assigned staff, and call routes.
- **Contact controls [Internal]** — Record communication preferences and SMS consent details. Flag Do Not Call and Do Not Text.
- **Financial history [Internal]** — Associate customers with balances, invoices, payment status, receipts, and Stripe records.
- **Custom fields [Internal]** — Add text, number, date, yes/no, single-select, multi-select, and document fields. Customize labels, icons, descriptions, options, and colors.
- **Intake rules [Both]** — Choose which details receptionists collect and which to prioritize. Give the AI field instructions for customer intake and booking.
- **Record editing [Internal]** — Search, add, edit, and delete records. Edit cells and notes inline, preview long values, and select multiple records.
- **Import [Internal]** — Map CSV, Excel, or JSON columns. Preview matches and errors, append new people, update notes on matches, or replace the list after review.
- **Export [Internal]** — Download all People records and linked document files in one JSON export, including records outside the current view.

## Table customization

- **People and Appointments [Internal]** — Sort and filter records, hide or reorder columns, freeze columns, resize the frozen area, change row height, and reset layouts.
- **Zones [Internal]** — Group related columns with custom colors for faster scanning.
- **Colorbar [Internal]** — Highlight records using conditional rules with all/any matching, custom colors, gradients, and optional animation.
- **Field visibility [Internal]** — Choose which fields appear in tables and appointment details. People and Appointments have separate configurations.

## Documents and verification

- **Secure upload requests [Both]** — Email a customer a time-limited upload link during a call. Check whether the requested documents arrived.
- **People documents [Internal]** — View, download, rename, or remove files linked to a customer. Open unsupported previews in the file's native app.
- **Caller verification [Both]** — Check the status of a verification session when caller authentication is enabled for an approved workflow. Standard plans restrict identity-dependent requests to authorized people.

## Tasks

- **Schedule a call [Both]** — Choose a customer, title, prompt, date, and time in the business time zone. Run once or repeat daily or weekly.
- **Call context [Internal]** — Attach People, appointment, payment, or invoice records. Use suggested prompts based on relevant Drop-ins.
- **Agenda [Internal]** — See scheduled calls and Scenario runs from Tasks, Intercom, and Scenarios. Browse last month, last week, today, this week, or this month.
- **Task controls [Internal]** — Edit or cancel pending calls, retry eligible failed or missed calls, open the related Scenario, or stop future runs.
- **History [Internal]** — Review completed, unanswered, failed, missed, cancelled, and unconfirmed calls.

## Nest and Intercom

- **Nest [Internal]** — See live incoming and outgoing calls, the receptionist handling them, and related customer, appointment, or payment activity.
- **Notifications [Internal]** — Follow calls, bookings, People, team changes, Scenarios, payments, milestones, usage warnings, and daily messages.
- **Preferences [Internal]** — Toggle categories or individual alerts, preview notifications, mute sounds, hide private details, and review recent activity.
- **Intercom [Internal]** — Speak directly to a hired receptionist from the dashboard. Ask about business information, staff availability, customers, appointments, call history, or reports.
- **Voice commands [Internal]** — Ask the receptionist to create or update records, manage appointments, request documents, or call a customer now or later. Confirm changes before execution.
- **Conversation history [Internal]** — Search saved Intercom conversations, review summaries and transcripts, or delete conversations.

## Scenarios · Beta

- **Visual builder [Internal]** — Connect triggers, actions, and utilities. Name, describe, enable, edit, duplicate through JSON, or delete workflows.
- **Event triggers [Internal]** — Start on incoming calls, People creation or updates, appointment changes, payment success or failure, refunds, or new subscriptions.
- **Appointment triggers [Internal]** — React to creation, updates, cancellation, rescheduling, confirmation, approaching start times, completion, or missed visits.
- **Schedules [Internal]** — Run manually, once, hourly, daily, weekly, or monthly. Set intervals, weekdays, times, and appointment lead times.
- **Conditions and routing [Internal]** — Filter trigger criteria, branch on field values, combine rules, and define a fallback path.
- **Iterator [Internal]** — Repeat downstream steps for each item returned by an earlier step.
- **Variables [Internal]** — Reuse trigger details, business data, record fields, and previous outputs in prompts, conditions, and actions.
- **Customer actions [Both]** — Search, create, or update People. Search, create, update, or cancel appointments. Call an existing customer with a custom prompt.
- **Email actions [Both]** — Send messages through a connected Gmail or Outlook account.
- **Payment actions [Both]** — Create or update Stripe customers, create payments and hosted links, issue and send invoices, refund payments, or cancel subscriptions.
- **Testing and execution [Internal]** — Run individual nodes or a workflow in the builder, inspect results and execution activity, and resume with context from earlier steps.
- **Import and export [Internal]** — View or copy Scenario JSON and import a workflow from JSON.

## Payments and integrations

- **Stripe [Both]** — Connect a business account for customer payments, deposits, invoices, refunds, and payment tracking. Test mode supports simulated transactions.
- **Pay by link [Both]** — Confirm the customer, email address, and amount during a call. Send a hosted checkout link and check payment status.
- **Invoicing [Both]** — Create line items, set due dates, send invoices, and track amounts due and paid.
- **Gmail and Outlook [Internal]** — Connect or disconnect mailboxes and select the account used for email actions.
- **Nodemere agent connector [Internal]** — Authorize an external agent to identify the workspace, list services, and read, create, update, or delete People and appointments.

## Call Logs and Reports

- **Call Logs [Internal]** — Search conversations, favorite important calls, and delete individual or selected logs. Review caller, receptionist, direction, time, duration, status, and outcome.
- **Recordings and transcripts [Internal]** — Play and seek through available audio, read speaker-by-speaker transcripts, and review call summaries.
- **Business Intelligence [Internal]** — Refresh or export a PDF report with an executive summary and sections for calls, bookings, People, revenue, automation, readiness, and documents.
- **Call analytics [Internal]** — Review volume, success, missed calls, failures, repeat callers, peak hours, after-hours activity, receptionist performance, and recording coverage.
- **Booking analytics [Internal]** — Track demand, completion, cancellations, lead time, repeat bookings, popular services, staff capacity, and utilization.
- **Customer and revenue analytics [Internal]** — Measure customer growth, contact completeness, returning customers, payment trends, and revenue per call, visit, or customer.
- **Automation and readiness [Internal]** — Review workflow outcomes, setup completeness, staff coverage, forwarding, knowledge, usage, and document-request completion.

## Accounts, billing, and security

- **Access [Internal]** — Sign up or sign in with email or Google, reset passwords, accept invitations, and review legal agreements.
- **Workforce [Internal]** — Invite staff or managers, change roles, revoke access, transfer ownership, and review security activity. Staff have limited dashboard access.
- **Authenticator security [Internal]** — Enroll an authenticator app and require multifactor authentication across the workforce.
- **Encryption [Internal]** — Nodemere uses AES-256-GCM to protect sensitive customer details, appointment notes, transcripts, recordings, documents, and integration credentials. Each business has its own data key, protected by a server-side master key. Altering encrypted data or moving it to another business, record, field, or file path causes verification to fail. Keys can rotate while authorized users retain access to history.
- **HIPAA safeguards [Internal]** — Nodemere supports role-based access, required MFA, audit logs, and encryption. Handling protected health information requires separate written approval, applicable business associate agreements, and verified deployment controls. Standard plans exclude protected health information. Do not claim HIPAA compliance.
- **Plans [Internal]** — Compare Free, Essentials, Pro, and Ultra, choose monthly or annual billing, and manage subscriptions, invoices, and payment methods through Stripe.
- **Usage [Internal]** — View included, used, and remaining minutes, overage costs, caps, and warnings. Audition creation limits are separate from hiring limits.
- **Workspace reset [Internal]** — Clear operational setup and return to business setup while retaining login and billing history.
- **Account deletion [Internal]** — End access, cancel billing, and request deletion. The account screen offers a 30-day recovery window.
- **Privacy and feedback [Both]** — Manage visitor consent, request data access or correction, report problems with severity, and submit product feedback.

## Sales demos and Locker

- **Demo workspaces [Internal]** — Create prospect-specific or shared demos, invite representatives, manage access and passwords, and see team presence.
- **Preparation [Internal]** — Research a business, review evidence and proposed details, preview the setup, and apply approved information. Prepare a catalog hire and custom Audition hire.
- **Demo contacts [Internal]** — Configure destinations for inbound, outbound, email, and escalation demonstrations. Use simulated payments.
- **Preparation reports [Internal]** — Search findings, review and approve the setup, and download a PDF.
- **Locker [Internal]** — Save, inspect, restore, and delete demos. Check assets, mark presentations, grant viewer access, and review reset requests and history.
- **Ownership transfer [Internal]** — Invite a prospect to take over the demo workspace. Acceptance ends the previous owner's access and preserves demo mode.
- **Import from Demo [Internal]** — Use a demo ID and code to review eligible business information, resolve conflicts, and import verified profile, knowledge, service, and staff details.

## Partners and internal intelligence

- **Nodemere Partners [Internal]** — Configure Cash App or Venmo payouts, customize and share a referral link, and track clicks, registrations, qualifications, rewards, and payment history.
- **Partner administration [Internal]** — Review attribution, subscription evidence, and audit history. Approve or reject rewards and record payouts.
- **Visitor Intelligence [Internal]** — Analyze consented visits, traffic sources, campaigns, section attention, clicks, scrolling, drop-off, and signup or paid conversion. Inspect individual visitor journeys.
- **Project Intelligence [Internal]** — Review product coverage, code, architecture, effort, market comparisons, pricing, and software valuation. Refresh research, reanalyze the project, and export a PDF.
