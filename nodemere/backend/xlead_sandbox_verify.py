"""Read-only Stripe sandbox evidence harness. Never imports app config or Supabase.

Run from Nodemere project: python -m backend.xlead_sandbox_verify --env-dir PATH
Optional --manifest synthetic-checkout.json validates one known sandbox session.
The fixture is deliberately NOT an authenticated Nodemere customer/account test.
"""
from __future__ import annotations
import argparse, base64, hmac, json, os, re, sys
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError
from fastapi import HTTPException
from .xlead_sales_bridge import (Provider, Bridge, Store, frozen_quote, verified_metadata,
    verify_paid_checkout, verify_subscription_invoice, recurrence_matches, sales_source, PRICES, DISCOUNTS, STRIPE_EVIDENCE_VERSION)

EXPECTED_ACCOUNT='acct_1U4iIDGxEyYa1xEc'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class SandboxReader:
    """Allowlisted GET-only Stripe client; no writes, no alternate hostname."""
    def __init__(self,key):
        if not isinstance(key,str) or not re.fullmatch(r'(?:sk|rk)_test_[A-Za-z0-9_]+',key):
            raise ValueError('A Stripe sandbox-only key is required.')
        self._key=key; self._http=build_opener(NoRedirect())
        self.Price=NS(retrieve=lambda id,**o:self._id_get('prices',id,'price_',o))
        self.Product=NS(retrieve=lambda id,**o:self._id_get('products',id,'prod_',o))
        self.Customer=NS(retrieve=lambda id,**o:self._id_get('customers',id,'cus_',o))
        self.Subscription=NS(retrieve=lambda id,**o:self._id_get('subscriptions',id,'sub_',o))
        self.Invoice=NS(retrieve=lambda id,**o:self._id_get('invoices',id,'in_',o))
        self.Charge=NS(retrieve=lambda id,**o:self._id_get('charges',id,'ch_',o))
        self.checkout=NS(Session=NS(retrieve=lambda id,**o:self._id_get('checkout/sessions',id,'cs_test_',o),
            list_line_items=lambda id,**o:self._id_get('checkout/sessions',id,'cs_test_',o,suffix='/line_items')))
        account=self._get('account')
        if account.get('id')!=EXPECTED_ACCOUNT: raise ValueError('Stripe sandbox account does not match the expected account.')
    def _get(self,path,query=None,version=STRIPE_EVIDENCE_VERSION):
        if version!=STRIPE_EVIDENCE_VERSION: raise ValueError('Unexpected Stripe API version.')
        url='https://api.stripe.com/v1/'+path+(('?'+urlencode(query)) if query else '')
        req=Request(url,method='GET',headers={'Authorization':'Basic '+base64.b64encode((self._key+':').encode()).decode(),
            'Stripe-Version':version,'Accept':'application/json'})
        try:
            with self._http.open(req,timeout=20) as response: result=json.load(response)
        except HTTPError as exc: raise RuntimeError('Stripe sandbox read failed: HTTP '+str(exc.code)) from None
        if not isinstance(result,dict): raise ValueError('Unexpected Stripe response.')
        if 'livemode' in result and result['livemode'] is not False: raise ValueError('A live Stripe object was rejected.')
        return result
    def _id_get(self,collection,id,prefix,options,suffix=''):
        if not isinstance(id,str) or not re.fullmatch(re.escape(prefix)+r'[A-Za-z0-9_]+',id): raise ValueError('Invalid sandbox object ID.')
        key=options.get('api_key')
        if not isinstance(key,str) or not hmac.compare_digest(key,self._key): raise ValueError('Unexpected credential supplied to sandbox reader.')
        query={'limit':options['limit']} if suffix else None
        result=self._get(collection+'/'+id+suffix,query,options.get('stripe_version',STRIPE_EVIDENCE_VERSION))
        if not suffix and result.get('id')!=id: raise ValueError('Stripe object ID differs.')
        return result
    def prices(self):
        cursor=None; rows=[]
        for _ in range(10):
            query={'active':'true','limit':100}
            if cursor: query['starting_after']=cursor
            page=self._get('prices',query); items=page.get('data') or []
            if any(item.get('livemode') is not False for item in items): raise ValueError('Live price rejected.')
            rows.extend(items)
            if not page.get('has_more'): return rows
            if not items: break
            cursor=items[-1]['id']
        raise ValueError('Price listing incomplete; use explicit approved price IDs.')


def sandbox_key(env_dir=None):
    key=os.getenv('STRIPE_SECRET_TEST_KEY') or os.getenv('STRIPE_TEST_SECRET_KEY')
    if env_dir:
        root=Path(env_dir)
        for path in (root/'.env',root/'backend'/'.env'):
            if path.is_file():
                with path.open(encoding='utf-8-sig') as stream:
                    for line in stream:
                        match=re.match(r'^\s*(?:export\s+)?(?:STRIPE_SECRET_TEST_KEY|STRIPE_TEST_SECRET_KEY)\s*=\s*(.*)$',line)
                        if match: key=match.group(1).strip().strip('"\'')
    if not key or not key.startswith(('sk_test_','rk_test_')): raise ValueError('No sandbox-only key available; no request made.')
    return key


def catalog(reader,key,setup_id=None):
    provider=Provider(reader,key,{},None,expected_livemode=False)
    rows=reader.prices(); products={}; verified={}
    def name(row):
        pid=row.get('product')
        if pid not in products: products[pid]=reader.Product.retrieve(pid,api_key=key)
        return products[pid].get('name','')
    for plan,monthly in PRICES.items():
        for months,discount in DISCOUNTS.items():
            amount=monthly*months*(100-discount)//100
            matches=[r for r in rows if r.get('currency')=='usd' and r.get('unit_amount')==amount and sales_source(r)
                     and recurrence_matches(r.get('recurring') or {},months) and name(r).casefold()==plan.casefold()]
            if len(matches)!=1: raise ValueError(f'{plan} {months}-month price missing or ambiguous ({len(matches)} candidates).')
            price=provider.validate_price(matches[0]['id'],amount=amount,months=months,plan=plan)
            verified[f'{plan}:{months}']=price['id']
            print(f'PASS {plan} {months}m: {amount} cents, {price["recurring"]["interval"]}/{price["recurring"]["interval_count"]}')
    if not setup_id:
        possible=[r for r in rows if r.get('currency')=='usd' and r.get('unit_amount')==49900 and not r.get('recurring')
                  and 'setup' in name(r).casefold()]
        if len(possible)!=1: raise ValueError(f'Setup fee missing or ambiguous ({len(possible)} candidates); pass approved ID.')
        setup_id=possible[0]['id']
    provider.validate_price(setup_id,amount=49900)
    print('PASS one-time setup: 49900 cents')
    return verified,setup_id


class SyntheticBindingDB:
    """No connection methods; exactly one caller-supplied immutable test binding."""
    def __init__(self,row): self._row=dict(row)
    def rpc(self,name,args):
        if name!='nodemere_xlead_proposal_action' or args.get('p_action') not in {'verify','bound_subscription'}:
            raise ValueError('Synthetic binding fixture cannot mutate records.')
        data=args['p_data']
        if data.get('attempt')!=self._row['attempt'] or data.get('metadata')!=self._row['metadata']:
            raise ValueError('Synthetic immutable metadata differs.')
        if args['p_action']=='verify' and data.get('checkout_id')!=self._row['checkout_id']:
            raise ValueError('Synthetic checkout ID differs.')
        return NS(execute=lambda:NS(data=dict(self._row)))


def verify_fixture(reader,key,manifest,catalog_ids,setup_id):
    quote=frozen_quote(manifest['quote'],require_order_form=False); meta=verified_metadata(manifest['metadata'])
    row=dict(attempt=meta['xlead_attempt_id'],metadata=meta,quote=quote,user_id=manifest['supabase_user_id'],
             customer_id=manifest['customer_id'],checkout_id=manifest['checkout_id'],
             price_id=catalog_ids[f'{quote["plan"]}:{quote["months"]}'],setup_price_id=setup_id if quote['setup_cents'] else None)
    db=SyntheticBindingDB(row); provider=Provider(reader,key,catalog_ids,setup_id,expected_livemode=False)
    try:
        if provider.customer(row['user_id'],quote['email'],row['customer_id'])!=row['customer_id']:
            raise ValueError('Synthetic customer account metadata differs.')
        print('PASS actual sandbox customer metadata matches synthetic user')
    except HTTPException as exc:
        if exc.status_code!=409: raise
        # A provider-only Checkout smoke can create a Stripe customer without
        # the real Nodemere prebinding step. Report that gap separately, while
        # still exercising paid provider evidence against the synthetic fixture.
        print('NOT VERIFIED real customer prebinding: sandbox customer lacks the Nodemere user marker.')
    session=provider.retrieve(row['checkout_id'])
    provider.verify(row,session)
    # Verify the account-bound response contract using production code but a fake DB.
    bridge=Bridge(Store(db),provider,key='sandbox-fixture-only-no-shared-secret',return_origin='https://example.test')
    payload={'action':'verify','metadata':meta,'attempt':row['attempt'],'checkout_id':row['checkout_id']}
    bound=bridge.service(payload,'Bearer sandbox-fixture-only-no-shared-secret','xlead-checkout-verify/'+row['checkout_id'])
    if bound.get('livemode') is not False or bound.get('supabase_user_id')!=row['user_id']: raise ValueError('Sandbox bridge response differs.')
    print('PASS actual Stripe session matches synthetic immutable quote, lines, metadata and expected customer ID (synthetic DB binding)')
    if session.get('status')!='complete' or session.get('payment_status')!='paid':
        print('NOT VERIFIED paid invoice/charge: sandbox Checkout is not completed and paid.'); return False
    verify_paid_checkout(db,reader,key,session,expected_livemode=False)
    if not session.get('invoice'): raise ValueError('Completed test checkout missing invoice.')
    evidence=verify_subscription_invoice(db,reader,key,session['invoice'],expected_livemode=False)
    print('PASS actual sandbox paid invoice, captured charge, subscription term and immutable synthetic binding')
    print('NOT VERIFIED real Nodemere account/DB entitlement or rep identity: intentionally isolated synthetic fixture.')
    print('Verified service period:',evidence['period_start'].isoformat(),'to',evidence['period_end'].isoformat())
    return True


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--env-dir'); parser.add_argument('--setup-price-id'); parser.add_argument('--manifest',type=Path)
    args=parser.parse_args()
    try:
        key=sandbox_key(args.env_dir); reader=SandboxReader(key)
        print('PASS verified Stripe sandbox account:',EXPECTED_ACCOUNT)
        ids,setup=catalog(reader,key,args.setup_price_id)
        if args.manifest:
            done=verify_fixture(reader,key,json.loads(args.manifest.read_text()),ids,setup)
            if not done: return 2
        else: print('Catalog verified only; no session, payment or Nodemere account E2E asserted.')
        print('Read-only sandbox checks completed; no Supabase connection, live provider calls or emails.')
        return 0
    except Exception as exc:
        # Fixed operation errors only; never print provider URLs, credentials,
        # checkout URLs, raw webhook/response bodies, or tracebacks.
        status=getattr(exc,'status_code',None)
        if status is not None: print('FAIL validation:',status,getattr(exc,'detail',''))
        elif isinstance(exc,(ValueError,RuntimeError)): print('FAIL sandbox verification:',str(exc))
        else: print('FAIL sandbox verification:',type(exc).__name__)
        return 1

if __name__=='__main__': sys.exit(main())
