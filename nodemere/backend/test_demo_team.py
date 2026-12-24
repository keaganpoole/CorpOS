"""Offline route checks; all Auth operations use synthetic doubles."""
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from .authorization import Tenant, tenant_scope
from .demo import payment_permission, guard_route
from .demo_team import build_router, digest, LEGAL_VERSION

OWNER, REP, INVITE = (str(uuid4()) for _ in range(3))
TOKEN = 'a'*43
EMAIL = 'rep@example.org'


def fixture():
    store = MagicMock()
    store.table.return_value.select.return_value.limit.return_value.execute.return_value.data=[{'owner_id':OWNER}]
    def rpc(name, params):
        assert name=='nodemere_demo_team'
        operation=params['operation']
        if operation=='preview':
            assert params['token_digest']==digest(TOKEN)
            result={'id':INVITE,'email':EMAIL,'business_id':7}
        elif operation=='join':
            assert params['actor']==REP
            assert 'password' not in params['input']
            result={'joined':True}
        elif operation=='list':result={'reps':[],'invites':[]}
        else:result={'id':REP}
        return SimpleNamespace(execute=lambda:SimpleNamespace(data=result))
    store.rpc.side_effect=rpc
    store.auth.admin.create_user.return_value=SimpleNamespace(user=SimpleNamespace(id=REP))
    app=FastAPI()
    app.include_router(build_router(store))
    return store,TestClient(app)


def data():
    return {'token':TOKEN,'email':EMAIL,'name':'Demo Rep','password':'Fixture-Password-123',
            'legal_version':LEGAL_VERSION,'terms_accepted':True}


def test_owner_only_and_demo_administrator_not_a_rep():
    store,client=fixture()
    with tenant_scope(Tenant(OWNER,2,OWNER)):
        assert client.get('/api/demo/team').status_code==200
    with tenant_scope(Tenant(OWNER,7,REP,is_demo=True)):
        assert client.get('/api/demo/team').status_code==200
    with tenant_scope(Tenant(REP,7,REP,is_demo=True)):
        assert client.get('/api/demo/team').status_code==403
        assert client.post(f'/api/demo/team/reps/{REP}/password',json={'password':'Fixture-Password-123'}).status_code==403
    store.auth.admin.update_user_by_id.assert_not_called()


def test_join_confirmed_email_without_provider_email_or_existing_user_update():
    store,client=fixture()
    assert client.post('/api/demo/team/join',json={**data(),'email':'bad@example.org'}).status_code==422
    assert client.post('/api/demo/team/join',json={**data(),'terms_accepted':False}).status_code==422
    store.auth.admin.create_user.assert_not_called()
    assert client.post('/api/demo/team/join',json=data()).json()=={'joined':True}
    payload=store.auth.admin.create_user.call_args.args[0]
    assert payload['email']==EMAIL and payload['email_confirm'] is True
    assert payload['app_metadata']['nodemere_demo_rep']=={'invite_id':INVITE,'business_id':7}
    store.auth.admin.update_user_by_id.assert_not_called()
    store.auth.admin.create_user.side_effect=RuntimeError('existing email')
    assert client.post('/api/demo/team/join',json=data()).status_code==409
    store.auth.admin.update_user_by_id.assert_not_called()


def test_demo_payment_permissions_are_exact_and_normal_permissions_unchanged():
    demo=Tenant(REP,7,OWNER,role='MANAGER',is_demo=True)
    ordinary=Tenant(REP,2,OWNER,role='MANAGER')
    assert payment_permission(demo,'/api/sonar/create-payment','POST')=='operations.manage'
    assert payment_permission(demo,'/api/sonar/billing/usage','GET')=='operations.read'
    assert payment_permission(ordinary,'/api/sonar/create-payment','POST') is None
    assert payment_permission(demo,'/api/sonar/payments/test-mode','POST') is None
    assert payment_permission(demo,'/api/sonar/billing/portal','POST') is None
    assert payment_permission(demo,'/api/sonar/payment-unrelated','POST') is None


def test_rep_restrictions_preserve_owner_and_presentation_actions():
    from fastapi import HTTPException
    import pytest

    rep = Tenant(REP, 7, OWNER, role='MANAGER', is_demo=True)
    ordinary = Tenant(REP, 2, OWNER, role='MANAGER')
    owner = Tenant(OWNER, 7, OWNER, is_demo=True)
    restricted = [
        ('POST', '/api/sonar/bugs'),
        ('POST', '/api/sonar/receptionists/created/123/archive'),
        ('GET', '/api/demo/reports/123/pdf'),
        ('GET', '/api/sonar/people/export'),
        ('POST', '/api/cron'),
    ]
    for method, path in restricted:
        with pytest.raises(HTTPException) as error:
            guard_route(rep, path, method)
        assert error.value.status_code == 403
        guard_route(ordinary, path, method)
        guard_route(owner, path, method)

    for method, path in [
        ('DELETE', '/api/agents/123'),
        ('POST', '/api/sonar/receptionists/created/123/archive'),
    ]:
        guard_route(rep, path, method)
        guard_route(ordinary, path, method)
        guard_route(owner, path, method)

    for method, path in [
        ('POST', '/api/sonar/receptionists/hire'),
        ('POST', '/api/sonar/studio/voice-design'),
        ('POST', '/api/agents/123/call-types'),
        ('PATCH', '/api/agents/123'),
        ('POST', '/api/sonar/people'),
        ('POST', '/api/sonar/appointments'),
        ('POST', '/api/sonar/create-payment'),
        ('POST', '/api/demo/control'),
    ]:
        guard_route(rep, path, method)
