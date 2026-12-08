"""Partner-only API, first-party attribution, and scheduled reward reconciliation."""

import asyncio
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import logging
import os
import re
import unicodedata
from uuid import UUID

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from postgrest.exceptions import APIError
from pydantic import BaseModel, EmailStr, Field, SecretStr
from supabase_auth.errors import AuthApiError

from .email_delivery_service import RESEND_SEND_URL, SystemResendConfiguration
from .authorization import PARTNER_ROLE
from .partner_billing import iso_time, paid_progress, stripe_paid_periods, timestamp


VISITOR_COOKIE = "nodemere_referral"
MARKER_COOKIE = "nodemere_referral_present"
REFERRAL_FIELDS = (
    "customer_id,referral_id,partner_id,business_id,clicked_at,registered_at,business_registered_at,"
    "expires_at,paid_seconds,paid_at,qualified_at,paid_on,status,amount_cents"
)
PARTNER_FIELDS = "id,full_name,email,code,short_code,email_updates,payout_contact,created_at"
REFERRAL_SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
REFERRAL_RACIAL_LABEL = re.compile(
    r"(?:^|-)(?:white|black|asian|latino|latina|hispanic|african-american|native-american)"
    r"-?(?:boy|girl|man|woman|men|women|guy|kid|person|people)(?=-|$)"
)
LEGACY_REFERRAL_CODE = re.compile(r"(?:[1-9][0-9]{3}|[a-f0-9]{12})")
RESERVED_REFERRAL_SLUGS = {"admin", "api", "login", "nodemere", "official", "partners", "pricing", "signup", "support"}
CHOOSE_ANOTHER_REFERRAL_NAME = "Please choose another referral name."
REFERRAL_NAME_CHECK_UNAVAILABLE = "We couldn't check that name right now. Please try again."
REFERRAL_NAME_MODERATION_PRESET = "@preset/nodemere-moderator"
STATUSES = {"registered", "qualifying", "held", "ready", "owed", "paid", "expired", "rejected"}
MAIL_COPY = {
    "registered": ("A business registered through your link", "A business you referred has registered for Nodemere."),
    "subscribed": ("A referred business subscribed", "A business you referred started a qualifying paid subscription."),
    "qualified": ("You earned a referral reward", "Your referral completed 30 paid days. Your reward is ready for manual review."),
}


class PartnerSettings(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email_updates: bool
    payout_contact: str = Field(default="", max_length=300)


class PartnerReferralName(BaseModel):
    slug: str = Field(max_length=80)


class PartnerAccountDeletion(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=256)


class PartnerSignup(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: SecretStr
    phone: str = Field(min_length=7, max_length=32)


class RewardAction(BaseModel):
    note: str = Field(default="", max_length=600)
    paid_on: date | None = None


class Partners:
    def __init__(self, database, *, auth_url, auth_key, new_auth_client, stripe_key, resend_key, resend_sender):
        self.db = database
        self.auth_url = (auth_url or "").strip().rstrip("/")
        self.auth_key = auth_key
        self.new_auth_client = new_auth_client
        self.secret = os.getenv("PARTNER_TRACKING_SECRET", "")
        self.origin = os.getenv("PARTNER_FRONTEND_URL", "https://partners.nodemere.ai").rstrip("/")
        self.referral_origin = os.getenv("PARTNER_REFERRAL_URL", "https://nodemere.ai").rstrip("/")
        self.stripe_key = stripe_key
        self.email = SystemResendConfiguration(resend_sender, resend_key)
        self.enabled = bool(self.auth_url and self.auth_key and self.secret)

    def rpc(self, name, **parameters):
        return self.db.rpc(f"partner_{name}", parameters).execute().data

    def require_enabled(self):
        if not self.enabled:
            raise HTTPException(503, "Nodemere Partners is temporarily unavailable.")

    def signup(self, data, request):
        self.require_enabled()
        email = str(data.email).lower()
        name = data.full_name.strip()
        password = data.password.get_secret_value()
        if not name or not 8 <= len(password) <= 256:
            raise HTTPException(422, "Enter a name and a password of 8 to 256 characters.")

        peer = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-forwarded-for", peer).rsplit(",", 1)[-1].strip()
        email_key, network_key = (
            hmac.new(self.secret.encode(), value.encode(), hashlib.sha256).hexdigest()
            for value in (f"email:{email}", f"network:{forwarded[:120]}")
        )
        if not self.rpc("signup_allowed", email_key=email_key, network_key=network_key):
            raise HTTPException(429, "Too many signup attempts. Wait a few minutes and try again.")
        try:
            self.db.auth.admin.create_user({
                "email": email,
                "password": password,
                "email_confirm": False,
                "role": PARTNER_ROLE,
                "user_metadata": {"full_name": name, "phone": data.phone.strip()},
            })
        except AuthApiError as exc:
            if exc.code in {"email_exists", "user_already_exists"}:
                return
            if exc.code in {"weak_password", "password_too_short"}:
                raise HTTPException(422, "Choose a stronger password and try again.") from None
            logging.warning("partners.signup.event_1")
            raise HTTPException(503, "Partner signup is temporarily unavailable.") from None
        path = "/partners/index.html" if self.origin == "http://localhost:5173" else "/"
        try:
            self.new_auth_client().auth.resend({
                "type": "signup", "email": email,
                "options": {"email_redirect_to": f"{self.origin}{path}?view=login"},
            })
        except AuthApiError:
            logging.warning("partners.signup_email.event_1")
            raise HTTPException(503, "Account created. Resend the confirmation email from the log-in screen.") from None

    def capture(self, request, customer_id):
        if not self.enabled:
            return
        visitor = self.visitor(request)
        if visitor:
            try:
                self.rpc("capture_registration", visitor=visitor, customer=str(customer_id))
            except Exception:
                # A referral storage outage must not block customer signup.
                logging.warning("partners.capture.event_1")

    @staticmethod
    def visitor(request):
        try:
            return str(UUID(request.cookies.get(VISITOR_COOKIE, "")))
        except ValueError:
            return None

    def identify(self, token):
        self.require_enabled()
        try:
            response = requests.get(f"{self.auth_url}/auth/v1/user", headers={
                "apikey": self.auth_key,
                "Authorization": f"Bearer {token}",
            }, timeout=8, allow_redirects=False)
            if response.status_code in {400, 401, 403}:
                raise HTTPException(401, "Please sign in with your verified partner account.")
            response.raise_for_status()
            user = response.json()
            user_id = str(UUID(user["id"]))
        except (requests.RequestException, ValueError, KeyError):
            raise HTTPException(503, "Partner sign-in is temporarily unavailable.") from None
        if user.get("role") != PARTNER_ROLE:
            raise HTTPException(403, "Use your Partners account email to log in.")
        if not user.get("email_confirmed_at") or not user.get("email") or user.get("is_anonymous"):
            raise HTTPException(403, "Verify your email to open your partner dashboard.")
        email = str(user["email"]).strip().lower()
        rows = self.db.table("partner_accounts").select(PARTNER_FIELDS).eq("id", user_id).execute().data
        if not rows:
            submitted_name = (user.get("user_metadata") or {}).get("full_name")
            name = (submitted_name.strip()[:120] if isinstance(submitted_name, str) else "") or email[:120]
            try:
                self.db.table("partner_accounts").upsert(
                    {"id": user_id, "email": email, "full_name": name},
                    on_conflict="id", ignore_duplicates=True,
                ).execute()
            except APIError as exc:
                if exc.code == "P9000":
                    raise HTTPException(503, "No referral codes are currently available.") from None
                if exc.code == "23503":
                    raise HTTPException(401, "Your partner session has expired. Log in again.") from None
                raise
            rows = self.db.table("partner_accounts").select(PARTNER_FIELDS).eq("id", user_id).execute().data
        account = rows[0]
        if account["email"] != email:
            self.db.table("partner_accounts").update({"email": email}).eq("id", user_id).execute()
            account["email"] = email
        account["is_admin"] = bool(
            self.db.table("partner_admins").select("partner_id").eq("partner_id", user_id).execute().data
        )
        account["referral_url"] = f"{self.referral_origin}/r/{account['short_code']}"
        return account

    def account_with_referral_slug(self, account):
        try:
            settings = self.rpc("referral_link_settings", owner=account["id"])
        except APIError as exc:
            if exc.code in {"PGRST202", "42883"}:
                return account
            raise
        account = {**account, "referral_link_editable": settings["can_edit"]}
        if settings["last_change"]:
            account["referral_link_last_change"] = True
        if settings["slug"]:
            slug = settings["slug"]
            account.update(referral_slug=slug, referral_url=f"{self.referral_origin}/r/{slug}")
        return account

    def check_referral_name(self, slug):
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE)
        try:
            response = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": REFERRAL_NAME_MODERATION_PRESET,
                    "messages": [{"role": "user", "content": slug}],
                    "max_tokens": 512,
                },
                timeout=(3, 15),
                allow_redirects=False,
            )
            response.raise_for_status()
            choice = response.json()["choices"][0]
            message = choice["message"].get("content")
        except requests.HTTPError as exc:
            logging.warning("partners.referral_moderation.provider_http_error status=%s", exc.response.status_code)
            raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE) from None
        except (requests.RequestException, ValueError, IndexError, KeyError, TypeError):
            logging.warning("partners.referral_moderation.provider_response_unavailable")
            raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE) from None
        verdict = message.strip().upper() if isinstance(message, str) else ""
        if verdict == "BLOCK" or choice.get("finish_reason") == "content_filter":
            raise HTTPException(422, CHOOSE_ANOTHER_REFERRAL_NAME)
        if verdict != "ALLOW":
            logging.warning("partners.referral_moderation.no_verdict truncated=%s", choice.get("finish_reason") == "length")
            raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE)

    def suggest_referral_slug(self, user):
        first_name = next(iter(user["full_name"].split()), "")
        ascii_name = unicodedata.normalize("NFKD", first_name).encode("ascii", "ignore").decode()
        base = re.sub(r"[^a-z0-9]+", "", ascii_name.lower()).lstrip("0123456789")[:24]
        if not base or base in RESERVED_REFERRAL_SLUGS:
            base = "partner"
        candidates = []
        if len(base) >= 3 and not LEGACY_REFERRAL_CODE.fullmatch(base):
            candidates.append(base)
        for number in range(2, 51):
            suffix = f"-{number}"
            candidates.append(base[:24 - len(suffix)] + suffix)
        if user.get("short_code"):
            candidates.append(f"{base[:19]}-{user['short_code']}")

        try:
            claims = (self.db.table("partner_referral_aliases").select("slug,partner_id")
                      .in_("slug", candidates).execute().data)
        except APIError as exc:
            if exc.code in {"PGRST205", "42P01"}:
                raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE) from None
            raise
        taken = {claim["slug"] for claim in claims if claim["partner_id"] != user["id"]}
        return next((candidate for candidate in candidates if candidate not in taken), None)

    def save_referral_slug(self, user, value):
        if not user.get("payout_contact"):
            raise HTTPException(409, "Set up payouts before editing your referral link.")
        slug = re.sub(r"\s+", "-", value.strip().lower())
        if (not 3 <= len(slug) <= 24 or not REFERRAL_SLUG.fullmatch(slug)
                or LEGACY_REFERRAL_CODE.fullmatch(slug) or slug in RESERVED_REFERRAL_SLUGS
                or REFERRAL_RACIAL_LABEL.search(slug)):
            raise HTTPException(422, CHOOSE_ANOTHER_REFERRAL_NAME)
        user = self.account_with_referral_slug(user)
        if user.get("referral_slug") == slug:
            return user
        if user.get("referral_link_editable") is False:
            raise HTTPException(409, "You can no longer change this referral link.")
        try:
            claims = (self.db.table("partner_referral_aliases").select("partner_id,is_current")
                      .eq("slug", slug).limit(1).execute().data)
        except APIError as exc:
            if exc.code in {"PGRST205", "42P01"}:
                raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE) from None
            raise
        if claims and claims[0]["partner_id"] != user["id"]:
            raise HTTPException(409, CHOOSE_ANOTHER_REFERRAL_NAME)
        if claims and claims[0]["is_current"]:
            return self.account_with_referral_slug(user)

        # An alias already owned by this account was moderated when first claimed.
        if not claims:
            self.check_referral_name(slug)
        result = self.rpc("set_referral_slug", owner=user["id"], requested_slug=slug)
        if result == "unavailable":
            raise HTTPException(409, CHOOSE_ANOTHER_REFERRAL_NAME)
        if result == "limit_reached":
            raise HTTPException(409, "You can no longer change this referral link.")
        if result == "payout_required":
            raise HTTPException(409, "Set up payouts before editing your referral link.")
        if result != "saved":
            raise HTTPException(503, REFERRAL_NAME_CHECK_UNAVAILABLE)
        return self.account_with_referral_slug(user)

    def delete_account(self, user, password):
        reward_message = "Contact support@nodemere.ai to resolve your outstanding rewards before deleting your account."
        try:
            has_unpaid_rewards = self.rpc("account_has_unpaid_rewards", owner=user["id"])
        except APIError as exc:
            if exc.code in {"PGRST202", "42883"}:
                raise HTTPException(503, "Account deletion is temporarily unavailable.") from None
            raise
        if has_unpaid_rewards:
            raise HTTPException(409, reward_message)
        try:
            verified = self.new_auth_client().auth.sign_in_with_password({
                "email": user["email"], "password": password.get_secret_value(),
            })
        except AuthApiError as exc:
            if exc.code == "invalid_credentials":
                raise HTTPException(403, "The password is incorrect.") from None
            if exc.status == 429:
                raise HTTPException(429, "Too many attempts. Wait a few minutes and try again.") from None
            raise HTTPException(503, "Account deletion is temporarily unavailable.") from None
        if not verified.user or str(verified.user.id) != user["id"]:
            raise HTTPException(403, "Could not verify this partner account.")

        try:
            # The Auth deletion trigger cleans up the profile in the same transaction.
            self.db.auth.admin.delete_user(user["id"], should_soft_delete=False)
        except AuthApiError:
            if self.rpc("account_has_unpaid_rewards", owner=user["id"]):
                raise HTTPException(409, reward_message) from None
            logging.warning("partners.delete_account.failed")
            raise HTTPException(503, "Account deletion is temporarily unavailable.") from None

    def period_rewards(self, partner_id, days):
        # Match the analytics RPC's UTC calendar window, including today.
        today = datetime.now(timezone.utc).date()
        start = today - timedelta(days=days - 1)
        end = today + timedelta(days=1)
        totals = {"qualified": 0, "earned": 0, "paid": 0}
        cursor = None
        batch_size = 250
        while True:
            query = (self.db.table("partner_referral_rows")
                     .select("customer_id,status,amount_cents")
                     .eq("partner_id", partner_id)
                     .in_("status", ["ready", "owed", "paid"])
                     .gte("qualified_at", f"{start}T00:00:00Z")
                     .lt("qualified_at", f"{end}T00:00:00Z"))
            if cursor is not None:
                query = query.gt("customer_id", cursor)
            rows = query.order("customer_id").limit(batch_size).execute().data
            for row in rows:
                amount = row["amount_cents"]
                totals["qualified"] += 1
                totals["earned"] += amount
                if row["status"] == "paid":
                    totals["paid"] += amount
            if len(rows) < batch_size:
                return totals
            cursor = rows[-1]["customer_id"]

    def dashboard_rows(self, *, partner_id, state, page, paid_only=False, admin=False):
        columns = REFERRAL_FIELDS
        if admin:
            columns += ",review_flag,billing_checked_at,competing_attribution"
        query = self.db.table("partner_referral_rows").select(columns)
        if partner_id:
            query = query.eq("partner_id", partner_id)
        if paid_only:
            query = query.eq("status", "paid")
        elif state:
            query = query.eq("status", state)
        if not admin:
            query = query.is_("review_flag", "null")
        order = "paid_on" if paid_only else "registered_at"
        rows = query.order(order, desc=True).order("customer_id").range(page * 20, page * 20 + 20).execute().data
        shown = rows[:20]
        self.add_business_names(shown)
        if not admin:
            for row in shown:
                row.pop("customer_id")
                row.pop("business_id")
        return {"rows": shown, "has_more": len(rows) > 20}

    def add_business_names(self, rows):
        if not rows:
            return
        businesses = self.db.table("businesses").select("id,name").in_(
            "id", [row["business_id"] for row in rows]
        ).execute().data
        profiles = self.db.table("users").select("id,plan,subscription_status").in_(
            "id", [row["customer_id"] for row in rows]
        ).execute().data
        names = {str(row["id"]): row.get("name") for row in businesses}
        plans = {row["id"]: row for row in profiles}
        for row in rows:
            row["business_name"] = names.get(str(row["business_id"])) or "Business name unavailable"
            profile = plans.get(row["customer_id"], {})
            plan = str(profile.get("plan") or "").strip().lower()
            row["plan"] = plan.title() if plan in {"free", "essentials", "pro", "ultra"} else "Unavailable"
            row["subscription_status"] = profile.get("subscription_status") if row["plan"] != "Free" else None

    def reconcile(self, referral, *, keep_lease=False):
        if not self.stripe_key:
            raise RuntimeError("Partner Stripe reader is unavailable")
        rows = self.db.table("users").select("stripe_customer_id").eq("id", referral["customer_id"]).execute().data
        customer = rows[0].get("stripe_customer_id") if rows else None
        registered = timestamp(referral["registered_at"])
        deadline = timestamp(referral["expires_at"])
        periods, evidence = [], []
        if customer and not customer.startswith("sim_cus_"):
            periods, evidence = stripe_paid_periods(customer, registered, deadline, self.stripe_key)
        paid_seconds, qualified = paid_progress(periods, registered, deadline, datetime.now(timezone.utc).timestamp())
        paid_at = min((max(start, paid, registered) for start, _, paid in periods), default=None)
        return self.rpc("billing_result", target=referral["customer_id"], lease=referral["check_token"],
                        paid_time=iso_time(paid_at), seconds_paid=paid_seconds, qualified_time=iso_time(qualified),
                        evidence=evidence, keep_lease=keep_lease and qualified is not None)

    def record_action(self, target, admin, action, data):
        if action not in {"approve", "reject", "pay"}:
            raise HTTPException(404, "Unknown reward action.")
        reward = self.db.table("partner_rewards").select("status").eq("customer_id", target).execute().data
        if not reward:
            raise HTTPException(404, "Reward unavailable.")
        existing = reward[0]["status"]
        desired = {"approve": "owed", "reject": "rejected", "pay": "paid"}[action]
        if desired == existing or (action == "approve" and existing == "paid"):
            return {"status": existing}
        note = data.note.strip()
        if action == "reject" and not note:
            raise HTTPException(422, "Enter a rejection reason.")
        if action == "pay" and (not data.paid_on or data.paid_on > datetime.now(timezone.utc).date()):
            raise HTTPException(422, "Enter a payment date on or before today.")
        lease = None
        if action == "approve":
            if existing != "ready":
                raise HTTPException(409, "This reward has changed. Refresh the review queue.")
            jobs = self.rpc("billing_jobs", target=target)
            if not jobs:
                raise HTTPException(409, "This reward is being reviewed. Try again in a moment.")
            try:
                if not self.reconcile(jobs[0], keep_lease=True):
                    raise HTTPException(409, "This reward has changed. Refresh the review queue.")
            except HTTPException:
                raise
            except Exception:
                logging.warning("partners.admin_billing.event_1")
                raise HTTPException(503, "Stripe billing could not be verified. Try again after review.") from None
            lease = jobs[0]["check_token"]
        status = self.rpc("reward_action", target=target, admin=admin, requested_action=action,
                          action_note=note, payment_date=data.paid_on.isoformat() if data.paid_on else None,
                          lease=lease)
        if status == "forbidden":
            raise HTTPException(403, "Partner administrator access is required.")
        if status == "missing":
            raise HTTPException(404, "Reward unavailable.")
        if status == "conflict":
            raise HTTPException(409, "This reward has changed. Refresh the review queue.")
        return {"status": status}

    def send_notifications(self):
        if self.email.missing_fields():
            return
        for job in self.rpc("email_jobs"):
            title, body = MAIL_COPY[job["event"]]
            try:
                response = requests.post(RESEND_SEND_URL, headers={
                    "Authorization": f"Bearer {self.email.api_key}",
                    "Idempotency-Key": f"nodemere-partners/{job['id']}",
                }, json={
                    "from": self.email.sender_email,
                    "to": [job["recipient"]],
                    "subject": title,
                    "text": f"{body}\n\nOpen your Nodemere Partners dashboard: {self.origin}/",
                }, timeout=8)
                response.raise_for_status()
                self.db.table("partner_email_outbox").update({
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", job["id"]).execute()
            except requests.RequestException:
                logging.warning("partners.notification.event_1")

    async def run(self):
        while True:
            try:
                await asyncio.to_thread(self.rpc, "register_businesses")
                if self.stripe_key:
                    jobs = await asyncio.to_thread(self.rpc, "billing_jobs")
                    results = await asyncio.gather(
                        *(asyncio.to_thread(self.reconcile, referral) for referral in jobs),
                        return_exceptions=True,
                    )
                    if any(isinstance(result, Exception) for result in results):
                        logging.warning("partners.billing.event_1")
                await asyncio.to_thread(self.send_notifications)
            except Exception:
                logging.warning("partners.worker.event_1")
            await asyncio.sleep(30)

    def router(self, customer_identity):
        router = APIRouter(tags=["Partners"])
        bearer = HTTPBearer()

        def account(token: HTTPAuthorizationCredentials = Depends(bearer)):
            return self.identify(token.credentials)

        def admin(user=Depends(account)):
            if not user["is_admin"]:
                raise HTTPException(403, "Partner administrator access is required.")
            return user

        @router.get("/r/{code}", include_in_schema=False)
        def click(code: str, request: Request):
            response = RedirectResponse("/", status_code=302, headers={"Cache-Control": "private, no-store"})
            if not self.enabled or len(code) > 24 or not (
                LEGACY_REFERRAL_CODE.fullmatch(code) or (len(code) >= 3 and REFERRAL_SLUG.fullmatch(code))
            ):
                return response
            if (request.headers.get("sec-purpose") or request.headers.get("purpose")) or request.headers.get("sec-fetch-mode") not in {None, "navigate"}:
                return response
            if request.headers.get("sec-fetch-dest") not in {None, "document"}:
                return response
            agent = request.headers.get("user-agent", "")
            if not agent or re.search(r"bot|crawler|spider|preview|slackbot|facebookexternalhit", agent, re.I):
                return response
            # Render supplies the proxy peer chain and Vercel preserves its
            # verified client hop. Hash a bounded value before storing it.
            network = request.headers.get("x-vercel-forwarded-for") or (
                request.client.host if request.client else "unknown"
            )
            fingerprint = hmac.new(self.secret.encode(), network[:150].encode(), hashlib.sha256).hexdigest()
            try:
                visitor = self.rpc("track_click", ref_code=code, visitor=self.visitor(request),
                                   visitor_fingerprint=fingerprint)
            except Exception:
                logging.warning("partners.click.event_1")
                return response
            if visitor and visitor != self.visitor(request):
                secure = not self.referral_origin.startswith("http://localhost")
                for name, value in ((VISITOR_COOKIE, visitor), (MARKER_COOKIE, "1")):
                    response.set_cookie(name, value, max_age=180 * 86400, secure=secure,
                                        httponly=name == VISITOR_COOKIE, samesite="lax")
            return response

        @router.post("/api/partner-attribution/capture", status_code=204)
        def capture(request: Request, customer=Depends(customer_identity)):
            self.capture(request, customer.id)

        @router.post("/api/partners/signup", status_code=204)
        def signup(data: PartnerSignup, request: Request):
            self.signup(data, request)

        @router.get("/api/partners/account")
        def read_account(user=Depends(account)):
            return self.account_with_referral_slug(user)

        @router.post("/api/partners/account/popups/welcome")
        def claim_welcome_popup(user=Depends(account)):
            try:
                shown = self.rpc("claim_welcome_popup", owner=user["id"])
            except APIError as exc:
                if exc.code in {"PGRST202", "42883"}:
                    return {"show": False}
                raise
            return {"show": bool(shown)}

        @router.delete("/api/partners/account", status_code=204)
        def delete_account(confirmation: PartnerAccountDeletion, user=Depends(account)):
            self.delete_account(user, confirmation.password)

        @router.get("/api/partners/referral-link/suggestion")
        def suggest_referral_link(user=Depends(account)):
            return {"slug": self.suggest_referral_slug(user)}

        @router.patch("/api/partners/referral-link")
        def change_referral_link(name: PartnerReferralName, user=Depends(account)):
            return self.save_referral_slug(user, name.slug)

        @router.patch("/api/partners/account")
        def save_account(settings: PartnerSettings, user=Depends(account)):
            name = settings.full_name.strip()
            if not name:
                raise HTTPException(422, "Enter your full name.")
            values = {"full_name": name, "email_updates": settings.email_updates,
                      "payout_contact": settings.payout_contact.strip()}
            self.db.table("partner_accounts").update(values).eq("id", user["id"]).execute()
            return self.account_with_referral_slug({**user, **values})

        @router.get("/api/partners/dashboard")
        def dashboard(days: int | None = Query(30), user=Depends(account)):
            if days not in {0, 7, 30, 90, 365}:
                raise HTTPException(422, "Choose a supported date range.")
            partner_id = user["id"]
            totals = self.rpc("totals", owner=partner_id)
            analytics = self.rpc("analytics", owner=partner_id, days=days or None)
            return {
                "days": days,
                "totals": totals,
                "analytics": analytics,
                "period_rewards": self.period_rewards(partner_id, days) if days else {
                    "qualified": totals["qualified"],
                    "earned": totals["ready"] + totals["owed"] + totals["paid"],
                    "paid": totals["paid"],
                },
            }

        @router.get("/api/partners/referrals")
        def referrals(state: str = "", page: int = Query(0, ge=0), user=Depends(account)):
            if state and state not in STATUSES:
                raise HTTPException(422, "Unknown referral status.")
            return self.dashboard_rows(partner_id=user["id"], state=state, page=page)

        @router.get("/api/partners/payments")
        def payments(page: int = Query(0, ge=0), user=Depends(account)):
            return self.dashboard_rows(partner_id=user["id"], state="", page=page, paid_only=True)

        @router.get("/api/partners/admin/partners")
        def directory(page: int = Query(0, ge=0), search: str = Query("", max_length=120), user=Depends(admin)):
            query = self.db.table("partner_accounts").select(PARTNER_FIELDS)
            search = re.sub(r"[%_*(),]", "", search).strip()
            if search:
                query = query.ilike("full_name", f"%{search}%")
            rows = query.order("created_at", desc=True).order("id").range(page * 20, page * 20 + 20).execute().data
            shown = rows[:20]
            if shown:
                alerts = self.db.table("partner_click_alerts").select("partner_id,suppressed_clicks").in_(
                    "partner_id", [row["id"] for row in shown]
                ).execute().data
                counts = {row["partner_id"]: row["suppressed_clicks"] for row in alerts}
                for row in shown:
                    row["suppressed_clicks"] = counts.get(row["id"], 0)
            return {"rows": shown, "has_more": len(rows) > 20}

        @router.get("/api/partners/admin/referrals")
        def review(partner: UUID | None = None, state: str = "", page: int = Query(0, ge=0), user=Depends(admin)):
            if state and state not in STATUSES:
                raise HTTPException(422, "Unknown referral status.")
            owner = str(partner) if partner else None
            result = self.dashboard_rows(partner_id=owner, state=state, page=page, admin=True)
            ids = list({row["partner_id"] for row in result["rows"] if row["partner_id"] is not None})
            partners = self.db.table("partner_accounts").select("id,full_name").in_("id", ids).execute().data if ids else []
            names = {row["id"]: row["full_name"] for row in partners}
            for row in result["rows"]:
                row["partner_name"] = names.get(row["partner_id"], "Deleted partner")
            return {**result, "totals": self.rpc("totals", owner=owner)}

        @router.get("/api/partners/admin/referrals/{target}")
        def detail(target: UUID, user=Depends(admin)):
            rows = self.db.table("partner_referral_rows").select(
                "clicked_at,registered_at,business_registered_at,expires_at,paid_at,qualified_at,"
                "billing_checked_at,billing_evidence,review_flag,competing_attribution"
            ).eq("customer_id", str(target)).limit(1).execute().data
            if not rows:
                raise HTTPException(404, "Referral unavailable.")
            events = self.db.table("partner_reward_events").select("action,actor_id,note,created_at").eq(
                "customer_id", str(target)
            ).order("id", desc=True).execute().data
            actor_ids = list({row["actor_id"] for row in events if row["actor_id"]})
            if actor_ids:
                actors = self.db.table("partner_accounts").select("id,full_name").in_("id", actor_ids).execute().data
                names = {row["id"]: row["full_name"] for row in actors}
                for event in events:
                    event["actor_name"] = names.get(event["actor_id"])
            return {**rows[0], "events": events}

        @router.post("/api/partners/admin/referrals/{target}/{action}")
        def update_reward(target: UUID, action: str, data: RewardAction, user=Depends(admin)):
            return self.record_action(str(target), user["id"], action, data)

        return router
