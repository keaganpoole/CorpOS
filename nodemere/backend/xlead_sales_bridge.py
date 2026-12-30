from __future__ import annotations

"""Account-first X Lead proposal bridge; no client-supplied pricing or rep identity."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import re
import time
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request

PRICES = {'Essentials': 20000, 'Pro': 60000, 'Ultra': 110000}
DISCOUNTS = {3: 0, 6: 5, 12: 10}
TERMS = '2026-10-28'
ORDER_FORM_VERSION = '2026-12-30'
OVERAGE_PLANS = {'Essentials': (200, 2500), 'Pro': (1000, 10000), 'Ultra': (2500, 25000)}
ORIGIN = 'https://nodemere.ai'
META = {'xlead_attempt_id','xlead_proposal_id','xlead_lead_id','xlead_seller_id'}
# A separate monthly ledger and provider-independent closure replaces the old
# Stripe-renewal counter for prepaid sales. Staging verification 2026-12-30:
# actual sandbox account-first Checkout, authenticated isolated Supabase,
# signed event dispatch with test-only mode guard, initial/renewal/cancel,
# monthly reset, subminimum balance reversal/waiver and captured $100 capped
# standalone invoice with replay protection. This is not live activation;
# every independent deployment/terms/collection flag remains required.
MONTHLY_PREPAID_ALLOWANCES_SUPPORTED = True
PREPAID_PROVIDER_STAGING_VERIFIED = True
STRIPE_EVIDENCE_VERSION = '2024-06-20'


def recurrence_matches(recurring, months):
    """A licensed one-year price is exactly twelve months of billing coverage."""
    count=recurring.get('interval_count')
    return type(count) is int and ((recurring.get('interval')=='month' and count==months)
                                   or (months==12 and recurring.get('interval')=='year' and count==1))


def sales_source(price):
    source=(price.get('metadata') or {}).get('source')
    return isinstance(source,str) and source.casefold()=='sales'


def subscription_invoice_metadata(invoice):
    # Webhooks may use the account's version; independently retrieved evidence
    # uses the same pinned API shape as X Lead's commission verifier.
    details=invoice.get('subscription_details') or (invoice.get('parent') or {}).get('subscription_details') or {}
    return details.get('metadata') or {}


def subscription_invoice_id(invoice):
    details=(invoice.get('parent') or {}).get('subscription_details') or {}
    value=invoice.get('subscription') or details.get('subscription')
    return value if isinstance(value,str) else None


def timestamp(value):
    if type(value) is not int or not 0<value<4102444800: fail(409,'Invalid verified billing timestamp.')
    return datetime.fromtimestamp(value,timezone.utc)


def verify_subscription_invoice(db, stripe, live_key, invoice_id, *, expected_livemode=True):
    """Actual paid/captured subscription invoice; never activate on an event alone."""
    provider=Provider(stripe,live_key,{},None,expected_livemode=expected_livemode)
    opts={'api_key':live_key,'stripe_version':STRIPE_EVIDENCE_VERSION}
    invoice=stripe.Invoice.retrieve(invoice_id,**opts)
    meta=subscription_invoice_metadata(invoice)
    metadata=verified_metadata({k:meta.get(k) for k in META})
    row=Store(db).call('bound_subscription',attempt=metadata['xlead_attempt_id'],metadata=metadata)
    checkout=provider.verify(row,provider.retrieve(row['checkout_id']))
    sub=subscription_invoice_id(invoice)
    if checkout.get('payment_status')!='paid' or checkout.get('status')!='complete' or checkout.get('subscription')!=sub:
        fail(409,'Invoice is not bound to a paid sales checkout.')
    quote=frozen_quote(row['quote'],require_order_form=expected_livemode); initial=invoice.get('billing_reason')=='subscription_create'
    setup=quote['setup_cents'] if initial else 0
    subtotal=quote['subscription_cents']; total=subtotal+setup
    lines=invoice.get('lines') or {}; items=lines.get('data') or []
    if (invoice.get('id')!=invoice_id or invoice.get('livemode') is not expected_livemode or invoice.get('status')!='paid'
        or invoice.get('paid') is not True or invoice.get('paid_out_of_band') is not False or invoice.get('currency')!='usd'
        or invoice.get('billing_reason') not in {'subscription_create','subscription_cycle'} or invoice.get('customer')!=row['customer_id']
        or meta.get('supabase_user_id')!=row['user_id'] or invoice.get('amount_paid')!=total or invoice.get('total')!=total
        or lines.get('has_more') is not False or len(items)!=(2 if setup else 1)):
        fail(409,'Paid invoice does not match the frozen proposal.')
    recurring=[item for item in items if item.get('type')=='subscription']
    if len(recurring)!=1: fail(409,'Paid invoice does not contain one recurring plan.')
    line=recurring[0]; price=line.get('price') or {}; period=line.get('period') or {}; recurrence=price.get('recurring') or {}
    if (line.get('quantity')!=1 or line.get('amount')!=subtotal or line.get('currency')!='usd' or line.get('proration') is not False
        or price.get('id')!=row['price_id'] or price.get('unit_amount')!=subtotal or price.get('livemode') is not expected_livemode or not recurrence_matches(recurrence,quote['months'])
        or not sales_source(price)): fail(409,'Paid invoice plan or term differs from the proposal.')
    if setup:
        extra=next(item for item in items if item is not line); fee_price=extra.get('price') or {}
        if (extra.get('type')!='invoiceitem' or extra.get('proration') is not False or extra.get('quantity')!=1 or extra.get('currency')!='usd'
            or extra.get('amount')!=setup or fee_price.get('id')!=row['setup_price_id'] or fee_price.get('livemode') is not expected_livemode or fee_price.get('recurring')):
            fail(409,'Paid invoice setup fee differs from the proposal.')
    charge=stripe.Charge.retrieve(invoice.get('charge'),**opts)
    if (charge.get('invoice')!=invoice_id or charge.get('customer')!=row['customer_id'] or charge.get('livemode') is not expected_livemode
        or charge.get('paid') is not True or charge.get('captured') is not True or charge.get('status')!='succeeded'
        or charge.get('currency')!='usd' or charge.get('amount_captured')!=total or charge.get('amount_refunded')!=0
        or charge.get('disputed') is not False): fail(409,'Invoice collection is not confirmed.')
    return {'user_id':row['user_id'],'subscription_id':sub,'invoice_id':invoice_id,'plan':quote['plan'].lower(),
            'term_months':quote['months'],'period_start':timestamp(period.get('start')),'period_end':timestamp(period.get('end')),
            'paid_at':timestamp((invoice.get('status_transitions') or {}).get('paid_at')),'initial':initial,
            **({'order_form_version':quote['order_form_version'],'overage':quote['overage'],
                'attempt_id':row['attempt'],'checkout_id':row['checkout_id']} if 'order_form_version' in quote else {})}


def overage_metadata(item):
    return {'nodemere_prepaid_overage_id':str(item['id']),'nodemere_prepaid_contract':item['subscription_id'],
            'nodemere_prepaid_cycle_start':item['cycle_start'],'nodemere_prepaid_cycle_end':item['cycle_end']}


class PrepaidOverageProvider:
    """One standalone invoice per durable closure/delta; never a renewal add-on.

    Unknown submissions are reconciled read-only. No provider call is allowed
    on a pending item until the database claim transitions it to unknown.
    """
    def __init__(self, db, stripe, live_key, ledger):
        self.db,self.stripe,self.ledger=db,stripe,ledger
        self.key=live_key
        self.opts={'api_key':live_key,'stripe_version':STRIPE_EVIDENCE_VERSION}

    def binding(self,item):
        sub=self.stripe.Subscription.retrieve(item['subscription_id'],**self.opts)
        row=verify_bound_subscription(self.db,self.stripe,self.key,sub)
        if row['user_id']!=str(item['user_id']) or sub.get('customer')!=row['customer_id']:
            fail(409,'Overage account binding differs.')
        return row['customer_id'],sub.get('default_payment_method')

    def verify(self,item,invoice,customer,*,paid=False):
        total=item['amount_cents']; meta=overage_metadata(item)
        details=invoice.get('lines') or {}; lines=details.get('data') or []
        if (type(total) is not int or total<=0 or invoice.get('livemode') is not True or invoice.get('customer')!=customer
            or invoice.get('currency')!='usd' or invoice.get('billing_reason')!='manual' or subscription_invoice_id(invoice)
            or dict(invoice.get('metadata') or {})!=meta or invoice.get('total')!=total or invoice.get('subtotal')!=total
            or details.get('has_more') is not False or len(lines)!=1 or lines[0].get('amount')!=total
            or lines[0].get('currency')!='usd' or dict(lines[0].get('metadata') or {})!=meta
            or invoice.get('total_discount_amounts') or invoice.get('total_tax_amounts') or invoice.get('starting_balance')!=0):
            fail(409,'Standalone overage invoice does not match the finalized cycle.')
        if paid:
            if (invoice.get('status')!='paid' or invoice.get('paid') is not True or invoice.get('paid_out_of_band') is not False
                or invoice.get('amount_paid')!=total or invoice.get('amount_remaining')!=0):
                fail(409,'Standalone overage collection is not confirmed.')
            charge=self.stripe.Charge.retrieve(invoice.get('charge'),**self.opts)
            if (charge.get('invoice')!=invoice.get('id') or charge.get('customer')!=customer or charge.get('livemode') is not True
                or charge.get('status')!='succeeded' or charge.get('paid') is not True or charge.get('captured') is not True
                or charge.get('currency')!='usd' or charge.get('amount_captured')!=total or charge.get('amount_refunded')!=0
                or charge.get('disputed') is not False): fail(409,'Standalone overage charge is not confirmed.')
        return invoice

    def reconcile(self,item, invoice_id=None):
        customer,_=self.binding(item)
        if invoice_id:
            invoices=[self.stripe.Invoice.retrieve(invoice_id,**self.opts)]
        else:
            # Listing is only evidence for a matching invoice; absence is never
            # evidence that an unknown create/payment failed safely.
            result=self.stripe.Invoice.list(customer=customer,limit=100,**self.opts)
            if result.get('has_more'): return False
            invoices=[v for v in result.get('data',[]) if (v.get('metadata') or {}).get('nodemere_prepaid_overage_id')==str(item['id'])]
        if len(invoices)!=1 or invoices[0].get('status')!='paid': return False
        invoice=invoices[0]
        if type(invoice.get('amount_paid')) is int and invoice['amount_paid']==0:
            # Stripe may mark subminimum balance-only invoices paid despite no
            # captured funds. Only acknowledge the already verified/audited
            # reversal of that exact invoice, never credit it as a payment.
            evidence=(item.get('waiver_audit') or {}).get('evidence') or {}
            if (item.get('state')=='waived' and evidence.get('method')=='credited_subminimum'
                and evidence.get('invoice_id')==invoice.get('id') and invoice.get('paid') is True
                and invoice.get('amount_due')==0 and 'charge' in invoice and invoice['charge'] is None
                and 'payment_intent' in invoice and invoice['payment_intent'] is None):
                self.verify(item,invoice,customer)
                return True
            return False
        invoice=self.verify(item,invoice,customer,paid=True)
        result=self.ledger.resolve(item['id'],'paid',invoice['id'])
        if isinstance(result,dict) and result.get('state')=='waiver_conflict':
            logging.error('Prepaid overage waiver conflict: outbox %s requires operator review',item['id'])
            fail(409,'A waived overage was later paid; operator reconciliation required.')
        return True

    def waive_unknown(self, outbox_id, *, operator, reason, principal, worker_quiesced, invoice_id=None, support_case=None, original_balance_transaction=None, reversal_balance_transaction=None):
        # Explicit trusted service invocation only. No Stripe mutations, no
        # automatic reissue, and no assertion of payment on a waived amount.
        if worker_quiesced is not True or not isinstance(principal,str) or not principal.strip() or len(principal)>160:
            fail(422,'Verified operator principal and quiesced worker attestation required.')
        if type(outbox_id) is not int or outbox_id < 1 or not isinstance(operator,str) or not operator.strip() or len(operator)>120 or not isinstance(reason,str) or not reason.strip() or len(reason)>500:
            fail(422,'An authorized operator and waiver reason are required.')
        if (invoice_id is None)==(support_case is None):
            fail(422,'Supply either a void invoice or authoritative Stripe support case.')
        if invoice_id is not None and (not isinstance(invoice_id,str) or not re.fullmatch(r'in_[A-Za-z0-9_]+',invoice_id)):
            fail(422,'Invalid invoice reference.')
        if support_case is not None and (not isinstance(support_case,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{5,119}',support_case)):
            fail(422,'Invalid authoritative Stripe support case.')
        credited=(original_balance_transaction is not None or reversal_balance_transaction is not None)
        if credited and (invoice_id is None or support_case is not None or not all(isinstance(v,str) and re.fullmatch(r'cbtxn_[A-Za-z0-9_]+',v) for v in (original_balance_transaction,reversal_balance_transaction)) or original_balance_transaction==reversal_balance_transaction):
            fail(422,'Both exact credited-balance transaction IDs are required.')
        item=self.ledger.overage(outbox_id)
        if item.get('state') not in {'unknown','waived'}: fail(409,'Only an unknown overage can be waived.')
        customer,_=self.binding(item)
        # Walk every page, not a potentially stale search index. Unknown
        # absence alone is not proof: operator attests a Stripe support case.
        matched=[]; cursor=None; seen=set()
        while True:
            result=self.stripe.Invoice.list(customer=customer,limit=100,**({'starting_after':cursor} if cursor else {}),**self.opts)
            rows=result.get('data')
            if not isinstance(rows,list) or type(result.get('has_more')) is not bool: fail(409,'Invoice evidence incomplete.')
            for row in rows:
                rid=row.get('id')
                if not isinstance(rid,str) or rid in seen or row.get('customer')!=customer or row.get('livemode') is not True:
                    fail(409,'Invoice listing is inconsistent.')
                seen.add(rid)
                if (row.get('metadata') or {}).get('nodemere_prepaid_overage_id')==str(outbox_id): matched.append(rid)
            if result['has_more'] is False: break
            if not rows: fail(409,'Invoice evidence incomplete.')
            cursor=rows[-1]['id']
        evidence={'method':'support_no_invoice' if support_case else 'credited_subminimum' if credited else 'void_invoice','customer_id':customer,
                  'operator':operator.strip(),'reason':reason.strip(),'principal':principal.strip(),'worker_quiesced':True}
        if support_case:
            if matched: fail(409,'A matching invoice exists; reconcile with Stripe before waiver.')
            evidence['support_case']=support_case
        else:
            if matched!=[invoice_id]: fail(409,'Unique matching invoice required.')
            invoice=self.verify(item,self.stripe.Invoice.retrieve(invoice_id,**self.opts),customer)
            if (invoice.get('id')!=invoice_id or type(invoice.get('amount_paid')) is not int or invoice.get('amount_paid')!=0
                or 'payment_intent' not in invoice or invoice['payment_intent'] is not None
                or 'charge' not in invoice or invoice['charge'] is not None):
                fail(409,'Invoice does not establish an unpaid state.')
            if credited:
                amount=item['amount_cents']
                if (type(amount) is not int or not 0<amount<50 or invoice.get('status')!='paid' or invoice.get('paid') is not True
                    or invoice.get('amount_due')!=0 or invoice.get('ending_balance')!=amount):
                    fail(409,'Invoice is not a subminimum balance-only obligation.')
                original=self.stripe.Customer.retrieve_balance_transaction(customer,original_balance_transaction,**self.opts)
                reversal=self.stripe.Customer.retrieve_balance_transaction(customer,reversal_balance_transaction,**self.opts)
                account=self.stripe.Customer.retrieve(customer,**self.opts)
                meta=reversal.get('metadata') or {}
                if (original.get('id')!=original_balance_transaction or original.get('customer')!=customer
                    or original.get('livemode') is not True or original.get('currency')!='usd'
                    or original.get('type')!='invoice_too_small' or original.get('invoice')!=invoice_id
                    or original.get('amount')!=amount or original.get('ending_balance')!=amount
                    or reversal.get('id')!=reversal_balance_transaction or reversal.get('customer')!=customer
                    or reversal.get('livemode') is not True or reversal.get('currency')!='usd'
                    or reversal.get('type')!='adjustment' or reversal.get('amount')!=-amount or reversal.get('ending_balance')!=0
                    or type(original.get('created')) is not int or type(reversal.get('created')) is not int or reversal['created']<original['created']
                    or meta.get('original_balance_transaction')!=original_balance_transaction or meta.get('original_invoice')!=invoice_id
                    or meta.get('outbox_id')!=str(outbox_id) or account.get('id')!=customer or account.get('livemode') is not True
                    or account.get('balance')!=0):
                    fail(409,'Exact customer balance reversal not verified.')
                evidence.update(original_balance_transaction=original_balance_transaction,reversal_balance_transaction=reversal_balance_transaction)
            elif invoice.get('status')!='void' or invoice.get('paid') is not False:
                fail(409,'Invoice does not establish a terminal unpaid state.')
            evidence['invoice_id']=invoice_id
        return self.ledger.waive(outbox_id,evidence)

    def submit(self,item):
        if item.get('state')!='pending': fail(409,'Overage must be pending before a new claim.')
        if type(item.get('amount_cents')) is not int or item['amount_cents']<50:
            fail(409,'Subminimum USD overage must be waived before provider claim.')
        # A verified claim is consumed even when a downstream operation fails.
        # Never automatically retry a create/pay after an unknown result.
        claimed=self.ledger.claim(item['id'])
        if claimed.get('state')!='unknown' or claimed.get('amount_cents')!=item['amount_cents'] or claimed.get('subscription_id')!=item['subscription_id']:
            fail(409,'Overage claim differs from finalized cycle.')
        token=claimed['idempotency_key']; customer,method=self.binding(item); meta=overage_metadata(item)
        if not isinstance(method,str): fail(409,'A confirmed saved payment method is required.')
        pm=self.stripe.PaymentMethod.retrieve(method,**self.opts)
        if pm.get('customer')!=customer or pm.get('type')!='card': fail(409,'Saved payment method is not account-bound.')
        draft=self.stripe.Invoice.create(customer=customer,default_payment_method=method,auto_advance=False,
            collection_method='charge_automatically',pending_invoice_items_behavior='exclude',automatic_tax={'enabled':False},
            metadata=meta,idempotency_key=token+'/invoice',**self.opts)
        if draft.get('status')!='draft' or draft.get('customer')!=customer: fail(409,'Unexpected standalone invoice draft.')
        iid=draft['id']
        self.stripe.InvoiceItem.create(customer=customer,invoice=iid,amount=item['amount_cents'],currency='usd',discountable=False,
            metadata=meta,description='Nodemere monthly call overage',idempotency_key=token+'/item',**self.opts)
        draft=self.verify(item,self.stripe.Invoice.retrieve(iid,**self.opts),customer)
        if draft.get('status')!='draft' or draft.get('amount_due')!=item['amount_cents']: fail(409,'Unexpected standalone invoice amount due.')
        opened=self.verify(item,self.stripe.Invoice.finalize_invoice(iid,auto_advance=False,idempotency_key=token+'/finalize',**self.opts),customer)
        if opened.get('status')!='open' or opened.get('amount_due')!=item['amount_cents']: fail(409,'Unexpected standalone invoice after finalization.')
        self.stripe.Invoice.pay(iid,off_session=True,payment_method=method,idempotency_key=token+'/pay',**self.opts)
        return self.reconcile(item,iid)


def fail(code, detail):
    raise HTTPException(code, detail)


def uuid(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError()
        return value
    except (TypeError, ValueError, AttributeError):
        fail(422, 'Invalid proposal identity.')


def verified_metadata(value):
    if not isinstance(value, dict) or set(value) != META:
        fail(422, 'Invalid proposal identity.')
    return {k: v if k == 'xlead_seller_id' and v == 'admin' else uuid(v) for k,v in value.items()}


def overage_disclosure(plan):
    minutes, cap = OVERAGE_PLANS[plan]
    return {'monthly_minutes': minutes, 'cents_per_excess_minute': 30, 'monthly_cap_cents': cap,
            'reset': 'monthly_anniversary', 'unused_minutes_carry_forward': False, 'round_up': True,
            'billed_separately': True, 'saved_payment_method_authorized': True}


def frozen_quote(value, *, require_order_form=True):
    fields = {'plan','months','subscription_cents','setup_cents','total_cents','renewal_cents','terms_version','terms_url','email'}
    # Historical test-only evidence may be read, never accepted for checkout.
    complete = fields | {'order_form_version','overage'}
    if not isinstance(value, dict) or (set(value) != complete and (require_order_form or set(value) != fields)):
        fail(422, 'Invalid proposal quote.')
    plan, months = value['plan'],value['months']
    if not isinstance(plan,str) or plan not in PRICES or type(months) is not int or months not in DISCOUNTS:
        fail(422, 'Invalid proposal plan or term.')
    amount = PRICES[plan]*months*(100-DISCOUNTS[months])//100
    setup = value['setup_cents']
    if (any(type(value[k]) is not int for k in ('subscription_cents','setup_cents','total_cents','renewal_cents'))
        or setup not in (0,49900) or value['subscription_cents'] != amount or value['renewal_cents'] != amount
        or value['total_cents'] != amount + setup or value['terms_version'] != TERMS or value['terms_url'] != ORIGIN+'/terms'):
        fail(422, 'Proposal pricing or agreement does not match Nodemere.')
    if set(value) == complete:
        expected = overage_disclosure(plan)
        policy = value['overage']
        if (value['order_form_version'] != ORDER_FORM_VERSION or not isinstance(policy, dict) or set(policy) != set(expected)
                or any(type(policy[k]) is not type(v) or policy[k] != v for k,v in expected.items())):
            fail(422, 'Proposal monthly allowance or overage disclosure does not match Nodemere.')
    email = value['email']
    if not isinstance(email,str) or len(email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):
        fail(422, 'A valid proposal recipient is required.')
    return dict(value)


def handoff_token(key, metadata):
    value = hmac.new(key.encode(), ('nodemere-xlead-proposal-v1:'+json.dumps(metadata,sort_keys=True,separators=(',',':'))).encode(),hashlib.sha256).digest()
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def token_hash(token):
    if not isinstance(token,str) or not re.fullmatch('[A-Za-z0-9_-]{43}',token):
        fail(404,'Proposal unavailable.')
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, db): self.db=db
    def call(self, action, **params):
        result=self.db.rpc('nodemere_xlead_proposal_action',{'p_action':action,'p_data':params}).execute().data
        if not isinstance(result,dict): fail(503,'Proposal billing is unavailable.')
        if result.get('error'): fail(int(result.get('status',409)),result['error'])
        return result


class Provider:
    def __init__(self, stripe, key, price_ids, setup_id, *, expected_livemode=True):
        self.stripe, self.key, self.price_ids, self.setup_id=stripe,key,price_ids,setup_id
        # Production routes always use the default live verification. The only
        # test-mode consumer is the isolated read-only sandbox harness.
        if type(expected_livemode) is not bool or (not expected_livemode and not str(key).startswith(('sk_test_','rk_test_'))):
            fail(503,'Invalid Stripe verification mode.')
        self.expected_livemode=expected_livemode
    def validate_price(self, price_id, *, amount, months=None, plan=None):
        if not isinstance(price_id,str) or not price_id.startswith('price_'): fail(503,'Proposal price is not configured.')
        price=self.stripe.Price.retrieve(price_id,api_key=self.key)
        recurring=price.get('recurring') or {}
        if (price.get('active') is not True or price.get('currency')!='usd' or price.get('unit_amount')!=amount
            or price.get('livemode') is not self.expected_livemode or price.get('billing_scheme')!='per_unit'):
            fail(503,'Proposal price does not match the quoted amount.')
        if months:
            product=self.stripe.Product.retrieve(price.get('product'),api_key=self.key)
            if (not recurrence_matches(recurring,months)
                or recurring.get('usage_type')!='licensed' or product.get('active') is not True or product.get('livemode') is not self.expected_livemode
                or str(product.get('name','')).casefold()!=plan.casefold() or not sales_source(price)):
                fail(503,'Proposal price does not match the quoted term or plan.')
        elif recurring: fail(503,'Setup fee must not recur.')
        return price
    def lines(self, quote):
        price=self.validate_price(self.price_ids.get(f"{quote['plan']}:{quote['months']}"),amount=quote['subscription_cents'],months=quote['months'],plan=quote['plan'])
        lines=[{'price':price['id'],'quantity':1}]
        if quote['setup_cents']:
            setup=self.validate_price(self.setup_id,amount=quote['setup_cents'])
            lines.append({'price':setup['id'],'quantity':1})
        return lines
    def customer(self, user_id, email, existing):
        if existing:
            c=self.stripe.Customer.retrieve(existing,api_key=self.key)
        else:
            if not self.expected_livemode: fail(503,'Sandbox verification is read-only.')
            c=self.stripe.Customer.create(email=email,metadata={'supabase_user_id':user_id},api_key=self.key,
                idempotency_key='xlead/customer/'+user_id)
        if (c.get('deleted') or c.get('livemode') is not self.expected_livemode or (c.get('metadata') or {}).get('supabase_user_id')!=user_id):
            fail(409,'Existing billing customer requires account review.')
        return c['id']
    def create(self, row, customer, lines):
        if not self.expected_livemode:
            fail(503,'Sandbox verification is read-only.')
        quote, meta=row['quote'],{**row['metadata'],'supabase_user_id':row['user_id']}
        subscriptions=self.stripe.Subscription.list(customer=customer,status='all',limit=100,api_key=self.key)
        if subscriptions.get('has_more') or any(s.get('status') not in {'canceled','incomplete_expired'} for s in subscriptions.get('data',[])):
            fail(409,'An existing subscription requires account review.')
        sessions=self.stripe.checkout.Session.list(customer=customer,status='open',limit=100,api_key=self.key)
        if sessions.get('has_more') or any((s.get('metadata') or {}).get('xlead_attempt_id') != row['attempt'] for s in sessions.get('data',[])):
            fail(409,'An existing checkout must finish or expire first.')
        # If a previous request timed out after Stripe created the session,
        # replay the same idempotency key and exact immutable parameters.
        return self.stripe.checkout.Session.create(customer=customer,managed_payments={'enabled':False},line_items=lines,
            mode='subscription',payment_method_types=['card'],allow_promotion_codes=False,automatic_tax={'enabled':False},metadata=meta,
            subscription_data={'metadata':meta},expires_at=row['expires_at'],
            success_url=ORIGIN+'/dashboard?session_id={CHECKOUT_SESSION_ID}',cancel_url=ORIGIN+'/sales-proposal',
            api_key=self.key,idempotency_key='xlead/checkout/'+row['attempt'])
    def retrieve(self, session_id):
        return self.stripe.checkout.Session.retrieve(session_id,api_key=self.key)
    def verify(self, row, session):
        quote=row['quote']
        metadata={**row['metadata'],'supabase_user_id':row['user_id']}
        if (session.get('id')!=row['checkout_id'] or session.get('customer')!=row['customer_id'] or session.get('livemode') is not self.expected_livemode
            or session.get('mode')!='subscription' or session.get('currency')!='usd' or dict(session.get('metadata') or {})!=metadata
            or session.get('amount_total')!=quote['total_cents'] or session.get('amount_subtotal')!=quote['total_cents']
            or any((session.get('total_details') or {}).get(k,0)!=0 for k in ('amount_discount','amount_tax','amount_shipping'))):
            fail(409,'Stripe checkout does not match the account-bound proposal.')
        lines=self.stripe.checkout.Session.list_line_items(row['checkout_id'],limit=100,api_key=self.key)
        expected={row['price_id']:(quote['subscription_cents'],quote['months'])}
        if quote['setup_cents']: expected[row['setup_price_id']]=(quote['setup_cents'],None)
        if lines.get('has_more') or len(lines.get('data',[]))!=len(expected): fail(409,'Stripe line items do not match the proposal.')
        for line in lines['data']:
            price=line.get('price') or {}
            recurring=price.get('recurring') or {}
            if price.get('id') not in expected: fail(409,'Stripe line items do not match the proposal.')
            amount,months=expected.pop(price['id'])
            if (line.get('quantity')!=1 or line.get('amount_total')!=amount or price.get('unit_amount')!=amount or price.get('currency')!='usd' or price.get('livemode') is not self.expected_livemode
                or (months and (not recurrence_matches(recurring,months) or not sales_source(price))) or (not months and recurring)):
                fail(409,'Stripe line items do not match the proposal.')
        if session.get('subscription'):
            subscription=self.stripe.Subscription.retrieve(session['subscription'],api_key=self.key)
            items=(subscription.get('items') or {}).get('data') or []
            if (subscription.get('customer')!=row['customer_id'] or subscription.get('livemode') is not self.expected_livemode or dict(subscription.get('metadata') or {})!=metadata or len(items)!=1
                or items[0].get('quantity')!=1 or (items[0].get('price') or {}).get('id')!=row['price_id']):
                fail(409,'Stripe subscription does not match the account-bound proposal.')
        return session


def verify_paid_checkout(db, stripe, live_key, session, *, expected_livemode=True):
    """Used by the signature-verified Stripe webhook even if new sales are paused."""
    meta=session.get('metadata') or {}
    metadata=verified_metadata({k:meta.get(k) for k in META})
    if session.get('payment_status')!='paid' or session.get('status')!='complete':
        fail(409,'Proposal payment is not completed.')
    row=Store(db).call('verify',attempt=metadata['xlead_attempt_id'],metadata=metadata,checkout_id=session['id'])
    frozen_quote(row['quote'],require_order_form=expected_livemode)
    provider=Provider(stripe,live_key,{},None,expected_livemode=expected_livemode)
    current=provider.verify(row,provider.retrieve(session['id']))
    if current.get('payment_status')!='paid' or current.get('status')!='complete' or not current.get('subscription'):
        fail(409,'Proposal payment is not completed.')
    return row


def verify_bound_subscription(db, stripe, live_key, subscription, *, expected_livemode=True):
    meta=subscription.get('metadata') or {}
    metadata=verified_metadata({k:meta.get(k) for k in META})
    row=Store(db).call('bound_subscription',attempt=metadata['xlead_attempt_id'],metadata=metadata)
    frozen_quote(row['quote'],require_order_form=expected_livemode)
    provider=Provider(stripe,live_key,{},None,expected_livemode=expected_livemode)
    checkout=provider.verify(row,provider.retrieve(row['checkout_id']))
    if checkout.get('subscription')!=subscription.get('id') or checkout.get('payment_status')!='paid' or checkout.get('status')!='complete':
        fail(409,'Proposal subscription has no completed account-bound payment.')
    return row


class Bridge:
    def __init__(self, store, provider, *, key, return_origin, clock=time.time):
        self.store,self.provider,self.key,self.return_origin,self.clock=store,provider,key,return_origin,clock
    def service(self, payload, authorization, idempotency):
        if not isinstance(authorization,str) or not hmac.compare_digest(authorization.encode(),('Bearer '+self.key).encode()):
            fail(401,'Invalid proposal authorization.')
        if not isinstance(payload,dict): fail(422,'Invalid proposal request.')
        metadata=verified_metadata(payload.get('metadata'))
        attempt=metadata['xlead_attempt_id']
        if payload.get('action')=='prepare':
            if idempotency!='xlead-checkout/'+attempt: fail(422,'Invalid checkout attempt.')
            quote=frozen_quote(payload.get('quote'))
            expiry=payload.get('expires_at')
            now=int(self.clock())
            if type(expiry) is not int or not 1860 <= expiry-now <=3600: fail(409,'Proposal checkout has expired.')
            url=payload.get('return_url')
            if not isinstance(url,str): fail(422,'Invalid proposal return address.')
            parsed=urlsplit(url)
            if (f'{parsed.scheme}://{parsed.netloc}'!=self.return_origin or parsed.path!='/proposal' or parsed.query
                or not re.fullmatch('[A-Za-z0-9_-]{43}',parsed.fragment)):
                fail(422,'Invalid proposal return address.')
            token=handoff_token(self.key,metadata)
            self.store.call('prepare',attempt=attempt,metadata=metadata,quote=quote,expires_at=expiry,token_hash=token_hash(token))
            return {'state':'account_required','attempt':attempt,'expires_at':expiry,'metadata':metadata,'url':ORIGIN+'/sales-proposal#'+token}
        if payload.get('action')=='verify':
            checkout_id=payload.get('checkout_id')
            prefix='cs_live_' if self.provider.expected_livemode else 'cs_test_'
            if payload.get('attempt')!=attempt or not isinstance(checkout_id,str) or not checkout_id.startswith(prefix) or idempotency!='xlead-checkout-verify/'+checkout_id:
                fail(422,'Invalid checkout verification.')
            row=self.store.call('verify',attempt=attempt,metadata=metadata,checkout_id=checkout_id)
            frozen_quote(row['quote'],require_order_form=self.provider.expected_livemode)
            session=self.provider.verify(row,self.provider.retrieve(checkout_id))
            return {'attempt':attempt,'checkout_id':checkout_id,'metadata':metadata,'account_bound':True,'livemode':self.provider.expected_livemode,
                    'customer':session['customer'],'subscription':session.get('subscription'),'supabase_user_id':row['user_id']}
        fail(422,'Invalid proposal action.')
    def checkout(self, token, user_id):
        row=self.store.call('bind',token_hash=token_hash(token),user_id=uuid(user_id))
        # A legacy prepared link cannot create or reopen a payable session
        # without the explicit accepted order-form disclosure.
        frozen_quote(row['quote'])
        if row.get('checkout_id'):
            session=self.provider.verify(row,self.provider.retrieve(row['checkout_id']))
            if session.get('status')!='open' or not isinstance(session.get('url'),str) or not session['url'].startswith('https://checkout.stripe.com/'):
                fail(409,'This checkout is no longer available.')
            return {'url':session['url']}
        if row['expires_at']-int(self.clock())<1800: fail(409,'This proposal checkout expired; ask for a new link.')
        lines=self.provider.lines(row['quote'])
        customer=self.provider.customer(user_id,row['quote']['email'],row.get('customer_id'))
        row=self.store.call('customer',attempt=row['attempt'],user_id=user_id,customer_id=customer,price_id=lines[0]['price'],
                            setup_price_id=lines[1]['price'] if len(lines)>1 else None)
        session=self.provider.create(row,customer,lines)
        row=self.store.call('checkout',attempt=row['attempt'],user_id=user_id,checkout_id=session['id'])
        self.provider.verify(row,session)
        url=session.get('url')
        if not isinstance(url,str) or not url.startswith('https://checkout.stripe.com/'): fail(502,'Stripe checkout address was not verified.')
        return {'url':url}


def build_router(db, stripe, user_dependency, tenant_getter, live_key, simulated_mode):
    router=APIRouter()
    def service():
        key=os.getenv('XLEAD_NODEMERE_CHECKOUT_KEY','')
        origin=os.getenv('XLEAD_PROPOSAL_RETURN_ORIGIN','')
        if (not MONTHLY_PREPAID_ALLOWANCES_SUPPORTED or not PREPAID_PROVIDER_STAGING_VERIFIED
            or os.getenv('NODEMERE_PREPAID_LEDGER_ENABLED')!='1' or os.getenv('NODEMERE_PREPAID_OVERAGE_TERMS_VERIFIED')!='1'
            or os.getenv('NODEMERE_XLEAD_CHECKOUT_ENABLED')!='1' or os.getenv('NODEMERE_XLEAD_LEASES_ENABLED')!='1'
            or os.getenv('NODEMERE_XLEAD_ENTITLEMENTS_VERIFIED')!='1' or simulated_mode() or len(key)<32 or not key.isprintable()
            or not origin.startswith('https://') or not str(live_key or '').startswith('sk_live_')):
            fail(503,'Proposal billing is not enabled.')
        try: price_ids=json.loads(os.getenv('NODEMERE_XLEAD_RECURRING_PRICE_IDS','{}'))
        except ValueError: fail(503,'Proposal price configuration is invalid.')
        if not isinstance(price_ids,dict): fail(503,'Proposal price configuration is invalid.')
        return Bridge(Store(db),Provider(stripe,live_key,price_ids,os.getenv('NODEMERE_XLEAD_SETUP_PRICE_ID')),key=key,return_origin=origin)
    @router.post('/api/xlead/proposals/bridge')
    def bridge(payload:dict, authorization:str=Header(default=''), idempotency_key:str=Header(default='')):
        try: return service().service(payload,authorization,idempotency_key)
        except HTTPException: raise
        except Exception: fail(503,'Proposal billing could not be confirmed.')
    @router.post('/api/xlead/proposals/checkout')
    def checkout(payload:dict, user=Depends(user_dependency)):
        tenant=tenant_getter()
        if not tenant or tenant.is_demo or tenant.role!='OWNER' or tenant.owner_id!=str(user.id): fail(403,'A verified business owner account is required.')
        try: return service().checkout(payload.get('token'),str(user.id))
        except HTTPException: raise
        except Exception: fail(503,'Proposal checkout could not be confirmed; retry the same link.')
    return router
