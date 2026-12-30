"""Trusted service/operator command; no automatic retry or Stripe writes.

The operator must establish a terminal unpaid void invoice OR obtain Stripe
support's authoritative confirmation that no invoice/charge exists for the
exact outbox obligation. Merely observing an empty list is insufficient.
Support must establish absence for the exact Stripe account/customer and
outbox metadata after all in-flight provider calls finished. Pause the worker
and verify no payment is processing before invoking; the case reference is an
operator attestation, not an automated support API lookup. Never put secrets
or customer details in the reason. Use explicit credentials and exact expected
project/account.
"""
import argparse
import os
import re
import subprocess

from backend.prepaid_usage import Ledger
from backend.xlead_sales_bridge import PrepaidOverageProvider


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-ref",required=True)
    parser.add_argument("--stripe-account",required=True)
    parser.add_argument("--outbox-id",type=int,required=True)
    parser.add_argument("--operator",required=True)
    parser.add_argument("--reason",required=True)
    proof=parser.add_mutually_exclusive_group(required=True)
    proof.add_argument("--void-invoice")
    proof.add_argument("--credited-subminimum-invoice")
    parser.add_argument("--original-balance-transaction")
    parser.add_argument("--reversal-balance-transaction")
    proof.add_argument("--stripe-support-case")
    parser.add_argument("--confirm-forgive-no-retry",action="store_true",required=True)
    parser.add_argument("--confirm-worker-quiesced",action="store_true",required=True,help="Confirm autocollection is paused and in-flight Stripe requests have completed.")
    args=parser.parse_args()
    if args.credited_subminimum_invoice and not (args.original_balance_transaction and args.reversal_balance_transaction):
        parser.error("Both original and reversal balance transaction IDs required.")
    if not args.credited_subminimum_invoice and (args.original_balance_transaction or args.reversal_balance_transaction):
        parser.error("Balance transaction IDs require credited subminimum invoice mode.")
    if not re.fullmatch(r"[a-z0-9]{20}",args.project_ref) or not re.fullmatch(r"acct_[A-Za-z0-9]+",args.stripe_account):
        parser.error("Expected exact project reference and Stripe account.")
    url=os.environ.get("NODEMERE_OVERAGE_OPERATOR_SUPABASE_URL","").rstrip("/")
    dbkey=os.environ.get("NODEMERE_OVERAGE_OPERATOR_SUPABASE_KEY","")
    key=os.environ.get("NODEMERE_OVERAGE_OPERATOR_STRIPE_KEY","")
    if url!=f"https://{args.project_ref}.supabase.co" or not dbkey or not key.startswith(("sk_live_","rk_live_")):
        parser.error("Explicit project-specific service credentials and live Stripe key required.")
    # No application env loader, no automatic production fallback.
    from supabase import create_client
    import stripe
    try:
        principal=subprocess.check_output(['whoami'],text=True,stderr=subprocess.DEVNULL).strip()
        acct=stripe.Account.retrieve(api_key=key)
        if acct.get("id")!=args.stripe_account:
            parser.error("Stripe account does not match.")
        db=create_client(url,dbkey)
        result=PrepaidOverageProvider(db,stripe,key,Ledger(db)).waive_unknown(
            args.outbox_id,operator=args.operator,reason=args.reason,principal=principal,worker_quiesced=args.confirm_worker_quiesced,
            invoice_id=args.void_invoice or args.credited_subminimum_invoice,support_case=args.stripe_support_case,
            original_balance_transaction=args.original_balance_transaction,reversal_balance_transaction=args.reversal_balance_transaction)
    except Exception:
        parser.exit(1,"Waiver refused or unavailable. Nothing will be retried automatically; review provider and ledger.\n")
    if result.get("state")!="waived":
        parser.exit(1,"Waiver not confirmed.\n")
    print(f"Overage {args.outbox_id}: waived, no automatic retry; original audit preserved.")


if __name__=="__main__":
    main()
