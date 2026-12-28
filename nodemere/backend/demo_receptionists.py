"""Phase 5: design and hire two receptionists for a prepared, reset-owned demo."""
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .audit import StampedQuery
from .authorization import tenant_scope
from .demo import PreparationStopped
from .demo_preparation import Cursor, read, session, refresh_knowledge
from .envelope import Envelope
from .voice_design import VoiceDesignRequest, VoiceSaveRequest, design_voice, save_voice, verify_ticket
from .portrait_generation import PortraitGenerationRequest, generate_portraits
from .audition_quota import reserve_generation, finish_generation

LOG = logging.getLogger(__name__)
CATALOG_FIELDS = "id,full_name,description,stereotype,traits,age,gender,personality_type,elevenlabs_voice_id,is_active,avatar"


class Design(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    catalog_key: str = Field(min_length=1, max_length=128)
    catalog_reason: str = Field(min_length=20, max_length=900)
    name: str = Field(min_length=2, max_length=80)
    age: Literal["Young adult", "Middle-aged", "Mature"]
    gender: Literal["Female", "Male"]
    traits: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(min_length=2, max_length=6)
    appearance: str = Field(min_length=20, max_length=350)
    interior_direction: str = Field(default="", max_length=300)
    personality: str = Field(min_length=20, max_length=350)
    voice_description: str = Field(min_length=100, max_length=818)
    audition_text: str = Field(min_length=100, max_length=1000)


class Catalog(Cursor):
    offset: int = Field(default=0, ge=0)


class Prepare(Cursor):
    design: Design | None = None
    restart_expired: bool = False
    # The rep initiates the preparation and explicitly resumes paid steps when needed.
    confirm: Literal[True]


def rpc(store, user, draft, operation, *, worker=None, payload=None, selection=None, failure=None):
    args = dict(actor_id=user.actor_id, workspace=user.business_id, epoch=user.demo_generation,
                revision=draft["revision"], operation=operation, worker=worker,
                selection=selection, error_code=failure)
    if payload is not None:
        args["sealed"] = Envelope(store.database).encode(payload, json_column=True, business_id=user.business_id,
            resource="demo_receptionists", record_id=draft["id"], field="payload")
    try:
        result = StampedQuery(store.rpc("nodemere_demo_receptionist_step", args)).execute().data
    except Exception:
        raise HTTPException(503, "Receptionist step could not be confirmed. Check status before retrying.") from None
    if not result:
        raise PreparationStopped()
    return result


def unpack(store, user, draft, job):
    return Envelope(store.database).decode(job["payload"], business_id=user.business_id,
        resource="demo_receptionists", record_id=draft["id"], field="payload")


def public_status(job):
    stage = job["stage"]
    return {"stage": stage, "busy": job.get("busy", False),
            "failure": job.get("failure"), "receptionists": job.get("result")}


def verified_status(store, user, job):
    """A provider checkpoint alone cannot establish current presentation readiness."""
    result = public_status(job)
    result["presentation_ready"] = False
    if job["stage"] != "done":
        return result
    hires = job.get("result") or {}
    catalog = (hires.get("catalog") or {}).get("id")
    custom = (hires.get("custom") or {}).get("id")
    if not catalog or not custom or catalog == custom or hires.get("default_id") != custom:
        return result
    rows = (store.table("hired_receptionists").select("id,direction,elevenlabs_voice_id,avatar")
            .eq("business_id", user.business_id).eq("user_id", user.owner_id)
            .eq("is_active", True).limit(3).execute().data or [])
    active = {str(row["id"]): row for row in rows}
    result["presentation_ready"] = (len(rows) == 2 and set(active) == {str(catalog), str(custom)}
        and all(row.get("elevenlabs_voice_id") and row.get("avatar") for row in rows)
        and active[str(custom)].get("direction") == "all" and active[str(catalog)].get("direction") == "none")
    if not result["presentation_ready"]:
        result["failure"] = "Check both hires and the custom receptionist's call assignment."
    return result


def expired_restart(store, user, draft, job):
    """A paid new audition is allowed only when the old ticket is unusable and no voice was saved."""
    from .main import elevenlabs_api_key
    if job["stage"] not in ("portrait", "save") or job.get("busy") or not elevenlabs_api_key:
        raise HTTPException(409, "The audition is not eligible for restarting.")
    data = unpack(store, user, draft, job)
    try:
        verify_ticket(data["ticket"], user.owner_id, elevenlabs_api_key)
    except HTTPException:
        pass
    else:
        raise HTTPException(409, "The current audition ticket is still usable. Resume it.")
    row = existing_creation(store, user, data["candidate_id"])
    if row and (row.get("voice_id") or row.get("status") != "draft"):
        raise HTTPException(409, "The existing Audition save must be reconciled before starting a new voice.")
    return rpc(store, user, draft, "restart", payload={"design": data["design"]},
               selection={"candidate_id": data["candidate_id"]})


def catalog_choice(store, key):
    rows = (store.table("receptionist_catalog").select(CATALOG_FIELDS).eq("id", key)
            .limit(1).execute().data or [])
    if (not rows or rows[0].get("is_active") is False or not rows[0].get("elevenlabs_voice_id")
            or not rows[0].get("avatar")):
        raise HTTPException(422, "Choose an active catalog receptionist with a voice and portrait.")
    return rows[0]


def verify_voice(voice_id):
    from .main import _fetch_elevenlabs_voice, _voice_catalog_id_is_safe
    if not _voice_catalog_id_is_safe(voice_id) or _fetch_elevenlabs_voice(voice_id)[0] != "available":
        raise HTTPException(503, "Voice availability could not be verified.")


def existing_creation(store, user, candidate_id):
    rows = (store.table("created_receptionists").select("*").eq("business_id", user.business_id)
            .eq("user_id", user.owner_id).eq("design_candidate_id", candidate_id).limit(1).execute().data or [])
    return rows[0] if rows else None


def selection(data):
    design = data["design"]
    return dict(catalog_key=design["catalog_key"], catalog_voice=data["catalog_voice"],
                created_id=data["created_id"], custom_voice=data["custom_voice"],
                design={**design, "provider_voice_description": data["provider_description"],
                        "design_candidate_id": data["candidate_id"], "generation_id": data["generation_id"],
                        "voice_model": "eleven_ttv_v3", "portrait_model": data["portrait_model"]})


def execute_stage(store, user, draft, job, data):
    from . import main
    design = Design.model_validate(data["design"])
    owner, business = user.owner_id, user.business_id
    secret = main.elevenlabs_api_key
    stage = job["stage"]
    # A separate guard immediately precedes provider requests.
    def guard():
        rpc(store, user, draft, "guard", worker=job["lease"])

    guard()
    if stage == "design":
        chosen = catalog_choice(store, design.catalog_key)
        verify_voice(chosen["elevenlabs_voice_id"])
        if not secret or not main.openrouter_api_key:
            raise HTTPException(503, "Audition providers are unavailable.")
        guard()
        generation = reserve_generation(store, owner, business, "pro")
        try:
            result = design_voice(VoiceDesignRequest(
                voice_description=design.voice_description, text=design.audition_text,
                gender=design.gender), api_key=secret, owner_id=owner, generation_id=generation)
        except Exception:
            finish_generation(store, owner, business, generation, False)
            raise
        finish_generation(store, owner, business, generation, True)
        candidate = result["previews"][0]
        data.update(catalog_voice=chosen["elevenlabs_voice_id"], generation_id=generation,
                    candidate_id=candidate["generated_voice_id"], ticket=candidate["ticket"],
                    audio=candidate["audio_base_64"], provider_description=result["voice_description"])
    elif stage == "portrait":
        verify_ticket(data["ticket"], owner, secret)
        appearance_direction = design.appearance
        if design.interior_direction:
            appearance_direction = f"{appearance_direction}. Verified public interior art direction: {design.interior_direction}"[:600]
        result = generate_portraits(PortraitGenerationRequest(generation_ticket=data["ticket"],
            gender=design.gender, age=design.age, voice_traits=design.traits,
            voice_description=f"{design.appearance}. {design.personality}. {design.voice_description}"[:1000],
            appearance_description=appearance_direction),
            db=store, api_key=main.openrouter_api_key, owner_id=owner)
        data.update(portrait=result["images"][0]["data_url"], portrait_model=result["model"])
    elif stage == "save":
        creation = existing_creation(store, user, data["candidate_id"])
        if creation and creation["status"] == "generating":
            raise HTTPException(409, "Voice save is uncertain. Check the native Audition creation before retrying.")
        if creation and creation.get("voice_id") and creation["status"] == "ready":
            saved = {"created_receptionist_id": creation["id"], "voice_id": creation["voice_id"]}
        else:
            verify_ticket(data["ticket"], owner, secret)
            saved = save_voice(VoiceSaveRequest(ticket=data["ticket"], voice_name=design.name,
                gender=design.gender, age=design.age, traits=design.traits,
                portrait_image=data["portrait"], preview_audio=data["audio"]),
                db=store, api_key=secret, owner_id=owner, business_id=business, plan="pro",
                before_provider=guard, demo_epoch=user.demo_generation)
        data.update(created_id=saved["created_receptionist_id"], custom_voice=saved["voice_id"])
        for key in ("ticket", "audio", "portrait"):
            data.pop(key, None)
    elif stage == "hire":
        chosen = catalog_choice(store, design.catalog_key)
        if chosen["elevenlabs_voice_id"] != data["catalog_voice"]:
            raise HTTPException(409, "The catalog voice changed during preparation.")
        verify_voice(data["catalog_voice"])
        verify_voice(data["custom_voice"])
    return data


def work(store, user, draft, claimed):
    with tenant_scope(user):
        job = claimed
        while True:
            try:
                data = unpack(store, user, draft, job)
                data = execute_stage(store, user, draft, job, data)
                job = rpc(store, user, draft, "complete", worker=job["lease"], payload=data,
                          selection=selection(data) if job["stage"] in ("save", "hire") else None)
                if job["stage"] == "done":
                    main_refresh(store, user)
                    return
                job = rpc(store, user, draft, "claim")
            except Exception as exc:
                LOG.warning("Demo receptionist preparation stopped at %s", job["stage"])
                # Error text is deliberately bounded and contains no provider responses, tickets or keys.
                message = ("Voice save or hire was interrupted. Check status before resuming."
                           if job["stage"] in ("save", "hire") else "Audition step interrupted. Resume after checking readiness.")
                if isinstance(exc, HTTPException):
                    if isinstance(exc.detail, str) and exc.detail.startswith((
                        "Voice save is uncertain", "Voice availability", "This audition has expired",
                        "Your ElevenLabs credit allowance", "Your ElevenLabs voice library",
                        "Voice provider authentication failed", "Audition providers are unavailable",
                    )):
                        message = exc.detail
                    elif isinstance(exc.detail, dict) and exc.detail.get("code") == "audition_creation_limit_reached":
                        message = "The demo's monthly Audition creation quota has been reached."
                try:
                    rpc(store, user, draft, "fail", worker=job.get("lease"), failure=message)
                except (HTTPException, PreparationStopped):
                    pass
                return


def main_refresh(store, user):
    from .main import clear_inbound_call_boot_cache
    clear_inbound_call_boot_cache(user.business_id)
    refresh_knowledge(store, user)


def build_router(store):
    router = APIRouter(prefix="/api/demo/preparation")

    def access(command):
        user = session()
        job, _ = read(store, user, command, "prepared")
        return user, job

    @router.post("/receptionists_catalog")
    def list_catalog(command: Catalog):
        access(command)
        rows = (store.table("receptionist_catalog").select(CATALOG_FIELDS).eq("is_active", True)
                .order("id").range(command.offset, command.offset+24).execute().data or [])
        return {"items": [{k: v for k, v in row.items() if k != "elevenlabs_voice_id"} for row in rows
                          if row.get("elevenlabs_voice_id") and row.get("avatar")],
                "next_offset": command.offset+25 if len(rows)==25 else None}

    @router.post("/receptionists_status")
    def status(command: Cursor):
        user, draft = access(command)
        try:
            return verified_status(store, user, rpc(store, user, draft, "read"))
        except PreparationStopped:
            raise HTTPException(409, "Receptionist preparation is unavailable.") from None

    @router.post("/receptionists_prepare")
    def prepare(command: Prepare, tasks: BackgroundTasks):
        user, draft = access(command)
        try:
            job = rpc(store, user, draft, "read")
            if job["stage"] == "unstarted":
                if not command.design or command.restart_expired:
                    raise HTTPException(422, "Provide a researched custom design and catalog choice.")
                catalog_choice(store, command.design.catalog_key)
                job = rpc(store, user, draft, "init", payload={"design": command.design.model_dump()})
            if command.design and command.design.model_dump() != unpack(store, user, draft, job)["design"]:
                raise HTTPException(409, "Resume the existing design. Changing the prospect requires owner reset.")
            if command.restart_expired:
                job = expired_restart(store, user, draft, job)
            if job["stage"] == "done" or job["busy"]:
                return verified_status(store, user, job)
            claimed = rpc(store, user, draft, "claim")
            tasks.add_task(work, store, user, draft, claimed)
            return public_status(claimed)
        except PreparationStopped:
            raise HTTPException(409, "Check the owner-approved demo state and try again.") from None

    return router
