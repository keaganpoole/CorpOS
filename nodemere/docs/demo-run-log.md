# Sales demo run log

Add an entry for each business and each preparation run. Record what the rep saw, what the system confirmed, and what needs verification before the next presentation. Keep prior failures and subsequent corrections together. Use the [rotation guide](demo-rotation-v208.21.8.md) for the preparation steps.

## Akari Salon & Spa · December 26, 2026 · Test Two

The approved preview loaded 72 unique services and 26 staff members. The rep reported two visible gaps after loading.

| Issue | Verified result | Check before the next presentation |
| --- | --- | --- |
| Staff photos missing | The rep saw staff photos on the business website. The preparation run matched none, and all 26 staff records have empty avatar fields. The cause is still open. | Compare the approved staff roster with the [official team pages](https://akaribeauty.com/hair-studio/). Check whether each photo was discovered, matched to one person, uploaded and displayed. Record the reason for each skipped match. |
| Receptionists missing | There are zero active hires and no receptionist preparation job for this run. The load stopped after the records were applied. There is no evidence of a failed Audition. | Complete the [receptionist steps](../plugin/nodemere-demo/skills/prepare-nodemere-demo/SKILL.md#two-receptionists). Verify one active catalog hire, one active custom Audition hire and the custom receptionist as the default for all calls. |

The preview also required corrections before loading. The first version included category headings, repeated words inside service names and overly broad staff assignments. The revised version has 72 unique names and 197 assignments. Each service has a provider. Two planned visits lacked available slots. The preferred stylist on the sample People records was a massage therapist, which needs a role check on future runs.

The follow-up review found 27 photo candidates in the saved research. None had a usable image URL or a name matching the approved roster. The updated research checks each staff member for a unique match and flags gaps in the preview. The original run still needs a live photo check.

## North Ridge Exteriors · December 26, 2026 · Local test

The first test missed visits on closed days. The scheduler now checks nearby days within the same week-long window. The transfer test also found appointments without an owner. The loader now assigns the workspace owner when creating appointments. A fresh run passed preview, loading and ownership transfer with the original records and links intact. Receptionist verification passed separately with simulated providers.

## Bei Capelli · December 2026 · Original salon demo

The first run missed menu details and policies. The rep later revised the People fields, layout, saved zone, stylist names and notes, and corrected website capitalization in CRM values. The first load also encountered required encrypted fields and unsupported call outcomes. Those load errors were corrected during the run.

The finished salon demo is the reference for CRM presentation and note quality. Before applying another salon demo, compare the sample notes, field layout and staff assignments with that reference. Keep the actual business's own services, staff and policies.

## Next run

Record the business, date, preparation stage, issue, evidence, correction and verification result. Distinguish a skipped step from a failed attempt. A successful records load is one checkpoint. Confirm visible staff photos and both active receptionist hires before calling the demo ready for a presentation.
