"""Encrypted interim database-only demo copy; not a restorable Locker snapshot.

This deliberately provides no HTTP endpoint and no restore operation. It does
not retain Storage files or provider assets. An operator must not treat it as a
complete or independent backup; its encryption depends on the workspace key.
"""
import gzip
import json
import zlib
from uuid import UUID, uuid4

from fastapi import HTTPException

from .audit import StampedQuery
from .envelope import Envelope, canonical

RPC = "nodemere_demo_database_safety_copy"
RESOURCE = "demo_database_safety_copies"
MAX_SOURCE_BYTES = 20 * 1024 * 1024
MAX_ENCRYPTED_BYTES = 8 * 1024 * 1024


def _open_source(engine, payload, context):
    try:
        compressed = engine.open(payload['_nodemere_envelope'], **context)
        decoder = zlib.decompressobj(wbits=31)
        raw = decoder.decompress(compressed, MAX_SOURCE_BYTES + 1)
        if len(raw) > MAX_SOURCE_BYTES or decoder.unconsumed_tail or not decoder.eof:
            raise ValueError('Invalid or oversized compressed copy')
        source = json.loads(raw)
        if not isinstance(source, dict):
            raise ValueError('Invalid copy source')
        return source
    except Exception:
        raise HTTPException(503, 'The saved copy could not be decrypted and read back.') from None


def call(store, actor, workspace, epoch, operation, *, copy_id=None, expected_digest=None, sealed=None):
    try:
        result = StampedQuery(store.rpc(RPC, dict(actor=str(actor), workspace=workspace, epoch=epoch,
            operation=operation, copy_id=str(copy_id) if copy_id else None,
            expected_digest=expected_digest, sealed=sealed))).execute().data
    except Exception:
        raise HTTPException(503, "Database safety copy operation could not be verified.") from None
    if not result:
        raise HTTPException(409, "Demo identity, owner access or source data changed.")
    return result


def create_verified_copy(store, actor, workspace, epoch, *, copy_id=None):
    """Save one immutable, tenant-bound copy, then decrypt and compare it.

    If a network failure leaves the save uncertain, callers must investigate
    this exact copy ID rather than retrying with a new ID automatically.
    """
    copy_id = UUID(str(copy_id)) if copy_id else uuid4()
    keys = (store.database.table("business_data_keys").select("id").eq("business_id", workspace)
            .eq("active", True).limit(2).execute().data or [])
    if len(keys) != 1:
        raise HTTPException(409, "Exactly one active workspace key is required.")
    captured = call(store, actor, workspace, epoch, "capture")
    if captured.get("business_id") != workspace or captured.get("generation") != epoch:
        raise HTTPException(409, "The captured demo identity is inconsistent.")
    source, digest = captured.get("source"), captured.get("digest")
    if not isinstance(source, dict) or not isinstance(digest, str) or len(digest) != 64:
        raise HTTPException(503, "The database capture was incomplete.")
    payload = canonical(source)
    if len(payload) > MAX_SOURCE_BYTES:
        raise HTTPException(409, "The demo data exceeds the safety-copy limit.")
    engine = Envelope(store.database)
    context = dict(business_id=workspace, resource=RESOURCE, record_id=str(copy_id), field="payload")
    compressed = gzip.compress(payload, compresslevel=6, mtime=0)
    sealed = {"_nodemere_envelope": engine.seal(compressed, **context)}
    if len(canonical(sealed)) > MAX_ENCRYPTED_BYTES:
        raise HTTPException(409, "The encrypted safety copy exceeds the request limit.")
    saved = call(store, actor, workspace, epoch, "commit", copy_id=copy_id,
                 expected_digest=digest, sealed=sealed)
    readback = call(store, actor, workspace, epoch, "read", copy_id=copy_id)
    if (str(saved.get("id")) != str(copy_id) or str(readback.get("id")) != str(copy_id)
            or readback.get("digest") != digest or readback.get("generation") != epoch):
        raise HTTPException(503, "Saved copy metadata did not match the capture.")
    decoded = _open_source(engine, readback['payload'], context)
    if decoded != source:
        raise HTTPException(503, "Saved copy contents did not match the capture.")
    after = call(store, actor, workspace, epoch, "verify", copy_id=copy_id)
    if not after.get("same_generation") or not after.get("source_unchanged"):
        raise HTTPException(409, f"Copy {copy_id} was saved, but the demo changed during verification.")
    return {"copy_id": str(copy_id), "database_readback_verified": True,
            "records": {k: len(v) for k, v in source.items() if isinstance(v, list)},
            "source_bytes": len(payload), "compressed_bytes": len(compressed),
            "external_assets_preserved": False, "restore_verified": False}


def read_verified_copy(store, actor, workspace, current_epoch, copy_id):
    """Read and check saved database content, including after a later reset.

    Requires the read-after-reset migration. This does not restore records,
    verify external assets, or establish that restoring would be safe.
    """
    copy_id = UUID(str(copy_id))
    saved = call(store, actor, workspace, current_epoch, 'read', copy_id=copy_id)
    if str(saved.get('id')) != str(copy_id) or not isinstance(saved.get('generation'), int):
        raise HTTPException(503, 'Saved copy metadata could not be verified.')
    context = dict(business_id=workspace, resource=RESOURCE, record_id=str(copy_id), field='payload')
    source = _open_source(Envelope(store.database), saved['payload'], context)
    result = call(store, actor, workspace, current_epoch, 'verify_content', copy_id=copy_id, sealed=source)
    if str(result.get('id')) != str(copy_id) or result.get('contents_match') is not True:
        raise HTTPException(503, 'Saved copy contents did not match its recorded digest.')
    return {'copy_id': str(copy_id), 'captured_generation': saved['generation'], 'source': source,
            'external_assets_preserved': False, 'restore_verified': False}
