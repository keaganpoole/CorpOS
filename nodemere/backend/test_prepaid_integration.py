"""Exercise actual integration functions with no Nodemere configuration or provider access."""
import ast
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Optional
import pytest
from fastapi import HTTPException
from backend.xlead_sales_bridge import subscription_invoice_metadata, subscription_invoice_id

TREE=ast.parse((Path(__file__).parent/'main.py').read_text(encoding='utf-8'))

def integration(*names,**context):
    module=ast.Module(body=[node for node in TREE.body if isinstance(node,ast.FunctionDef) and node.name in names],type_ignores=[])
    env=dict(HTTPException=HTTPException,Optional=Optional,status=NS(HTTP_402_PAYMENT_REQUIRED=402),math=math,os=os,datetime=datetime,timezone=timezone,SUBSCRIPTION_ACCESS_STATUSES={'active'},
             subscription_invoice_metadata=subscription_invoice_metadata,subscription_invoice_id=subscription_invoice_id,**context)
    exec(compile(ast.fix_missing_locations(module),'main.py','exec'),env)
    return env

def test_authoritative_callback_uses_cumulative_conversation_and_never_legacy_tool():
    calls=[]; ledger=NS(has_history=lambda *a,**kw:True,record=lambda *a:(calls.append(a) or {'managed':True}))
    env=integration('record_prepaid_provider_usage','record_legacy_tool_usage',prepaid_ledger_enabled=lambda:True,prepaid_ledger=lambda:ledger,demo=NS(in_demo=lambda:False),increment_business_usage_summary=lambda *a:pytest.fail('legacy aggregate must not update'))
    row=dict(started_at='2027-01-31T23:59:45+00:00',conversation_id='conv_fixture',duration_seconds=30)
    env['record_legacy_tool_usage']('u',1,30)
    assert env['record_prepaid_provider_usage']('u',1,'call_initiation_failure',row) is True
    assert not calls
    assert env['record_prepaid_provider_usage']('u',1,'post_call_transcription',row) is True
    assert env['record_prepaid_provider_usage']('u',1,'post_call_transcription',{**row,'duration_seconds':45}) is True
    assert calls==[('u',1,'elevenlabs:conv_fixture',row['started_at'],30),('u',1,'elevenlabs:conv_fixture',row['started_at'],45)]
    with pytest.raises(HTTPException): env['record_prepaid_provider_usage']('u',1,'post_call_transcription',{**row,'started_at':None})
    ledger.record=lambda *a:(_ for _ in ()).throw(RuntimeError('unavailable'))
    with pytest.raises(HTTPException): env['record_prepaid_provider_usage']('u',1,'post_call_transcription',row)

def test_ordinary_usage_unchanged_when_prepaid_feature_off():
    ordinary=[]
    env=integration('record_prepaid_provider_usage','record_legacy_tool_usage',prepaid_ledger_enabled=lambda:False,increment_business_usage_summary=lambda *a:ordinary.append(a))
    env['record_legacy_tool_usage']('u',1,12)
    assert ordinary==[(1,12)]
    assert env['record_prepaid_provider_usage']('u',1,'post_call_transcription',{}) is False

def test_ordinary_usage_after_prepaid_cancellation_uses_legacy_only_outside_contract():
    ordinary=[]; ledger=NS(has_history=lambda *a,at=None:at is None or at<'2027-02-01')
    env=integration('record_legacy_tool_usage',prepaid_ledger_enabled=lambda:True,prepaid_ledger=lambda:ledger,
                    demo=NS(in_demo=lambda:False),parse_optional_datetime=lambda v:v,increment_business_usage_summary=lambda *a:ordinary.append(a))
    env['record_legacy_tool_usage']('u',1,12,'2027-01-31')
    env['record_legacy_tool_usage']('u',1,12,'2027-02-02')
    assert ordinary==[(1,12)]

def test_prepaid_guard_and_summary_use_monthly_ledger_not_old_aggregate():
    business=dict(id=1,user_id='u',current_cycle_used_seconds=999999,current_cycle_included_seconds=999999)
    plan={'plan':'pro','status':'active','entitlements':dict(included_call_minutes=200,overage_enabled=True,overage_cap_cents=10000,overage_price_per_minute_cents=30,outbound_calling=True)}
    snap=dict(managed=True,included_seconds=60000,used_seconds=12345,overage_seconds=0,estimated_overage_amount_cents=0,overage_cap_cents=10000,overage_price_per_minute_cents=30,billing_blocked=False,period_start='2027-02-01',period_end='2027-03-01')
    env=integration('enforce_call_minutes','get_usage_snapshot',load_business_by_user_id=lambda u:business,require_plan_access=lambda *a:plan,get_user_plan_context=lambda *a:plan,parse_usage_seconds=lambda v:int(v or 0),prepaid_snapshot=lambda *a:snap)
    env['enforce_call_minutes']('u',business,direction='outbound')
    result=env['get_usage_snapshot']('u'); assert result['included_seconds']==60000 and result['used_seconds']==12345 and result['cycle_ends_at']=='2027-03-01'
    snap['billing_blocked']=True
    with pytest.raises(HTTPException) as exc: env['enforce_call_minutes']('u',business)
    assert exc.value.detail['code']=='prepaid_overage_pending'
    assert not env['get_usage_snapshot']('u')['billing_access']
    snap.update(billing_blocked=False,estimated_overage_amount_cents=10000)
    with pytest.raises(HTTPException) as exc: env['enforce_call_minutes']('u',business)
    assert exc.value.detail['code']=='overage_limit_reached'

def test_prepaid_webhook_never_falls_into_legacy_invoice_or_activates_failed_payment():
    calls=[]; ledger=NS(recognize=lambda sub:{'managed':sub=='sub_managed'})
    env=integration('handle_prepaid_stripe_event',prepaid_ledger_enabled=lambda:True,prepaid_ledger=lambda:ledger,supabase_admin=None,stripe=None,STRIPE_LIVE_SECRET_KEY='fixture',PREPAID_PROVIDER_STAGING_VERIFIED=False,apply_verified_prepaid_invoice=lambda id:calls.append(id),verify_xlead_paid_checkout=lambda *a:None)
    def event(kind,obj): return {'type':kind,'livemode':True,'data':{'object':obj}}
    sales={'id':'in_paid','subscription':'sub_managed','subscription_details':{'metadata':{'xlead_attempt_id':'attempt'}}}
    assert env['handle_prepaid_stripe_event'](event('invoice.created',sales)) is True
    assert env['handle_prepaid_stripe_event'](event('invoice.payment_failed',sales)) is True
    assert env['handle_prepaid_stripe_event'](event('invoice.created',{'id':'in_normal','subscription':'sub_normal'})) is False
    assert not calls
    assert env['handle_prepaid_stripe_event'](event('invoice.paid',sales)) is True
    assert env['handle_prepaid_stripe_event'](event('invoice.payment_succeeded',sales)) is True
    assert calls==['in_paid','in_paid'] # DB activation handles event replay.
    assert env['handle_prepaid_stripe_event'](event('invoice.created',{'id':'in_overage','metadata':{'nodemere_prepaid_overage_id':'1'}})) is True
    with pytest.raises(HTTPException): env['handle_prepaid_stripe_event'](event('invoice.paid',{'id':'in_overage','metadata':{'nodemere_prepaid_overage_id':'1'}}))
    assert calls==['in_paid','in_paid']

def test_worker_closes_cycles_without_provider_when_staging_unverified():
    calls=[]; ledger=NS(close=lambda:calls.append('close'),pending=lambda:pytest.fail('No provider while staging unverified'))
    env=integration('run_prepaid_usage_tick',prepaid_ledger=lambda:ledger,PREPAID_PROVIDER_STAGING_VERIFIED=False)
    env['run_prepaid_usage_tick']()
    assert calls==['close']
