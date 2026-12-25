# Sales demo rotation guide · v208.21.8

Use this with the sales demo preparation plugin and the salon-v2 template. The rules below cover commits v208.21.6 through v208.21.8.

## Every company

1. Check readiness, the workspace, generation and target. Resume the same draft using the latest revision. For a new company, use the approved Locker reset and start with fresh evidence. Confirm the branch, official website, timezone, business hours, services, staff, policies and contact details. Keep original source text and URLs with the evidence. Resolve conflicts with the rep and label invented details.
2. Review the preview, including service assignments, call hours, staff, photos, escalation contact and fictional history. Get confirmation before applying. Inspect the actual workspace, then have the Locker owner save the revised draft. Approval belongs to that saved version.
3. Keep staff photos separate from portrait direction. For staff, use an exact, unique name in a local team card or named profile on the verified site. Lazy-loaded images qualify. Skip ambiguous or missing images and preserve existing avatars. Review source page, image URL and counts. Application verifies bounded raster files, stores PNGs in staff-avatars and fills blank staff.avatar fields after the demo load. Check failures and the Teams cards.
4. For Audition, research collects up to 80 interior candidates and reviews up to six. Only a distinctive interior with no visible people can supply broad art direction. Choose a voice-equipped catalog receptionist and design a fictional custom receptionist. Refresh both choices for each business. Verify both hires and the default. Keep staff identities out of the custom design.
5. Keep synthetic People and history separate from real contacts. The salon template generates 200 People with reserved phone numbers. The rep can explicitly confirm one outbound destination in international format for that generation. The protected endpoint targets those 200 IDs, updates only phone values and records confirmation separately. Reconfirm for each generation. A saved destination does not authorize a call.

## Salon-only rules

- Preserve published opening hours for bookings. Default inbound availability to all day, every day. Default outbound availability to 08:00–20:00 local time daily. An explicit channel schedule takes precedence, including closed days. Check the local timezone and Sunday separately.
- Normalize all-uppercase street, city and staff names for display. Preserve state abbreviations, postal codes and existing mixed-case spellings. Use the display name for preferred stylists. Product names and field descriptions use ordinary customer-facing language. The report retains fictional provenance.
- Select one available escalation contact. Keep a unique explicit choice. Otherwise prefer a unique active owner or manager, then a director or lead with working hours. If there is no safe choice, ask the rep to identify one before applying. Escalation hours mirror the selected person's working hours. Choose the replacement in the Teams escalation selector. The existing business row serializes competing selections, and the staff update clears the previous contact automatically. Restoration rechecks the saved roster and remaps IDs.

A different industry needs its own reviewed template and call rules. For example, a towing company may have different dispatch coverage and outbound restrictions. Confirm those hours independently.

## Bei Capelli · generation 3

The reviewed branch is 300 Roundwood Drive, Scarborough, ME 04074, in America/New_York. Published hours are Monday–Thursday 08:00–20:00, Friday 08:00–18:00, Saturday 09:00–17:00 and Sunday closed. Chelsea, Salon Manager, is the sole escalation contact. The 46 staff include 36 verified photos from https://www.beicapelli.com/artist/. Four cards await photos and six people have no published card. The demo has 200 People and hires Kayla Rosetti and Nora Ellis. These choices belong to this company. The scripts named bei_capelli are scoped to business 22 and generation 3.

## Verification and rollout

The live corrections were read back through the protected tenant client. Local checks covered research, matching, preparation, history, snapshot helpers and the edit modal. A disposable PostgreSQL test verified competing edits, later schedule changes, deactivation and regular workspace isolation.

Before deployment, verify the prior demo loader and outbound confirmation migrations, install the declared Python dependencies and review the selected contact for each salon demo. Apply sql/2026_12_25_demo_salon_escalations.sql with the matching backend release. Deploy the frontend and verify a fresh preparation, saved restore, concurrent edits and the protected phone flow in a disposable demo. Verify the live Teams UI and save any revised presentation through Locker. The live data correction alone does not enable the database guard.
