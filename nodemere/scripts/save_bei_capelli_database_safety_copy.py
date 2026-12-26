"""Operator-only Bei Capelli interim database copy.

This is NOT a restorable Locker snapshot and does not retain external assets.
Requires the separately reviewed safety-copy migration and an explicitly chosen
copy ID. Never resets or modifies the active demo or its source records.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--copy-id', required=True, type=UUID,
                        help='Preselected ID for checking an ambiguous save; never automatically retry')
    parser.add_argument('--confirm-interim-database-only', action='store_true', required=True)
    parser.add_argument('--check-only', action='store_true', help='Check identity without creating a copy')
    args = parser.parse_args()
    from dotenv import dotenv_values
    for key, value in dotenv_values(Path(__file__).resolve().parents[1] / 'backend/.env').items():
        if key in ('SUPABASE_URL', 'SUPABASE_SERVICE_ROLE_KEY', 'NODEMERE_KEK_RING', 'NODEMERE_ACTIVE_KEK') and value:
            os.environ[key] = value
    from backend import config
    from backend.demo_database_safety_copy import create_verified_copy
    from backend.envelope import Envelope
    from backend.protected_data import ProtectedClient
    if urlsplit(config.url).hostname != 'grpgmhhtmfiwukncucaq.supabase.co':
        raise ValueError('Unexpected project')
    store = config.supabase_admin.raw
    if not isinstance(store, ProtectedClient):
        raise ValueError('Expected protected database client')
    db = store.database
    businesses = db.table('businesses').select('id,is_demo,demo_state,demo_generation').eq('id',22).execute().data or []
    if len(businesses) != 1 or businesses[0] != {'id':22,'is_demo':True,'demo_state':'active','demo_generation':3}:
        raise ValueError('Demo workspace or generation changed')
    rep_email = os.environ.get('NODEMERE_DEMO_REP_EMAIL', '').strip()
    owner_email = os.environ.get('NODEMERE_LOCKER_OWNER_EMAIL', '').strip()
    if not rep_email or not owner_email or rep_email == owner_email:
        raise ValueError('Set NODEMERE_DEMO_REP_EMAIL and NODEMERE_LOCKER_OWNER_EMAIL for this operation.')
    users = db.table('users').select('id,email').in_('email', [rep_email, owner_email]).execute().data or []
    ids = {row['email']: row['id'] for row in users}
    if len(users) != 2 or len(ids) != 2:
        raise ValueError('Expected demo rep and owner were not uniquely identified')
    rep, owner = ids[rep_email], ids[owner_email]
    members = db.table('business_memberships').select('user_id,role,status').eq('business_id',22).eq('status','active').execute().data or []
    if not any(row['user_id']==rep and row['role'] in ('OWNER','MANAGER') for row in members):
        raise ValueError('Demo rep membership changed')
    lockers = db.table('demo_locker').select('owner_id').limit(2).execute().data or []
    if len(lockers) != 1 or lockers[0]['owner_id'] != owner:
        raise ValueError('Locker owner changed')
    job = db.rpc('nodemere_prepare_demo', {'actor_id':rep, 'workspace':22, 'epoch':3, 'op':'check',
                  'token':None, 'sealed':None, 'plan':None}).execute().data
    if not job or job.get('stage') != 'prepared':
        raise ValueError('Demo preparation is not ready for verification')
    draft = Envelope(db).decode(job['payload'], business_id=22, resource='demo_preparations',
                                record_id=job['id'], field='payload')
    target = draft.get('target') or {}
    if (str(target.get('name') or '').casefold() != 'bei capelli'
            or 'beicapelli.com' not in str(target.get('website') or '').casefold()):
        raise ValueError('Prepared prospect identity did not match')
    if args.check_only:
        print('Verified project, active demo generation, rep membership, Locker owner and prepared prospect; no copy created.')
        return
    result = create_verified_copy(store, owner, 22, 3, copy_id=args.copy_id)
    print(json.dumps({'scope':'INTERIM_DATABASE_ONLY_NOT_RESTORABLE', **result}, sort_keys=True))


if __name__ == '__main__':
    main()
