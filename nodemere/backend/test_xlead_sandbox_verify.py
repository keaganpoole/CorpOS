from types import SimpleNamespace as NS
import pytest
from fastapi import HTTPException
from backend.xlead_sales_bridge import Provider
from backend.xlead_sandbox_verify import SandboxReader, SyntheticBindingDB, EXPECTED_ACCOUNT


def test_sandbox_reader_has_no_provider_write_methods_and_checks_account(monkeypatch):
    monkeypatch.setattr(SandboxReader,'_get',lambda self,path,*a,**kw:{'id':EXPECTED_ACCOUNT})
    reader=SandboxReader('sk_test_fixture')
    assert not hasattr(reader.Customer,'create')
    assert not hasattr(reader.checkout.Session,'create')
    assert not hasattr(reader.Invoice,'pay')
    with pytest.raises(ValueError): reader.checkout.Session.retrieve('cs_live_fixture',api_key='sk_test_fixture')
    with pytest.raises(ValueError): reader.Price.retrieve('price_fixture',api_key='sk_live_fixture')
    with pytest.raises(ValueError): SandboxReader('sk_live_fixture')
    monkeypatch.setattr(SandboxReader,'_get',lambda self,path,*a,**kw:{'id':'acct_other'})
    with pytest.raises(ValueError): SandboxReader('sk_test_fixture')


def test_sandbox_provider_cannot_create_even_with_write_capable_dependency():
    def unexpected(*a,**kw): pytest.fail('sandbox mutation attempted')
    stripe=NS(Customer=NS(create=unexpected),checkout=NS(Session=NS(create=unexpected)))
    with pytest.raises(HTTPException): Provider(stripe,'sk_live_fixture',{},None,expected_livemode=False)
    provider=Provider(stripe,'sk_test_fixture',{},None,expected_livemode=False)
    with pytest.raises(HTTPException): provider.customer('user','buyer@example.test',None)
    with pytest.raises(HTTPException): provider.create({},'cus_fixture',[])


def test_synthetic_binding_fixture_has_no_mutation_route():
    row={'attempt':'attempt','metadata':{'xlead_attempt_id':'attempt'},'checkout_id':'cs_test_fixture'}
    fixture=SyntheticBindingDB(row)
    data={'attempt':'attempt','metadata':row['metadata'],'checkout_id':row['checkout_id']}
    assert fixture.rpc('nodemere_xlead_proposal_action',{'p_action':'verify','p_data':data}).execute().data==row
    for action in ('prepare','bind','customer','checkout'):
        with pytest.raises(ValueError): fixture.rpc('nodemere_xlead_proposal_action',{'p_action':action,'p_data':data})
    with pytest.raises(ValueError): fixture.rpc('nodemere_xlead_proposal_action',{'p_action':'verify','p_data':{**data,'checkout_id':'cs_test_other'}})


def test_sandbox_validation_rejects_live_price_objects():
    price=dict(active=True,livemode=True,currency='usd',unit_amount=49900,billing_scheme='per_unit',recurring=None,id='price_fixture')
    provider=Provider(NS(Price=NS(retrieve=lambda *a,**kw:price)),'sk_test_fixture',{},None,expected_livemode=False)
    with pytest.raises(HTTPException): provider.validate_price('price_fixture',amount=49900)
