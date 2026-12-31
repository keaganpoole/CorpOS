"""Tenant-bound People column definitions and value maintenance."""
import re
from concurrent.futures import ThreadPoolExecutor
from threading import local
from fastapi import HTTPException

TYPES = {'boolean','text','number','date','select','multi_select','docs'}
KEY = re.compile(r'custom_[A-Za-z0-9_]+\Z')


def validate_key(key):
    if not isinstance(key, str) or not KEY.fullmatch(key) or len(key)>180:
        raise HTTPException(400, 'Only custom People columns can be changed')
    return key


def scrub_values(store, business_id, field_key, transform):
    """Scan every record, decrypt only custom_fields, preserve concurrent edits with CAS.

    The caller has already resolved and authorized this exact tenant. No person
    update event is emitted for schema maintenance.
    """
    from .envelope import Envelope
    raw = store.database
    worker = local()
    def change(row):
        if not hasattr(worker, "engine"): worker.engine = Envelope(raw)
        engine = worker.engine
        for _ in range(3):
            if not row: return 0
            current = store.decode('people', row, engine=engine).get('custom_fields') or {}
            if field_key not in current: return 0
            updated = dict(current)
            transform(updated)
            if updated == current: return 0
            encoded = store.encode('people', {'custom_fields':updated}, existing=row, engine=engine)
            changed = (raw.table('people').update(encoded).eq('id',row['id']).eq('business_id',business_id)
                       .eq('security_revision',row['security_revision']).execute().data or [])
            if len(changed)==1: return 1
            row = next(iter(raw.table('people').select('id,business_id,encryption_record_id,security_revision,custom_fields')
                .eq('business_id',business_id).eq('id',row['id']).limit(1).execute().data or []),None)
        raise HTTPException(409, 'A People record changed during column maintenance. Retry the column action.')

    total, last_id = 0, None
    with ThreadPoolExecutor(max_workers=6) as pool:
        while True:
            query = raw.table('people').select('id,business_id,encryption_record_id,security_revision,custom_fields').eq('business_id',business_id)
            if last_id is not None: query=query.gt('id',last_id)
            page=query.order('id').limit(200).execute().data or []
            if not page: break
            total += sum(pool.map(change,page))
            last_id=page[-1]['id']
            if len(page)<200: break
    return total


def snapshot(db, business_id):
    business=(db.table('businesses').select('id,people_field_config').eq('id',business_id).limit(1).execute().data or [])
    if len(business)!=1: raise HTTPException(404,'Business not found')
    fields=db.table('people_schema').select('*').eq('business_id',business_id).eq('is_active',True).order('position').order('created_at').execute().data or []
    return {'business_id':business_id,'fields':fields,'config':business[0].get('people_field_config') or {}}


def persist_config(db,business_id,config):
    if not isinstance(config,dict): raise HTTPException(400,'Invalid column configuration')
    result=db.table('businesses').update({'people_field_config':config}).eq('id',business_id).execute().data or []
    if len(result)!=1: raise HTTPException(409,'Column configuration was not saved')
    return config


def mutate(db, store, business_id, payload):
    action=payload.get('action')
    if str(payload.get('business_id'))!=str(business_id): raise HTTPException(403,'Business context changed')
    if action=='config':
        return {'config':persist_config(db,business_id,payload.get('config'))}
    if action=='order':
        ids=payload.get('keys')
        if not isinstance(ids,list) or any(not isinstance(key,str) for key in ids) or len(set(ids))!=len(ids): raise HTTPException(400,'Invalid column order')
        known={row['field_key'] for row in snapshot(db,business_id)['fields']}
        if any(validate_key(key) not in known for key in ids): raise HTTPException(409,'Column list changed; refresh')
        for position,key in enumerate(ids):
            if len(db.table('people_schema').update({'position':position}).eq('business_id',business_id).eq('field_key',key).execute().data or [])!=1:
                raise HTTPException(409,'Column order was not saved')
        order=payload.get('column_order')
        if order is not None:
            if not isinstance(order,list) or any(not isinstance(key,str) for key in order) or len(set(order))!=len(order): raise HTTPException(400,'Invalid column layout')
            config=snapshot(db,business_id)['config']
            persist_config(db,business_id,{**config,'__column_order':order})
        return snapshot(db,business_id)
    key=validate_key(payload.get('key'))
    fields=db.table('people_schema'); row=next(iter(fields.select('*').eq('business_id',business_id).eq('field_key',key).limit(1).execute().data or []),None)
    if action=='delete':
        # The operation is idempotent, including retries after interrupted cleanup.
        if row is not None:
            # Stop accepting new values as soon as deletion begins. An interrupted
            # purge leaves an inactive definition that the same request can retry.
            if row.get('is_active'):
                changed=db.table('people_schema').update({'is_active':False}).eq('business_id',business_id).eq('field_key',key).execute().data or []
                if len(changed)!=1: raise HTTPException(409,'Column changed; retry deletion')
            try:
                scrub_values(store,business_id,key,lambda fields:fields.pop(key,None))
            except Exception:
                # Keep the action retryable from the UI. Never report a partial purge as a completed deletion.
                db.table('people_schema').update({'is_active':True}).eq('business_id',business_id).eq('field_key',key).execute()
                raise
            removed=db.table('people_schema').delete().eq('business_id',business_id).eq('field_key',key).execute().data or []
            if len(removed)!=1: raise HTTPException(409,'Column deletion was not confirmed')
        existing=snapshot(db,business_id)['config']
        config={k:v for k,v in existing.items() if k!=key}
        if isinstance(config.get('__column_order'),list):
            config['__column_order']=[name for name in config['__column_order'] if name!=key]
        if config!=existing:
            persist_config(db,business_id,config)
        return snapshot(db,business_id)
    updates=payload.get('updates')
    if not isinstance(updates,dict): raise HTTPException(400,'Invalid column changes')
    values={k:v for k,v in updates.items() if k in {'label','position','config','is_active'}}
    if 'label' in values and (not isinstance(values['label'],str) or not values['label'].strip()): raise HTTPException(400,'A column name is required')
    if 'position' in values and (not isinstance(values['position'],int) or values['position']<0): raise HTTPException(400,'Invalid position')
    if 'config' in values and not isinstance(values['config'],dict): raise HTTPException(400,'Invalid field configuration')
    if action=='create':
        kind=updates.get('field_type')
        if kind not in TYPES: raise HTTPException(400,'Unsupported column type')
        if row: raise HTTPException(409,'Column already exists')
        if kind=='docs' and any(f['field_type']=='docs' for f in snapshot(db,business_id)['fields']): raise HTTPException(409,'Docs column already exists')
        result=db.table('people_schema').insert({**values,'business_id':business_id,'field_key':key,'field_type':kind,'is_active':True}).execute().data or []
    elif action=='update':
        if not row: raise HTTPException(404,'Column not found')
        if row.get('field_type') in {'select','multi_select'} and 'config' in values:
            old=(row.get('config') or {}).get('options') or []; new=values['config'].get('options') or []
            if not isinstance(new,list) or any(not isinstance(option,str) for option in new): raise HTTPException(400,'Invalid select options')
            if old!=new:
                rename={a:b for a,b in zip(old,new) if a and b and a!=b}; allowed=set(new)
                def transform(fields):
                    cur=fields[key]
                    if row['field_type']=='select':
                        mapped=rename.get(cur,cur) if isinstance(cur,str) else None
                        if mapped in allowed: fields[key]=mapped
                        else: fields.pop(key,None)
                    else:
                        mapped=list(dict.fromkeys(rename.get(v,v) for v in (cur if isinstance(cur,list) else []) if isinstance(v,str) and rename.get(v,v) in allowed))
                        if mapped: fields[key]=mapped
                        else: fields.pop(key,None)
                scrub_values(store,business_id,key,transform)
        result=db.table('people_schema').update(values).eq('business_id',business_id).eq('field_key',key).execute().data or []
    else: raise HTTPException(400,'Unknown column action')
    if len(result)!=1: raise HTTPException(409,'Column change was not saved')
    return {'field':result[0]}
