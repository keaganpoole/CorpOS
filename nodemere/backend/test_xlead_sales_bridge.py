from types import SimpleNamespace as NS
from uuid import uuid4
import pytest
from fastapi import HTTPException, FastAPI
from fastapi.testclient import TestClient
from backend.xlead_sales_bridge import Bridge, Provider, frozen_quote, build_router, MONTHLY_PREPAID_ALLOWANCES_SUPPORTED, PREPAID_PROVIDER_STAGING_VERIFIED, overage_disclosure, ORDER_FORM_VERSION
NOW=2000000000
USER=str(uuid4())
META={f'xlead_{name}_id':str(uuid4()) for name in ('attempt','proposal','seller','lead')}
KEY='a'*48
ORIGIN='https://xlead-crm.onrender.com'

def quote(plan,months,setup):
    amount={'Essentials':20000,'Pro':60000,'Ultra':110000}[plan]*months*(100-{3:0,6:5,12:10}[months])//100
    return dict(plan=plan,months=months,subscription_cents=amount,renewal_cents=amount,setup_cents=setup,total_cents=amount+setup,email='buyer@example.test',terms_version='2026-10-28',terms_url='https://nodemere.ai/terms',order_form_version=ORDER_FORM_VERSION,overage=overage_disclosure(plan))

class FakeStore:
    def __init__(self): self.row={}
    def call(self,action,**data):
        if action=='prepare':
            assert not self.row or all(self.row[k]==v for k,v in data.items())
            self.row=dict(data)
        elif action=='bind':
            if data['user_id']!=USER or data['token_hash']!=self.row['token_hash']: raise HTTPException(404)
            self.row['user_id']=USER
        elif action in ('customer','checkout'): self.row.update(data)
        elif action=='verify': assert all(self.row[k]==v for k,v in data.items())
        return self.row.copy()

class FakeStripe:
    def __init__(self,q):
        self.q=q; self.calls=[]; self.session=None; self.subscription=None
        self.prices={'price_term':dict(id='price_term',active=True,currency='usd',unit_amount=q['subscription_cents'],livemode=True,billing_scheme='per_unit',recurring={'interval':'month','interval_count':q['months'],'usage_type':'licensed'},product='prod_plan',metadata={'source':'sales'}),
                     'price_setup':dict(id='price_setup',active=True,currency='usd',unit_amount=49900,livemode=True,billing_scheme='per_unit',recurring=None)}
        self.Price=NS(retrieve=lambda key,**kw:self.prices[key])
        self.Product=NS(retrieve=lambda *a,**kw:dict(active=True,name=q['plan'],livemode=True))
        self.Customer=NS(create=self.customer,retrieve=lambda *a,**kw:self.customer(metadata={'supabase_user_id':USER}))
        self.Subscription=NS(list=lambda **kw:{'data':[]},retrieve=lambda *a,**kw:self.subscription)
        self.checkout=NS(Session=NS(list=lambda **kw:{'data':[]},create=self.create,retrieve=lambda *a,**kw:self.session,list_line_items=self.lines))
    def customer(self,**kw):
        self.calls.append(('customer',kw)); return dict(id='cus_test',livemode=True,metadata=kw['metadata'])
    def create(self,**kw):
        self.calls.append(('checkout',kw)); self.line_ids=[line['price'] for line in kw['line_items']]
        self.session=dict(id='cs_live_test',customer='cus_test',metadata=kw['metadata'],livemode=True,mode='subscription',currency='usd',amount_subtotal=self.q['total_cents'],amount_total=self.q['total_cents'],subscription=None,status='open',url='https://checkout.stripe.com/c/test')
        return self.session
    def lines(self,*a,**kw): return {'data':[dict(quantity=1,price=self.prices[id],amount_total=self.prices[id]['unit_amount']) for id in self.line_ids]}

def sample(q):
    stripe=FakeStripe(q); store=FakeStore()
    bridge=Bridge(store,Provider(stripe,'sk_live_fixture',{f"{q['plan']}:{q['months']}":'price_term'},'price_setup'),key=KEY,return_origin=ORIGIN,clock=lambda:NOW)
    body=dict(action='prepare',quote=q,metadata=META,return_url=ORIGIN+'/proposal#'+'x'*43,expires_at=NOW+3500)
    return stripe,store,bridge,body

@pytest.mark.parametrize('plan',['Essentials','Pro','Ultra'])
@pytest.mark.parametrize('months,annual',[(3,False),(6,False),(12,False),(12,True)])
@pytest.mark.parametrize('setup',[0,49900])
def test_quote_checkout_exact_account_and_seller(plan,months,annual,setup):
    q=quote(plan,months,setup); stripe,store,bridge,body=sample(q)
    if annual:
        stripe.prices['price_term']['recurring'].update(interval='year',interval_count=1)
        stripe.prices['price_term']['metadata']['source']='Sales'
    key='xlead-checkout/'+META['xlead_attempt_id']
    with pytest.raises(HTTPException) as exc: bridge.service(body,'Bearer wrong',key)
    assert exc.value.status_code==401
    result=bridge.service(body,'Bearer '+KEY,key)
    assert result==bridge.service(body,'Bearer '+KEY,key)
    token=result['url'].split('#')[1]
    assert not stripe.calls
    with pytest.raises(HTTPException): bridge.checkout(token,str(uuid4()))
    assert not stripe.calls
    assert bridge.checkout(token,USER)['url'].startswith('https://checkout.stripe.com/')
    req=[data for action,data in stripe.calls if action=='checkout'][0]
    assert req['line_items']==[{'price':'price_term','quantity':1}]+([{'price':'price_setup','quantity':1}] if setup else [])
    assert req['metadata']==req['subscription_data']['metadata']=={**META,'supabase_user_id':USER}
    assert req['allow_promotion_codes'] is False and req['automatic_tax']['enabled'] is False and req['managed_payments']=={'enabled':False}
    assert req['payment_method_types']==['card'] and req['expires_at']==NOW+3500
    assert bridge.checkout(token,USER)['url']==stripe.session['url']
    assert len([a for a,_ in stripe.calls if a=='checkout'])==1
    stripe.session.update(subscription='sub_test',status='complete',payment_status='paid')
    stripe.subscription=dict(id='sub_test',customer='cus_test',livemode=True,metadata={**META,'supabase_user_id':USER},items={'data':[{'quantity':1,'price':stripe.prices['price_term']}]})
    verify=dict(action='verify',metadata=META,attempt=META['xlead_attempt_id'],checkout_id='cs_live_test')
    assert bridge.service(verify,'Bearer '+KEY,'xlead-checkout-verify/cs_live_test')['supabase_user_id']==USER
    stripe.session['amount_total']-=1
    with pytest.raises(HTTPException): bridge.service(verify,'Bearer '+KEY,'xlead-checkout-verify/cs_live_test')

@pytest.mark.parametrize('key,value',[('subscription_cents',1),('renewal_cents',1),('total_cents',1),('setup_cents',2),('months',1),('terms_version','wrong')])
def test_reject_mutated_quote(key,value):
    with pytest.raises(HTTPException): frozen_quote({**quote('Pro',6,49900),key:value})

def test_wrong_provider_price_blocks_all_mutation():
    stripe,store,bridge,body=sample(quote('Pro',6,49900))
    token=bridge.service(body,'Bearer '+KEY,'xlead-checkout/'+META['xlead_attempt_id'])['url'].split('#')[1]
    stripe.prices['price_term']['recurring']['interval_count']=1
    with pytest.raises(HTTPException): bridge.checkout(token,USER)
    assert not stripe.calls

@pytest.mark.parametrize('disabled',[
    None,'NODEMERE_XLEAD_CHECKOUT_ENABLED','NODEMERE_XLEAD_LEASES_ENABLED',
    'NODEMERE_XLEAD_ENTITLEMENTS_VERIFIED','NODEMERE_PREPAID_LEDGER_ENABLED',
    'NODEMERE_PREPAID_OVERAGE_TERMS_VERIFIED','simulated_mode'])
def test_staging_proof_does_not_enable_live_release(monkeypatch,disabled):
    assert MONTHLY_PREPAID_ALLOWANCES_SUPPORTED is True
    assert PREPAID_PROVIDER_STAGING_VERIFIED is True
    for name in ('NODEMERE_XLEAD_CHECKOUT_ENABLED','NODEMERE_XLEAD_LEASES_ENABLED','NODEMERE_XLEAD_ENTITLEMENTS_VERIFIED','NODEMERE_PREPAID_LEDGER_ENABLED','NODEMERE_PREPAID_OVERAGE_TERMS_VERIFIED'):
        monkeypatch.setenv(name,'0' if disabled is None or name==disabled else '1')
    monkeypatch.setenv('XLEAD_NODEMERE_CHECKOUT_KEY',KEY)
    monkeypatch.setenv('XLEAD_PROPOSAL_RETURN_ORIGIN',ORIGIN)
    app=FastAPI(); app.include_router(build_router(None,None,lambda:None,lambda:None,'sk_live_fixture',lambda:disabled=='simulated_mode'))
    r=TestClient(app).post('/api/xlead/proposals/bridge',json={},headers={'Authorization':'Bearer '+KEY})
    assert r.status_code==503 and r.json()['detail']=='Proposal billing is not enabled.'

@pytest.mark.parametrize('months',[3,6,12])
@pytest.mark.parametrize('initial',[True,False])
def test_verified_prepaid_invoice_uses_service_interval_not_invoice_time(monkeypatch,months,initial):
    import backend.xlead_sales_bridge as bridge_module
    q=quote('Pro',months,49900); stripe,store,bridge,body=sample(q)
    if months==12:
        stripe.prices['price_term']['recurring'].update(interval='year',interval_count=1)
        stripe.prices['price_term']['metadata']['source']='Sales'
    token=bridge.service(body,'Bearer '+KEY,'xlead-checkout/'+META['xlead_attempt_id'])['url'].split('#')[1]
    bridge.checkout(token,USER)
    stripe.session.update(subscription='sub_test',status='complete',payment_status='paid')
    stripe.subscription=dict(id='sub_test',customer='cus_test',livemode=True,metadata={**META,'supabase_user_id':USER},items={'data':[{'quantity':1,'price':stripe.prices['price_term']}]})
    amount=q['subscription_cents']+(q['setup_cents'] if initial else 0)
    start=2000000000; end=start+months*30*86400
    items=[dict(type='subscription',quantity=1,amount=q['subscription_cents'],currency='usd',proration=False,price=stripe.prices['price_term'],period={'start':start,'end':end})]
    if initial: items.append(dict(type='invoiceitem',quantity=1,amount=q['setup_cents'],currency='usd',proration=False,price=stripe.prices['price_setup']))
    invoice=dict(id='in_test',livemode=True,status='paid',paid=True,paid_out_of_band=False,currency='usd',billing_reason='subscription_create' if initial else 'subscription_cycle',customer='cus_test',subscription='sub_test',subscription_details={'metadata':{**META,'supabase_user_id':USER}},amount_paid=amount,total=amount,period_start=1,period_end=2,lines={'has_more':False,'data':items},charge='ch_test',status_transitions={'paid_at':start+4})
    charge=dict(invoice='in_test',customer='cus_test',livemode=True,paid=True,captured=True,status='succeeded',currency='usd',amount_captured=amount,amount_refunded=0,disputed=False)
    stripe.Invoice=NS(retrieve=lambda _id,**opts:invoice)
    stripe.Charge=NS(retrieve=lambda _id,**opts:charge)
    monkeypatch.setattr(bridge_module,'Store',lambda db:NS(call=lambda *a,**kw:store.row))
    evidence=bridge_module.verify_subscription_invoice(None,stripe,'sk_live_fixture','in_test')
    assert int(evidence['period_start'].timestamp())==start and int(evidence['period_end'].timestamp())==end
    assert int(evidence['paid_at'].timestamp())==start+4 and evidence['initial']==initial
    charge['amount_refunded']=1
    with pytest.raises(HTTPException): bridge_module.verify_subscription_invoice(None,stripe,'sk_live_fixture','in_test')


@pytest.mark.parametrize('months,interval,count,source,amount_delta',[(3,'year',1,'Sales',0),(6,'year',1,'Sales',0),
    (12,'year',2,'Sales',0),(12,'year',1,'standard',0),(12,'year',1,'Sales',1),(12,'year',True,'Sales',0)])
def test_annual_recurrence_is_not_relaxed_for_wrong_term_source_or_amount(months,interval,count,source,amount_delta):
    stripe,store,bridge,body=sample(quote('Pro',months,0))
    stripe.prices['price_term']['recurring'].update(interval=interval,interval_count=count)
    stripe.prices['price_term']['metadata']['source']=source
    stripe.prices['price_term']['unit_amount']+=amount_delta
    token=bridge.service(body,'Bearer '+KEY,'xlead-checkout/'+META['xlead_attempt_id'])['url'].split('#')[1]
    with pytest.raises(HTTPException): bridge.checkout(token,USER)
    assert not stripe.calls

class FakeOutbox:
    def __init__(self,item): self.item=dict(item); self.claims=0; self.resolutions=[]
    def claim(self,id):
        assert self.item['state']=='pending'; self.claims+=1; self.item['state']='unknown'; return {**self.item,'idempotency_key':'overage/'+str(id)}
    def resolve(self,id,state,provider_id):
        assert self.item['state']=='unknown'; self.item['state']='paid'; self.resolutions.append((id,state,provider_id))

@pytest.mark.parametrize('uncertain',[False,True])
def test_standalone_overage_outbox_never_recharges_unknown(uncertain):
    from backend.xlead_sales_bridge import PrepaidOverageProvider, overage_metadata
    item=dict(id=1,state='pending',subscription_id='sub_test',user_id=USER,business_id=3,cycle_start='2027-01-01T00:00:00+00:00',cycle_end='2027-02-01T00:00:00+00:00',amount_cents=90)
    ledger=FakeOutbox(item); calls=[]
    invoice=dict(id='in_overage',livemode=True,billing_reason='manual',customer='cus_test',metadata=overage_metadata(item),currency='usd',total=90,subtotal=90,amount_due=90,amount_remaining=90,starting_balance=0,status='draft',lines={'has_more':False,'data':[dict(amount=90,currency='usd',metadata=overage_metadata(item))]})
    charge=dict(invoice='in_overage',customer='cus_test',livemode=True,paid=True,captured=True,status='succeeded',currency='usd',amount_captured=90,amount_refunded=0,disputed=False)
    def create(**kw): calls.append(('create',kw)); assert kw['auto_advance'] is False and kw['pending_invoice_items_behavior']=='exclude'; return invoice
    def line(**kw): calls.append(('line',kw)); assert kw['amount']==90 and kw['invoice']=='in_overage' and kw['discountable'] is False
    def finalize(id,**kw): calls.append(('finalize',kw)); assert kw['auto_advance'] is False; invoice['status']='open'; return invoice
    def pay(id,**kw):
        calls.append(('pay',kw)); assert kw['off_session'] is True
        invoice.update(status='paid',paid=True,paid_out_of_band=False,amount_paid=90,amount_remaining=0,charge='ch_overage')
        if uncertain: raise RuntimeError('simulated timeout after Stripe accepted charge')
        return invoice
    stripe=NS(Invoice=NS(create=create,retrieve=lambda *a,**kw:invoice,finalize_invoice=finalize,pay=pay,list=lambda **kw:{'data':[invoice],'has_more':False}),InvoiceItem=NS(create=line),PaymentMethod=NS(retrieve=lambda *a,**kw:dict(customer='cus_test',type='card')),Charge=NS(retrieve=lambda *a,**kw:charge))
    provider=PrepaidOverageProvider(None,stripe,'sk_live_fixture',ledger)
    provider.binding=lambda item: ('cus_test','pm_fixture')
    if uncertain:
        with pytest.raises(RuntimeError): provider.submit(item)
        assert ledger.item['state']=='unknown' and not ledger.resolutions
        with pytest.raises(HTTPException): provider.submit(ledger.item)
        assert provider.reconcile(ledger.item) is True
    else: assert provider.submit(item) is True
    assert ledger.resolutions==[(1,'paid','in_overage')] and ledger.claims==1
    assert [name for name,_ in calls]==['create','line','finalize','pay']
    assert len({data['idempotency_key'] for _,data in calls})==4


@pytest.mark.parametrize('field,bad',[
    ('monthly_minutes',999),('cents_per_excess_minute',31),('monthly_cap_cents',2500),
    ('reset','calendar_month'),('unused_minutes_carry_forward',True),('round_up',1),
    ('billed_separately',False),('saved_payment_method_authorized',False)])
def test_reject_tampered_order_form_policy(field,bad):
    q=quote('Pro',3,49900); q['overage'][field]=bad
    with pytest.raises(HTTPException): frozen_quote(q)


def test_legacy_order_form_cannot_prepare_or_reopen_checkout():
    q=quote('Pro',3,49900)
    legacy={k:v for k,v in q.items() if k not in ('order_form_version','overage')}
    stripe,store,bridge,body=sample(q)
    with pytest.raises(HTTPException):
        bridge.service({**body,'quote':legacy},'Bearer '+KEY,'xlead-checkout/'+META['xlead_attempt_id'])
    token=bridge.service(body,'Bearer '+KEY,'xlead-checkout/'+META['xlead_attempt_id'])['url'].split('#')[1]
    store.row['quote']=legacy
    with pytest.raises(HTTPException):
        bridge.checkout(token,USER)
    assert not stripe.calls
    # Legacy sandbox payment evidence is explicitly read-only, not consent.
    assert frozen_quote(legacy,require_order_form=False)==legacy
    with pytest.raises(HTTPException): frozen_quote({**q,'order_form_version':'old'})

@pytest.mark.parametrize('mode',['void','support'])
def test_operator_waiver_is_verified_read_only(mode):
    from backend.xlead_sales_bridge import PrepaidOverageProvider,overage_metadata
    item=dict(id=1,state='unknown',subscription_id='sub_test',user_id=USER,business_id=3,cycle_start='2027-01-01T00:00:00+00:00',cycle_end='2027-02-01T00:00:00+00:00',amount_cents=90)
    invoice=dict(id='in_overage',livemode=True,billing_reason='manual',customer='cus_test',metadata=overage_metadata(item),currency='usd',total=90,subtotal=90,starting_balance=0,status='void',paid=False,amount_paid=0,charge=None,payment_intent=None,lines={'has_more':False,'data':[dict(amount=90,currency='usd',metadata=overage_metadata(item))]})
    calls=[]
    ledger=NS(overage=lambda i:item,waive=lambda i,e:(calls.append((i,e)) or {'state':'waived'}))
    stripe=NS(Invoice=NS(list=lambda **kw:{'data':[invoice] if mode=='void' else [],'has_more':False},retrieve=lambda i,**kw:invoice))
    p=PrepaidOverageProvider(None,stripe,'sk_live_fixture',ledger);p.binding=lambda i:('cus_test',None)
    kwargs=dict(invoice_id='in_overage') if mode=='void' else dict(support_case='case_123456')
    assert p.waive_unknown(1,principal='fixture-principal',worker_quiesced=True,operator='operator',reason='Confirmed no charge, forgive',**kwargs)['state']=='waived'
    assert len(calls)==1 and calls[0][1]['method']==('void_invoice' if mode=='void' else 'support_no_invoice')
    with pytest.raises(HTTPException): p.waive_unknown(1,principal='fixture-principal',worker_quiesced=True,operator='',reason='x',**kwargs)
    with pytest.raises(HTTPException): p.waive_unknown(1,principal='fixture-principal',worker_quiesced=True,operator='op',reason='x')
    if mode=='void':
        for key,value in [('customer','cus_other'),('status','paid'),('charge','ch_bad'),('payment_intent','pi_bad'),('amount_paid',90)]:
            old=invoice[key];invoice[key]=value
            with pytest.raises(HTTPException): p.waive_unknown(1,principal='fixture-principal',worker_quiesced=True,operator='op',reason='x',**kwargs)
            invoice[key]=old
    else:
        stripe.Invoice.list=lambda **kw:{'data':[invoice],'has_more':False}
        with pytest.raises(HTTPException): p.waive_unknown(1,principal='fixture-principal',worker_quiesced=True,operator='op',reason='x',**kwargs)
    assert len(calls)==1

def test_operator_waiver_late_paid_is_reported_not_silently_consumed():
    from backend.xlead_sales_bridge import PrepaidOverageProvider
    ledger=NS(resolve=lambda *a:{'state':'waiver_conflict'})
    stripe=NS(Invoice=NS(retrieve=lambda *a,**kw:{'id':'in_late','status':'paid'}))
    p=PrepaidOverageProvider(None,stripe,'sk_live_fixture',ledger);p.binding=lambda i:('cus_test',None)
    p.verify=lambda item,invoice,customer,paid:invoice
    with pytest.raises(HTTPException,match='operator reconciliation required'):
        p.reconcile({'id':1,'state':'waived'},'in_late')


@pytest.mark.parametrize('amount',[0,30,49,True,None])
def test_subminimum_overage_never_claims_or_contacts_stripe(amount):
    from backend.xlead_sales_bridge import PrepaidOverageProvider
    # No ledger or provider is installed: a call to either would fail.
    p=PrepaidOverageProvider(None,None,'sk_live_fixture',None)
    with pytest.raises(HTTPException,match='Subminimum USD overage'):
        p.submit({'id':1,'state':'pending','amount_cents':amount})


def test_credited_subminimum_requires_exact_verified_balance_reversal():
    from backend.xlead_sales_bridge import PrepaidOverageProvider,overage_metadata
    item=dict(id=3,state='unknown',subscription_id='sub_test',user_id=USER,business_id=3,cycle_start='2027-01-01T00:00:00+00:00',cycle_end='2027-02-01T00:00:00+00:00',amount_cents=30)
    invoice=dict(id='in_small',livemode=True,billing_reason='manual',customer='cus_test',metadata=overage_metadata(item),currency='usd',total=30,subtotal=30,starting_balance=0,ending_balance=30,status='paid',paid=True,amount_paid=0,amount_due=0,charge=None,payment_intent=None,lines={'has_more':False,'data':[dict(amount=30,currency='usd',metadata=overage_metadata(item))]})
    orig=dict(id='cbtxn_orig',customer='cus_test',livemode=True,currency='usd',type='invoice_too_small',invoice='in_small',amount=30,ending_balance=30,created=100)
    rev=dict(id='cbtxn_rev',customer='cus_test',livemode=True,currency='usd',type='adjustment',amount=-30,ending_balance=0,created=101,metadata=dict(original_balance_transaction='cbtxn_orig',original_invoice='in_small',outbox_id='3'))
    customer=dict(id='cus_test',livemode=True,balance=0)
    entries=[]
    ledger=NS(overage=lambda i:item,waive=lambda i,e:(entries.append(e) or {'state':'waived','waiver_audit':{'evidence':e}}))
    stripe=NS(Invoice=NS(list=lambda **kw:{'data':[invoice],'has_more':False},retrieve=lambda i,**kw:invoice),
              Customer=NS(retrieve=lambda *a,**kw:customer,retrieve_balance_transaction=lambda c,i,**kw:{'cbtxn_orig':orig,'cbtxn_rev':rev}[i]))
    p=PrepaidOverageProvider(None,stripe,'sk_live_fixture',ledger);p.binding=lambda i:('cus_test',None)
    kwargs=dict(operator='op',reason='Forgiven',principal='fixture-principal',worker_quiesced=True,invoice_id='in_small',original_balance_transaction='cbtxn_orig',reversal_balance_transaction='cbtxn_rev')
    assert p.reconcile(item,'in_small') is False
    result=p.waive_unknown(3,**kwargs)
    assert result['state']=='waived' and entries[0]['method']=='credited_subminimum'
    assert p.reconcile({**item,**result},'in_small') is True
    for obj,key,bad in [(invoice,'payment_intent','pi_bad'),(invoice,'charge','ch_bad'),(invoice,'amount_paid',30),
        (orig,'invoice','in_other'),(orig,'type','adjustment'),(rev,'amount',-29),(rev,'created',99),
        (rev,'metadata',{'outbox_id':'4'}),(rev,'customer','cus_other'),(customer,'balance',1)]:
        old=obj[key];obj[key]=bad
        with pytest.raises(HTTPException): p.waive_unknown(3,**kwargs)
        obj[key]=old
    assert len(entries)==1
