"""Owner-only saved prospect management. Provider tasks operate on server-derived references."""
import hashlib
import logging
import re
import secrets
from copy import deepcopy
from datetime import datetime, date
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .authorization import Tenant, current_tenant
from .audit import StampedQuery
from .envelope import Envelope
from .demo_salon import VERSION, SUPPORTED_VERSIONS, Offering, render_salon
from .demo_salon_rules import assign_escalations, display, display_role
from .demo_receptionists import selection
from .demo_preparation import apply_crm_overrides, encode_salon_rows, refresh_knowledge

LOG = logging.getLogger(__name__)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["save", "save_reset", "restore", "reveal", "presented", "delete_preview", "delete", "cleanup", "verify_assets"]
    generation: int = Field(ge=0)
    snapshot_id: UUID | None = None
    version: int | None = Field(default=None, ge=0)
    ticket: UUID | None = None
    confirm: bool = False


def actor(store):
    tenant = current_tenant.get()
    if not tenant or tenant.service:
        raise HTTPException(403, "Locker access required.")
    if tenant.is_demo:
        rows = store.table("demo_locker").select("owner_id").limit(1).execute().data or []
        if not rows or str(rows[0]["owner_id"]) != tenant.actor_id:
            raise HTTPException(403, "Locker access required.")
    return tenant.actor_id


def call(store, owner, operation, *, generation=None, snapshot_id=None, version=None, input=None):
    try:
        result = StampedQuery(store.rpc("nodemere_demo_snapshot", dict(actor=owner, operation=operation,
            epoch=generation, target=str(snapshot_id) if snapshot_id else None, expected_version=version, input=input))).execute().data
    except Exception as error:
        if "demo_approval_required" in str(error):
            raise HTTPException(409, "Approve the current unchanged report before recording a presentation.") from None
        raise HTTPException(503, "The Locker change could not be verified. Refresh before retrying.") from None
    if result is None:
        raise HTTPException(409, "Locker access or demo state changed. Refresh and check the current workspace.")
    return result


def seal(engine, value, bid, rid, resource="demo_snapshots", field="payload"):
    return engine.encode(value, json_column=True, business_id=bid, record_id=rid, resource=resource, field=field)


def open_payload(engine, value, bid, rid, resource="demo_snapshots", field="payload"):
    return engine.decode(value, business_id=bid, record_id=rid, resource=resource, field=field)


def safe_config(store, context, engine):
    config = deepcopy(context["config"])
    config["profile"] = store.decode("businesses", config["profile"], engine=engine)
    for table in ("staff", "drop_ins"):
        config[table] = [store.decode(table, row, engine=engine) for row in config[table]]
    return config


def prepared_catalog(config, previous):
    """Preserve intentional configuration edits and exclude volatile People and calls."""
    catalog = deepcopy(previous)
    profile = {k: v for k, v in config["profile"].items() if k not in ("id","avatar","people_field_config","appointments_field_config")}
    catalog.update(profile=profile, services=config["services"], staff=config["staff"])
    active_services = {str(r["id"]) for r in catalog["services"] if r.get("is_active") is not False}
    active_staff = {str(r["id"]) for r in catalog["staff"] if r.get("is_active") is not False
                    and r.get("staff_type") in ("team_member","both")}
    catalog["offerings"] = [o for o in previous["offerings"] if o["service_id"] in active_services and o["staff_id"] in active_staff]
    if not catalog["offerings"]:
        raise HTTPException(409, "Retain at least one prepared service and bookable staff member before saving.")
    if any(not r.get("full_name") for r in catalog["staff"]):
        raise HTTPException(409, "Every staff profile must have a name before saving.")
    # The research evidence remains unchanged. Overlaid manual configuration
    # edits carry their own provenance and must be reviewed before any transfer.
    changes = {(v["area"],v["entity"],v["field"]):v for v in previous.get("manual_changes",[])}
    def record(area,entity,field,value):
        changes[area,entity,field]=dict(area=area,entity=entity,field=field,value=value,origin="manual-unverified")
    for key,value in profile.items():
        if value != previous["profile"].get(key) and not (value in (None,"") and previous["profile"].get(key) in (None,"")):
            record("profile","",key,value)
    for group in ("services","staff"):
        old={str(row["id"]):row for row in previous[group]}
        for row in catalog[group]:
            prior=old.pop(str(row["id"]),{})
            entity=row.get("name") or row.get("full_name")
            for key,value in row.items():
                if key in ("id","business_id","user_id"):
                    continue
                if key=="is_active" and value is True and prior.get(key) is None and prior:
                    continue
                if value != prior.get(key) and not (value in (None,"") and prior.get(key) in (None,"")):
                    record(group,entity,key,value)
        for row in old.values():
            record(group,row.get("name") or row.get("full_name"),"removed",True)
    catalog["manual_changes"]=list(changes.values())
    catalog["manual_review_required"]=bool(changes)
    return catalog


def render_saved(catalog, config, bid, owner_id, epoch, now=None, template=VERSION, crm_overrides=None):
    business = dict(id=bid,user_id=owner_id,demo_generation=epoch,**catalog["profile"])
    services = {str(r["id"]): r for r in catalog["services"]}
    staff = {str(r["id"]): r for r in catalog["staff"] if r.get("staff_type") in ("team_member","both")}
    # Keep the saved template version when rebuilding dated stories. Older v2
    # snapshots must never silently acquire the later v3 People defaults.
    plan = render_salon(business,[Offering(**o) for o in catalog["offerings"]],services=services,
                        staff=staff,closed_dates=catalog["closed_dates"],now=now,template=template)
    # Preserve reviewed example notes. Saved CRM configuration remains
    # authoritative for labels and descriptions that may have changed later.
    if crm_overrides:
        apply_crm_overrides(plan, {"notes": crm_overrides.get("notes", [])})
    plan.update(services=catalog["services"],staff=catalog["staff"],drop_ins=config["drop_ins"],
                people_schema=config["people_schema"],appointments_schema=config["appointments_schema"],
                people_field_config=config["profile"].get("people_field_config") or plan["people_field_config"],
                appointments_field_config=config["profile"].get("appointments_field_config"),
                settings=config.get("settings"))
    return plan


def snapshot_data(store, context, engine):
    bid, draft, receivers = context["business_id"], context["draft"], context["receivers"]
    original = open_payload(engine,draft["payload"],bid,draft["id"],"demo_preparations")
    receptionist = open_payload(engine,receivers["payload"],bid,draft["id"],"demo_receptionists")
    template = original.get("summary",{}).get("template")
    if template not in SUPPORTED_VERSIONS:
        raise HTTPException(409, "The prepared industry's template version is unavailable.")
    if not context.get("assets",{}).get("custom_voice"):
        raise HTTPException(409, "Complete both receptionist hires before saving.")
    config = safe_config(store,context,engine)
    original.setdefault("research_catalog",deepcopy(original["catalog"]))
    catalog = prepared_catalog(config,original["catalog"])
    baseline = render_saved(catalog,config,bid,context["owner_id"],context["generation"],
                            datetime.fromisoformat(original["summary"]["as_of"]), template=template,
                            crm_overrides=original.get("crm_overrides"))
    # The frozen baseline is retained for provenance. Restore uses the matching
    # versioned generator and saved configuration to produce current dates.
    original["catalog"] = catalog
    return dict(template=template,draft=original,config=config,baseline=baseline,receptionist=receptionist,
                receptionist_hires=receivers.get("result") or {},
                assets=context["assets"],approval_state="draft")


def save(store, owner, command):
    context = call(store,owner,"capture",generation=command.generation)
    bid = context["business_id"]
    engine = Envelope(store.database)
    sid = context["snapshot_id"] or str(uuid4())
    try:
        data = snapshot_data(store,context,engine)
        content = dict(id=sid, fingerprint=context["fingerprint"],prep=context["draft"]["id"],
                       payload=seal(engine,data,bid,sid))
        if not context["snapshot_id"]:
            code = f"{secrets.randbelow(100_000_000):08d}"
            salt = secrets.token_hex(16)
            digest = hashlib.scrypt(code.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
            content.update(credential=seal(engine,{"code":code},bid,sid,field="credential"),
                           code_hash=f"scrypt:{salt}:{digest}")
        result = call(store,owner,"save",generation=command.generation,snapshot_id=context["snapshot_id"],
                      version=context["version"] if context["snapshot_id"] else None,input=content)
        return result
    except Exception as error:
        try:
            call(store,owner,"save_failed",generation=command.generation)
        except HTTPException:
            LOG.warning("Could not record demo save failure")
        if isinstance(error,HTTPException):
            raise
        raise HTTPException(503,"Could not save the demo. The last saved version is intact.") from None


def restore_plan(store, context, snapshot, engine):
    if snapshot["template"] not in SUPPORTED_VERSIONS:
        raise HTTPException(409, "This saved template version is unavailable.")
    data = deepcopy(snapshot)
    config, original = data["config"], data["draft"]
    catalog = original["catalog"]
    owner = assign_escalations(config["staff"])
    if not owner:
        raise HTTPException(409, "Select an available salon escalation contact before restoring this demo.")
    for row in config["staff"]:
        for field in ("full_name", "first_name", "last_name"):
            if field in row:
                row[field] = display(row[field])
        row["role"] = display_role(row.get("role"))
    catalog["escalation_contact"] = owner["full_name"]
    if "staff_photos" in catalog:
        photos = catalog["staff_photos"].get("matches", {})
    else:
        photos = {}
    for field in ("address", "city", "state"):
        if field in catalog["profile"]:
            catalog["profile"][field] = display(catalog["profile"][field], state=field == "state")
    for group, key in (("services","service_id"),("staff","staff_id")):
        mapping = {}
        for row in config[group]:
            old = str(row["id"])
            mapping[old] = str(uuid4())
            row.update(id=mapping[old],business_id=context["business_id"])
        catalog[group] = config[group]
        if group == "staff" and photos:
            catalog["staff_photos"]["matches"] = {mapping[k]: v for k, v in photos.items() if k in mapping}
        for offering in catalog["offerings"]:
            offering[key] = mapping[offering[key]]
    # Starter IDs are scoped by business and stable; custom Drop-in IDs are regenerated.
    for row in config["drop_ins"]:
        row["business_id"] = context["business_id"]
    bid, epoch = context["business_id"], context["generation"]
    # Dated closures can be past or future; align them with the original saved
    # calendar rather than preserving obsolete absolute years.
    offset = datetime.now(ZoneInfo(catalog["profile"]["business_timezone"])).date() - datetime.fromisoformat(snapshot["baseline"]["as_of"]).date()
    catalog["closed_dates"] = [(date.fromisoformat(d)+offset).isoformat() for d in catalog["closed_dates"]]
    plan = render_saved(catalog,config,bid,context["owner_id"],epoch,template=snapshot["template"],
                        crm_overrides=original.get("crm_overrides"))
    original["summary"].update(as_of=plan["as_of"], counts={k:len(plan[k]) for k in
        ("services","staff","people_schema","people","appointments","call_logs","drop_ins")},
        warning_count=len(plan["warnings"]),warnings=plan["warnings"][:15])
    binding = dict(id=bid,encryption_record_id=context["binding"])
    plan["profile"] = store.encode("businesses",{**binding,**catalog["profile"]},existing=binding,engine=engine)
    plan["people"] = {ref:store.encode("people",row,engine=engine) for ref,row in plan["people"].items()}
    encode_salon_rows(store, plan, engine)
    draft_id = str(uuid4())
    return dict(draft_id=draft_id,plan=plan,draft=seal(engine,original,bid,draft_id,"demo_preparations"),
        receivers=seal(engine,data["receptionist"],bid,draft_id,"demo_receptionists"),
        selection=selection(data["receptionist"]))


def restore(store, owner, command):
    context = call(store,owner,"restore_read",generation=command.generation,snapshot_id=command.snapshot_id,version=command.version)
    engine = Envelope(store.database)
    snapshot = open_payload(engine,context["payload"],context["business_id"],str(command.snapshot_id))
    from .demo_snapshot_cleanup import verify_assets
    verify_assets(store,context["business_id"],context["assets"])
    plan = restore_plan(store,context,snapshot,engine)
    result = call(store,owner,"restore",generation=command.generation,snapshot_id=command.snapshot_id,
                  version=context["version"],input=plan)
    demo = Tenant(context["owner_id"],context["business_id"],context["owner_id"],is_demo=True,demo_generation=context["generation"])
    from .main import clear_inbound_call_boot_cache
    clear_inbound_call_boot_cache(context["business_id"])
    # The owner is signed in to a separate tenant. Refresh from the trusted
    # demo store, not the owner's scoped normal workspace.
    refresh_knowledge(store,demo)
    return result


def build_router(store):
    from .demo_snapshot_cleanup import cleanup_call, run_reset_cleanup, run_delete, run_delete_after_reset
    router = APIRouter(prefix="/api/demo/snapshots")

    @router.get("")
    def list_snapshots():
        return call(store,actor(store),"list")

    @router.post("")
    def command(command: Command,tasks: BackgroundTasks):
        owner = actor(store)
        action = command.action
        if action in ("restore","delete","save_reset","presented") and not command.confirm:
            raise HTTPException(422,"Confirm this Locker action.")
        kwargs = dict(generation=command.generation,snapshot_id=command.snapshot_id,version=command.version)
        if action in ("save","save_reset"):
            result = save(store,owner,command)
            if action=="save_reset":
                result = call(store,owner,"save_reset",generation=command.generation,snapshot_id=result["id"],
                              input={"action":"approve" if command.ticket else "reset","ticket":str(command.ticket) if command.ticket else None})
                if result["outcome"]=="completed":
                    tasks.add_task(run_reset_cleanup,store,owner)
                else:
                    if result["outcome"]=="safety_copy_unrestorable":
                        raise HTTPException(409,"Saved, but reset is blocked because the database safety copy cannot yet be fully restored.")
                    raise HTTPException(409,"Saved successfully. Reset did not complete. Check Locker.")
            return result
        if action=="restore":
            return restore(store,owner,command)
        if action=="reveal":
            result = call(store,owner,"reveal",**kwargs)
            return open_payload(Envelope(store.database),result["credential"],result["business_id"],str(command.snapshot_id),field="credential")
        if action=="verify_assets":
            from .demo_snapshot_cleanup import verify_assets
            result=call(store,owner,"asset_read",**kwargs)
            checked="Available"
            try:
                verify_assets(store,result["business_id"],result["assets"])
            except HTTPException as error:
                checked="Missing" if error.status_code==409 else "Unverified"
            except Exception:
                checked="Unverified"
            return call(store,owner,"asset_result",generation=command.generation,snapshot_id=command.snapshot_id,
                        version=result["version"],input={"state":checked})
        if action=="cleanup":
            # Owner access is rechecked by the cleanup RPC.
            task=cleanup_call(store,owner,"claim_reset",epoch=None)
            tasks.add_task(run_reset_cleanup,store,owner,task)
            return {"accepted":True}
        if action=="delete_preview":
            return cleanup_call(store,owner,"delete_preview",target=command.snapshot_id,version=command.version)
        if action=="delete":
            preview=cleanup_call(store,owner,"delete_preview",target=command.snapshot_id,version=command.version)
            if preview["active"]:
                result=call(store,owner,"active_delete_reset",**kwargs,input={
                    "action":"approve" if command.ticket else "reset","ticket":str(command.ticket) if command.ticket else None})
                if result["outcome"]!="completed":
                    if result["outcome"]=="safety_copy_unrestorable":
                        raise HTTPException(409,"Reset is blocked because the database safety copy cannot yet be fully restored.")
                    raise HTTPException(409,"The active demo could not be reset. Check Locker and retry.")
                tasks.add_task(run_delete_after_reset,store,owner,command.snapshot_id,command.version)
                return {"accepted":True}
            task=cleanup_call(store,owner,"claim_delete",target=command.snapshot_id,version=command.version)
            tasks.add_task(run_delete,store,owner,command.snapshot_id,task)
            return {"accepted":True}
        return call(store,owner,action,**kwargs)

    return router
