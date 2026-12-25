"""One server-designated workspace. No client-provided business or owner IDs."""
import os
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from pydantic import BaseModel, Field

from .authorization import current_tenant


def in_demo():
    return bool(getattr(current_tenant.get(), "is_demo", False))


class PreparationStopped(Exception):
    """The shared workspace is no longer reserved for this generation."""


def claimed_demo(store, generation, *, fields="id,demo_generation,demo_state"):
    """Read the server-designated workspace and reject stale or interrupted work."""
    rows = (store.table("businesses").select(fields).eq("is_demo", True)
            .limit(1).execute().data or [])
    if (type(generation) is not int or generation <= 0 or len(rows) != 1
            or rows[0]["demo_generation"] != generation or rows[0]["demo_state"] != "preparing"):
        raise PreparationStopped("A successfully reset and claimed demo is required")
    pending = (store.table("demo_resets").select("id").eq("business_id", rows[0]["id"])
               .eq("outcome", "pending").limit(1).execute().data or [])
    if pending:
        raise PreparationStopped("A reset is awaiting owner approval")
    return rows[0]


def require_generation(business, claims):
    if business.get("is_demo"):
        generation = business.get("demo_generation")
        if generation is None or (claims or {}).get("demo_generation") != generation:
            raise HTTPException(409, "This demo session has ended.")
    elif (claims or {}).get("demo_generation") is not None:
        raise HTTPException(403, "Demo session unavailable.")


def knowledge_key(business):
    return (f"{business['id']} demo {business['demo_generation']}"
            if business.get("is_demo") else business["id"])


def destination(channel):
    if channel == "call":
        value = os.getenv("NODEMERE_DEMO_LINE", "").strip()
        valid = re.fullmatch(r"\+[1-9][0-9]{7,14}", value)
    elif channel == "email":
        value = os.getenv("NODEMERE_DEMO_EMAIL", "").strip()
        valid = re.fullmatch(r"[a-zA-Z0-9._+%-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", value)
    else:
        valid = False
    if not valid:
        raise HTTPException(503, "Dedicated demo destination is unavailable.")
    return value


def contact_destination(store, business_id, generation, channel):
    """Only use the encrypted confirmation from this prepared generation."""
    from .audit import StampedQuery
    from .envelope import Envelope, is_encrypted
    from .authorization import ScopedClient

    tenant = current_tenant.get()
    if tenant and (not tenant.is_demo or str(tenant.business_id) != str(business_id)
                   or tenant.demo_generation != generation):
        raise HTTPException(409, "This demo session has ended.")
    if isinstance(store, ScopedClient):
        store = store.raw
    try:
        result = StampedQuery(store.rpc("nodemere_demo_contact_route", {
            "workspace": business_id, "epoch": generation,
        })).execute().data
        if not result or not is_encrypted(result.get("contact_details")):
            raise ValueError()
        details = Envelope(store.database).decode(result["contact_details"], business_id=business_id,
            resource="demo_preparations", record_id=result["id"], field="contact_details")
        return details["phone" if channel == "call" else "email"]
    except Exception:
        raise HTTPException(503, "Confirmed demo contact details are unavailable.") from None


def guard_route(tenant, path, method):
    if not getattr(tenant, "is_demo", False):
        return
    path = path.rstrip("/")
    if not getattr(tenant, "service", False) and getattr(tenant, "role", None) != "OWNER":
        read = method in ("GET", "HEAD")
        if (path.startswith("/users/me/account/reset")
                or path == "/users/me/account/delete"
                or path.startswith("/api/sonar/bugs")
                or (path.startswith("/api/demo/reports/") and path.endswith("/pdf"))
                or (not read and path.startswith("/api/cron"))
                or "export" in path.split("/")):
            raise HTTPException(403, "Unavailable in demo")
    if (path.startswith(("/users/me/integrations/", "/create-checkout-session",
                         "/api/sonar/billing/portal", "/users/me/onboarding",
                         "/api/sonar/payments/outbound-test"))
        or (method not in ("GET", "HEAD") and path.startswith((
            "/api/sonar/scenarios", "/api/workforce/",
            "/api/scenarios", "/api/trigger-scenario", "/api/sonar/payments/test-mode",
            "/api/sonar/send-email", "/api/sonar/cancel-subscription")))):
        raise HTTPException(403, "Unavailable in the shared demo.")


# Representatives can present simulated customer payments. These exact routes
# already use the demo-only simulation path; platform billing remains guarded.
def payment_permission(tenant, path, method):
    if not getattr(tenant, "is_demo", False):
        return None
    if method == "GET" and path in {
        "/api/sonar/billing/usage", "/api/sonar/payments", "/api/sonar/invoices",
        "/api/sonar/payments/test-mode",
    }:
        return "operations.read"
    if method == "POST" and path in {
        "/api/sonar/create-payment", "/api/sonar/create-customer", "/api/sonar/update-customer",
        "/api/sonar/send-payment-link", "/api/sonar/create-payment-profile",
        "/api/sonar/create-invoice", "/api/sonar/send-invoice", "/api/sonar/refund-payment",
        "/api/sonar/update-payment",
    }:
        return "operations.manage"
    return None


class Command(BaseModel):
    action: Literal["request", "approve", "deny", "reset", "grant", "revoke"]
    generation: int = Field(ge=0)
    ticket: UUID | None = None
    viewer: UUID | None = None


def build_router(store):
    router = APIRouter(prefix="/api/demo")

    def access():
        tenant = current_tenant.get()
        if not tenant or tenant.service:
            raise HTTPException(403, "Sign in to continue.")
        config = (store.table("demo_locker").select("owner_id,viewers")
                  .limit(1).execute().data or [{}])[0]
        if tenant.actor_id == config.get("owner_id"):
            return tenant, "owner", config
        if tenant.is_demo:
            return tenant, "rep", {}
        role = "viewer" if tenant.actor_id in (config.get("viewers") or []) else None
        return tenant, role, config

    @router.get("/status")
    def status(response: Response, locker: bool = False):
        response.headers["Cache-Control"] = "private, no-store"
        tenant, role, config = access()
        if locker and role not in ("owner", "viewer"):
            raise HTTPException(403, "Locker access required.")
        if not role:
            return {"role": None}
        query = store.table("businesses").select("id,name,demo_generation,demo_state").eq("is_demo", True)
        if role == "rep":
            query = query.eq("id", tenant.business_id)
        business = (query.limit(1).execute().data or [None])[0]
        if not business:
            return {"role": role, "business": None}
        fields = "id,outcome,requested_at,decided_at" + (",requested_by,decided_by,error_code" if locker else "")
        rows = (store.table("demo_resets").select(fields).eq("business_id", business["id"])
                .order("requested_at", desc=True).limit(20 if locker else 1).execute().data or [])
        result = {"role": role, "business": business, "history": rows}
        if role == "owner" and tenant.is_demo:
            result["in_demo"] = True
        if business.get("demo_state") == "ready":
            try:
                result["cleanup_pending"] = store.rpc("nodemere_demo_cleanup_pending", {"workspace": business["id"]}).execute().data is True
            except Exception:
                result["cleanup_pending"] = True
        if locker and role == "owner":
            result.update(viewers=config["viewers"], line_configured=configured("call"),
                          email_configured=configured("email"))
        return result

    @router.post("/control")
    def control(command: Command, tasks: BackgroundTasks):
        tenant, role, _ = access()
        if role != ("rep" if command.action == "request" else "owner"):
            raise HTTPException(403, "This action is restricted.")
        result = store.rpc("nodemere_demo_control", {
            "actor": tenant.actor_id, "action": command.action, "expected_generation": command.generation,
            "ticket": str(command.ticket) if command.ticket else None,
            "viewer": str(command.viewer) if command.viewer else None,
        }).execute().data
        if result not in {"denied", "completed", "pending", "updated"}:
            messages = {
                "busy": "Finish active calls before resetting. Preparation stays blocked.",
                "audition_busy": "Wait for the current Audition step to finish before resetting.",
                "failed": "Cleanup failed. Changes were rolled back and preparation is blocked.",
                "invalid": "Check the viewer’s account ID.",
                "forbidden": "This action is restricted.",
            }
            raise HTTPException(403 if result == "forbidden" else 409,
                                messages.get(result, "Demo changed. Refresh and try again."))
        if result == "completed":
            from .demo_snapshot_cleanup import run_reset_cleanup
            tasks.add_task(run_reset_cleanup, store, tenant.actor_id)
        return {"outcome": result}

    return router


def configured(channel):
    try:
        destination(channel)
        return True
    except HTTPException:
        return False
