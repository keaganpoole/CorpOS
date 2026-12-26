import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException

from backend.demo_database_safety_copy import create_verified_copy, read_verified_copy
from backend.envelope import Envelope, b64


class KeyQuery:
    def __init__(self, rows): self.rows = rows
    def select(self, *args): return self
    def eq(self, key, value):
        self.rows = [row for row in self.rows if row.get(key) == value]
        return self
    def limit(self, n): self.rows = self.rows[:n]; return self
    def execute(self): return SimpleNamespace(data=self.rows)


class Store:
    def __init__(self, row):
        self.database = self
        self.row = row
        self.source = {'business': {'id': 22}, 'people': [{'id': 3, 'notes': 'synthetic personal note'}],
                       'account_settings': [{'id': 1}, {'id': 2}]}
        self.saved = None
        self.changed = False
        self.tamper = False

    def table(self, name):
        assert name == 'business_data_keys'
        return KeyQuery([self.row.copy()])

    def rpc(self, name, args):
        assert name == 'nodemere_demo_database_safety_copy'
        def execute():
            op = args['operation']
            if op == 'capture':
                result = dict(source=deepcopy(self.source), digest='a' * 64, business_id=22, generation=3)
            elif op == 'commit':
                assert args['expected_digest'] == 'a' * 64
                assert 'synthetic personal note' not in json.dumps(args['sealed'])
                self.saved = dict(id=args['copy_id'], generation=3, digest='a' * 64,
                                  payload=deepcopy(args['sealed']))
                result = {'id': args['copy_id']}
            elif op == 'read':
                result = deepcopy(self.saved)
                if self.tamper:
                    result['payload']['_nodemere_envelope']['ciphertext'] = 'broken'
            elif op == 'verify_content':
                result = {'id': args['copy_id'], 'contents_match': args['sealed'] == self.source}
            else:
                assert op == 'verify'
                result = dict(same_generation=True, source_unchanged=not self.changed)
            return SimpleNamespace(data=result)
        return SimpleNamespace(execute=execute)


@pytest.fixture
def store(monkeypatch):
    kek, dek, nonce = b'k' * 32, b'd' * 32, b'n' * 12
    monkeypatch.setenv('NODEMERE_KEK_RING', json.dumps({'test': b64(kek)}))
    monkeypatch.setenv('NODEMERE_ACTIVE_KEK', 'test')
    row = dict(id=str(uuid4()), business_id=22, active=True, kek_id='test', nonce=b64(nonce))
    row['wrapped_key'] = b64(AESGCM(kek).encrypt(nonce, dek, Envelope.wrap_aad(row)))
    return Store(row)


def test_safety_copy_encrypts_and_reads_back_real_payload(store):
    report = create_verified_copy(store, str(uuid4()), 22, 3)
    assert report['database_readback_verified'] is True
    assert report['records']['account_settings'] == 2
    assert report['external_assets_preserved'] is False and report['restore_verified'] is False


def test_safety_copy_rejects_tampered_or_changed_source(store):
    store.tamper = True
    with pytest.raises(HTTPException, match='could not be decrypted'):
        create_verified_copy(store, str(uuid4()), 22, 3)
    store.tamper = False
    store.changed = True
    with pytest.raises(HTTPException, match='demo changed'):
        create_verified_copy(store, str(uuid4()), 22, 3)


def test_read_after_reset_verifies_saved_digest_and_retains_old_generation(store):
    actor = str(uuid4())
    saved = create_verified_copy(store, actor, 22, 3)
    result = read_verified_copy(store, actor, 22, 4, saved['copy_id'])
    assert result['captured_generation'] == 3
    assert result['source'] == store.source
    assert result['restore_verified'] is False
    store.source['people'][0]['notes'] = 'tampered source comparison'
    with pytest.raises(HTTPException, match='recorded digest'):
        read_verified_copy(store, actor, 22, 4, saved['copy_id'])
