"""Explicit sandbox-only account binding + checkout smoke, never imports app/DB config.

Run only when a test Checkout creation is authorized. Every write is constrained
to a freshly generated example.test identity on the approved sandbox account.
The production Provider's live guard is untouched: the isolated fixture invokes
its create implementation with a narrow sandbox transport and verifies using
the actual false-livemode objects. No payment is attempted by this harness.
"""
import base64, hmac, json, re, secrets, sys, time
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urlencode
from urllib.request import Request
from urllib.error import HTTPError
from uuid import uuid4
from fastapi import HTTPException
from .xlead_sandbox_verify import SandboxReader, sandbox_key, EXPECTED_ACCOUNT, verify_fixture
from .xlead_sales_bridge import Bridge, Provider, ORDER_FORM_VERSION, overage_disclosure

PRICE='price_1UsCTfGxEyYa1xEcHc5ERkxZ'
SETUP='price_1UsCUGGxEyYa1xEclSx6fIxW'
ORIGIN='https://xlead-crm.onrender.com'
VERSION='2025-06-30.basil'

def form(value, prefix=''):
    if isinstance(value,dict):
        return [p for k,v in value.items() for p in form(v, f'{prefix}[{k}]' if prefix else k)]
    if isinstance(value,list):
        return [p for i,v in enumerate(value) for p in form(v,f'{prefix}[{i}]')]
    return [(prefix,str(value).lower() if isinstance(value,bool) else str(value))]

class SandboxCheckoutTransport(SandboxReader):
    def __init__(self,key,user,email,metadata):
        super().__init__(key)
        self.user,self.email,self.metadata=user,email,metadata
        self.customer_id=None; self.checkout_id=None; self.writes=0
        self.Subscription.list=lambda **o:self._list('subscriptions',o)
        self.checkout.Session.list=lambda **o:self._list('checkout/sessions',o)
        self.checkout.Session.create=self.create_session
    def _authorize(self,options):
        if not hmac.compare_digest(options.pop('api_key',''),self._key): raise ValueError('Unexpected sandbox key.')
        if self._get('account').get('id')!=EXPECTED_ACCOUNT: raise ValueError('Wrong sandbox account.')
    def _write(self,path,options,prefix):
        self._authorize(options)
        idem=options.pop('idempotency_key')
        req=Request('https://api.stripe.com/v1/'+path,method='POST',
            data=urlencode(form(options)).encode(),headers={'Authorization':'Basic '+base64.b64encode((self._key+':').encode()).decode(),
            'Stripe-Version':VERSION,'Idempotency-Key':idem,'Content-Type':'application/x-www-form-urlencoded'})
        try:
            with self._http.open(req,timeout=30) as response: result=json.load(response)
        except HTTPError as exc:
            # Only error code and parameter; never raw body or secret.
            err=json.load(exc).get('error',{})
            raise RuntimeError(f'Sandbox write HTTP {exc.code}; code={err.get("code")}, param={err.get("param")}') from None
        if result.get('livemode') is not False or not result.get('id','').startswith(prefix): raise ValueError('Unexpected sandbox object.')
        self.writes+=1
        return result
    def create_customer(self):
        if self.customer_id: raise ValueError('Unexpected repeated customer creation.')
        if not re.fullmatch(r'xlead-smoke-[a-f0-9]{32}@example.test',self.email): raise ValueError('Not synthetic email.')
        result=self._write('customers',dict(api_key=self._key,email=self.email,metadata={'supabase_user_id':self.user},
                    idempotency_key='xlead/customer/'+self.user),'cus_')
        self.customer_id=result['id']
        return self.customer_id
    def _list(self,path,options):
        self._authorize(options)
        if options.get('customer')!=self.customer_id or options.get('limit')!=100: raise ValueError('Unexpected list scope.')
        result=self._get(path,options)
        if any(r.get('livemode') is not False for r in result.get('data',[])): raise ValueError('Unexpected live list row.')
        return result
    def create_session(self,**options):
        meta={**self.metadata,'supabase_user_id':self.user}
        if not self.customer_id or options['customer']!=self.customer_id or options['metadata']!=meta: raise ValueError('Wrong synthetic binding.')
        if options['subscription_data']!={'metadata':meta}: raise ValueError('Wrong subscription attribution.')
        if options['line_items']!=[{'price':PRICE,'quantity':1},{'price':SETUP,'quantity':1}]: raise ValueError('Wrong sandbox prices.')
        if options['managed_payments']!={'enabled':False} or options['automatic_tax']!={'enabled':False}: raise ValueError('Wrong checkout configuration.')
        if options['allow_promotion_codes'] is not False or options['payment_method_types']!=['card'] or options['mode']!='subscription': raise ValueError('Wrong checkout type.')
        if options['idempotency_key']!='xlead/checkout/'+self.metadata['xlead_attempt_id']: raise ValueError('Wrong idempotency key.')
        result=self._write('checkout/sessions',options,'cs_test_')
        self.checkout_id=result['id']
        return result

class SyntheticAccountStore:
    """One pre-verified synthetic owner only; no Supabase connection."""
    def __init__(self,user,email):self.user,self.email,self.row=user,email,{}
    def call(self,action,**data):
        if action=='prepare':
            assert not self.row or self.row==data
            self.row=dict(data)
        elif action=='bind':
            if data['user_id']!=self.user or data['token_hash']!=self.row['token_hash'] or self.row['quote']['email']!=self.email:
                raise HTTPException(404,'Synthetic owner mismatch.')
            self.row['user_id']=self.user
        elif action in ('customer','checkout'):
            assert data['attempt']==self.row['attempt'] and data['user_id']==self.user
            self.row.update(data)
        elif action=='verify': assert all(self.row[k]==v for k,v in data.items())
        else: raise ValueError('Unexpected fixture action.')
        return self.row.copy()

class SandboxCheckoutProvider(Provider):
    def customer(self,user_id,email,existing):
        assert (user_id,email)==(self.stripe.user,self.stripe.email)
        # Use actual production customer identity validation on the actual
        # sandbox customer (creation is solely the explicit test transport).
        return super().customer(user_id,email,existing or self.stripe.create_customer())
    def create(self,row,customer,lines):
        # Production method itself builds and sends the exact request. This
        # explicit one-call fixture presents its live-branch sentinel without
        # modifying Provider or the app gate; ONLY test transport can write.
        if not isinstance(self.stripe,SandboxCheckoutTransport) or self.expected_livemode is not False or not self.key.startswith(('sk_test_','rk_test_')): raise ValueError('Wrong sandbox provider.')
        return Provider.create(NS(expected_livemode=True,stripe=self.stripe,key=self.key),row,customer,lines)

def main():
    if not __debug__: raise ValueError('Run without Python optimization; fixture assertions are required.')
    manifest=Path(sys.argv[1]); key=sandbox_key(Path.cwd())
    user=str(uuid4()); email='xlead-smoke-'+uuid4().hex+'@example.test'
    meta={f'xlead_{n}_id':str(uuid4()) for n in ('attempt','proposal','seller','lead')}
    quote=dict(plan='Pro',months=3,subscription_cents=180000,renewal_cents=180000,setup_cents=49900,total_cents=229900,
               email=email,terms_version='2026-10-28',terms_url='https://nodemere.ai/terms',
               order_form_version=ORDER_FORM_VERSION,overage=overage_disclosure('Pro'))
    reader=SandboxCheckoutTransport(key,user,email,meta)
    provider=SandboxCheckoutProvider(reader,key,{'Pro:3':PRICE},SETUP,expected_livemode=False)
    store=SyntheticAccountStore(user,email); bridge_key=secrets.token_urlsafe(48)
    bridge=Bridge(store,provider,key=bridge_key,return_origin=ORIGIN)
    body=dict(action='prepare',quote=quote,metadata=meta,return_url=ORIGIN+'/proposal#'+'x'*43,expires_at=int(time.time())+3500)
    prepared=bridge.service(body,'Bearer '+bridge_key,'xlead-checkout/'+meta['xlead_attempt_id'])
    token=prepared['url'].split('#')[1]
    assert reader.writes==0
    try: bridge.checkout(token,str(uuid4())); raise AssertionError('Wrong owner accepted')
    except HTTPException as exc: assert exc.status_code==404
    assert reader.writes==0
    print('PASS wrong owner rejected before provider writes',flush=True)
    try:
        result=bridge.checkout(token,user)
        assert reader.writes==2
        assert bridge.checkout(token,user)==result and reader.writes==2
        m=dict(quote=quote,metadata=meta,supabase_user_id=user,customer_id=reader.customer_id,checkout_id=reader.checkout_id)
        manifest.write_text(json.dumps(m,indent=2),encoding='utf-8')
        bound=bridge.service(dict(action='verify',metadata=meta,attempt=store.row['attempt'],checkout_id=reader.checkout_id),
                'Bearer '+bridge_key,'xlead-checkout-verify/'+reader.checkout_id)
        assert bound['supabase_user_id']==user and bound['livemode'] is False
        verify_fixture(reader,key,m,{'Pro:3':PRICE},SETUP)
        print('PASS account binding -> actual sandbox Checkout -> replay -> exact verification')
        print('Fixture',manifest)
        print('Checkout ID',reader.checkout_id)
    except Exception:
        print('Synthetic customer ID',reader.customer_id,'Checkout ID',reader.checkout_id,flush=True)
        raise

if __name__=='__main__': main()
