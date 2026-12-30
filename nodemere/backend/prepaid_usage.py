"""Service-only API for verified prepaid contract usage. No provider side effects."""
from datetime import datetime


class Ledger:
    def __init__(self, db):
        self.db = db

    def _call(self, action, **data):
        data = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in data.items() if v is not None}
        result = self.db.rpc("nodemere_prepaid_usage_action", {"p_action": action, "p_data": data}).execute().data
        if not isinstance(result, dict):
            raise RuntimeError("Prepaid usage ledger unavailable")
        return result

    def activate(self, user_id, business_id, subscription_id, invoice_id, plan, term_months, period_start, period_end, paid_at, *, attempt_id, checkout_id, order_form_version, overage):
        return self._call("activate", user_id=str(user_id), business_id=business_id, subscription_id=subscription_id,
                          invoice_id=invoice_id, plan=plan, term_months=term_months, period_start=period_start, period_end=period_end, paid_at=paid_at,
                          attempt_id=attempt_id, checkout_id=checkout_id, order_form_version=order_form_version, overage=overage)

    def record(self, user_id, business_id, call_id, started_at, duration_seconds):
        return self._call("record", user_id=str(user_id), business_id=business_id, call_id=str(call_id),
                          started_at=started_at, duration_seconds=duration_seconds)

    def snapshot(self, user_id, business_id, at=None):
        return self._call("snapshot", user_id=str(user_id), business_id=business_id, at=at)

    def cancel(self, user_id, subscription_id, ended_at):
        return self._call("cancel", user_id=str(user_id), subscription_id=subscription_id, ended_at=ended_at)

    def close(self, user_id=None, at=None):
        return self._call("close", user_id=str(user_id) if user_id else None, at=at)

    def pending(self):
        return self._call("pending")["items"]

    def claim(self, outbox_id):
        return self._call("claim", outbox_id=outbox_id)

    def resolve(self, outbox_id, state, provider_id=None):
        return self._call("resolve", outbox_id=outbox_id, state=state, provider_id=provider_id)

    def waive(self, outbox_id, evidence):
        return self._call("waive", outbox_id=outbox_id, evidence=evidence)

    def recognize(self, subscription_id):
        return self._call("recognize", subscription_id=subscription_id)


    def overage(self, outbox_id):
        return self._call("overage", outbox_id=outbox_id)


    def has_history(self, user_id, business_id, at=None):
        return self._call("has_history", user_id=str(user_id), business_id=business_id, at=at)["has_history"] is True

