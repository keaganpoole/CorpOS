from copy import deepcopy
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch
import pytest
from fastapi import HTTPException
from backend.people_columns import mutate, snapshot


class DB:
    def __init__(self):
        self.lock=RLock(); self.tables={'businesses':[{'id':22,'people_field_config':{}},{'id':26,'people_field_config':{}}], 'people_schema':[], 'people':[]}
    def table(self,name): return Query(self,name)

class Query:
    def __init__(self,db,name): self.db=db; self.name=name; self.filters=[]; self.op='select';self.values=None;self.max=None
    def select(self,*args): return self
    def eq(self,k,v): self.filters.append(lambda r:r.get(k)==v);return self
    def gt(self,k,v): self.filters.append(lambda r:r[k]>v);return self
    def order(self,*args): return self
    def limit(self,n): self.max=n;return self
    def insert(self,x):self.op='insert';self.values=x;return self
    def update(self,x):self.op='update';self.values=x;return self
    def delete(self): self.op='delete';return self
    def execute(self):
        with self.db.lock:
            rows=self.db.tables[self.name]; found=[r for r in rows if all(f(r) for f in self.filters)]; found=found[:self.max]
            if self.op=='insert':
                row=deepcopy(self.values);row['id']=len(rows)+1000;rows.append(row);found=[row]
            elif self.op=='update':
                for r in found:
                    r.update(deepcopy(self.values))
                    if self.name=='people': r['security_revision']+=1
            elif self.op=='delete':
                for r in found:rows.remove(r)
            return SimpleNamespace(data=deepcopy(found))

class Store:
    def __init__(self,db): self.database=db
    def decode(self,table,row,engine):return deepcopy(row)
    def encode(self,table,values,existing,engine):return deepcopy(values)

def test_column_lifecycle_and_delete_all_pages():
    db=DB(); store=Store(db); key='custom_test'; foreign='custom_other'
    db.tables['people']=[{'id':i,'business_id':22,'security_revision':1,'custom_fields':{key:'old',foreign:i}} for i in range(1,522)]
    db.tables['people'].append({'id':999,'business_id':26,'security_revision':1,'custom_fields':{key:'foreign'}})
    def act(action,**kwargs):return mutate(db,store,22,{'business_id':22,'key':key,'action':action,**kwargs})
    act('create',updates={'field_type':'select','label':'Test','position':0,'config':{'options':['old','keep']}})
    assert snapshot(db,22)['fields'][0]['label']=='Test'
    act('config',config={key:{'name':'Test'},'phone':{'name':'Phone'}})
    act('update',updates={'label':'Updated','config':{'options':['new','keep']}})
    assert all(r['custom_fields'][key]=='new' for r in db.tables['people'][:521])
    assert snapshot(db,22)['fields'][0]['label']=='Updated'
    act('order',keys=[key]);result=act('delete')
    assert result['fields']==[] and key not in result['config'] and result['config']['phone']=={'name':'Phone'}
    assert all(r['custom_fields']=={foreign:r['id']} for r in db.tables['people'][:521])
    assert db.tables['people'][-1]['custom_fields']=={key:'foreign'}
    assert act('delete')['fields']==[]


def test_reject_cross_workspace_builtin_and_missing_update():
    db=DB();store=Store(db)
    with pytest.raises(HTTPException) as e: mutate(db,store,22,{'action':'delete','business_id':26,'key':'custom_test'})
    assert e.value.status_code==403
    with pytest.raises(HTTPException) as e: mutate(db,store,22,{'action':'delete','business_id':22,'key':'phone'})
    assert e.value.status_code==400
    with pytest.raises(HTTPException) as e: mutate(db,store,22,{'action':'update','business_id':22,'key':'custom_test','updates':{'label':'test'}})
    assert e.value.status_code==404
