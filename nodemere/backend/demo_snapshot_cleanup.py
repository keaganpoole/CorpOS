"""Delete only recorded demo-owned assets, with verified absence and retryable failures."""
import logging
import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from uuid import NAMESPACE_URL, uuid5

import requests
from fastapi import HTTPException

from .audit import StampedQuery

LOG = logging.getLogger(__name__)
PROVIDER_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def cleanup_call(store, owner, operation, *, target=None, epoch=None, worker=None, problem=None, version=None, allow_empty=False):
    try:
        data = StampedQuery(store.rpc("nodemere_demo_cleanup", dict(actor=owner,operation=operation,
            target=str(target) if target else None,epoch=epoch,worker=worker,problem=problem,expected_version=version))).execute().data
    except Exception:
        raise HTTPException(503,"Demo cleanup could not be verified.") from None
    if isinstance(data,dict) and data.get('error')=='safety_copy_unrestorable':
        raise HTTPException(409,"Deletion is blocked because a database safety copy may reference these assets.")
    if data is None and not allow_empty:
        raise HTTPException(409,"Complete the owner reset or wait for the current cleanup before retrying.")
    return data


def provider_headers():
    from .main import elevenlabs_api_key
    if not elevenlabs_api_key:
        raise HTTPException(503,"ElevenLabs is unavailable. Retry cleanup when configured.")
    return {"xi-api-key":elevenlabs_api_key}


def provider_absent(url,http=requests):
    headers = provider_headers()
    def get():
        return http.get(url,headers=headers,timeout=15,allow_redirects=False)
    response = get()
    if response.status_code==404:
        return
    if not response.ok:
        raise HTTPException(503,"Provider asset ownership or availability could not be verified.")
    # A failed or ambiguous delete remains retryable. Always verify absence.
    response = http.delete(url,headers=headers,timeout=25,allow_redirects=False)
    if not response.ok and response.status_code!=404:
        raise HTTPException(503,"Provider asset deletion was not confirmed.")
    if get().status_code!=404:
        raise HTTPException(503,"Provider asset still exists. Retry cleanup.")


def remove_knowledge(business_id,generation,http=requests):
    from .intercom_knowledge import ELEVENLABS_BASE, _business_id_lock, forget_demo_knowledge
    prefix=f"Nodemere business {int(business_id)} demo {int(generation)} — "
    headers=provider_headers()

    def listing():
        response=http.get(ELEVENLABS_BASE+"/knowledge-base",headers=headers,
                          params={"search":prefix,"types":"text","page_size":100},timeout=15,allow_redirects=False)
        response.raise_for_status()
        payload=response.json()
        exact=[d for d in payload.get("documents",[]) if str(d.get("name","")).startswith(prefix)]
        if payload.get("has_more") or payload.get("next_cursor"):
            raise HTTPException(503,"Knowledge cleanup returned an incomplete list.")
        return exact

    # The normal knowledge worker uses this lock when creating documents.
    with _business_id_lock:
        for doc in listing():
            identifier=doc.get("id","")
            if not PROVIDER_ID.fullmatch(identifier) or doc.get("type","text")!="text":
                raise HTTPException(503,"Knowledge resource identity could not be verified.")
            url=ELEVENLABS_BASE+"/knowledge-base/"+identifier
            verified=http.get(url,headers=headers,timeout=15,allow_redirects=False)
            if verified.status_code==404:
                continue
            verified.raise_for_status()
            metadata=verified.json()
            if metadata.get("name")!=doc["name"] or metadata.get("type","text")!="text":
                raise HTTPException(503,"Knowledge resource changed before cleanup.")
            # Remove only a generation-owned text document, including its
            # branch references. Never force-delete a folder or an agent.
            response=http.delete(url,headers=headers,params={"force":True},timeout=25,allow_redirects=False)
            if not response.ok and response.status_code!=404:
                raise HTTPException(503,"Knowledge document deletion failed.")
            if http.get(url,headers=headers,timeout=15,allow_redirects=False).status_code!=404:
                raise HTTPException(503,"Knowledge document removal could not be verified.")
        if listing():
            raise HTTPException(503,"Older demo knowledge still exists. Retry cleanup.")
    forget_demo_knowledge(business_id,generation)


def remove_conversation(business_id,generation,identifier,http=requests):
    from .security import verify_internal_context
    from .main import internal_tool_secret
    if not PROVIDER_ID.fullmatch(identifier):
        raise HTTPException(503,"Conversation identity could not be verified.")
    url=f"https://api.elevenlabs.io/v1/convai/conversations/{identifier}"
    response=http.get(url,headers=provider_headers(),timeout=15,allow_redirects=False)
    if response.status_code==404:
        return
    response.raise_for_status()
    initiation=response.json().get("conversation_initiation_client_data") or {}
    if not isinstance(initiation,dict):
        raise HTTPException(503,"Conversation ownership could not be verified.")
    dynamic=initiation.get("dynamic_variables") or {}
    token=dynamic.get("secret__nodemere_context")
    if not token:
        raise HTTPException(503,"Conversation ownership context is unavailable.")
    claims=verify_internal_context(internal_tool_secret,token,allow_expired=True)
    if str(claims.get("business_id"))!=str(business_id) or claims.get("demo_generation")!=generation:
        # The provider proves it belongs outside this exact demo. Retain it.
        return
    provider_absent(url,http=http)


def object_path(url,bucket):
    if not url or not isinstance(url,str):
        return None
    parsed=urlsplit(url)
    marker=f"/storage/v1/object/public/{bucket}/"
    if parsed.scheme!="https" or marker not in parsed.path:
        return None
    path=unquote(parsed.path.split(marker,1)[1])
    if path.startswith("/") or "\\" in path or any(part in (".","..","") for part in path.split("/")):
        return None
    return path


def storage_exists(store,bucket,path):
    storage=store.storage.from_(bucket)
    name=PurePosixPath(path).name
    parent=str(PurePosixPath(path).parent)
    entries=storage.list(parent,{"search":name,"limit":100})
    if not isinstance(entries,list):
        raise HTTPException(503,"Storage asset check was inconclusive.")
    return any(r.get("name")==name for r in entries)


def remove_file(store,bucket,path):
    if storage_exists(store,bucket,path):
        store.storage.from_(bucket).remove([path])
    if storage_exists(store,bucket,path):
        raise HTTPException(503,"Storage asset still exists. Retry cleanup.")


def audition_path(store,assets,kind):
    bucket="business-avatars" if kind=="portrait" else "voices"
    path=object_path(assets.get(kind),bucket)
    if not path or not assets.get("candidate_id") or not assets.get("owner_id"):
        raise HTTPException(503,"Saved Audition asset location could not be verified.")
    key=uuid5(NAMESPACE_URL,f"nodemere:voice-design:{assets['owner_id']}:{assets['candidate_id']}")
    valid = (f"generated-receptionists/{assets['owner_id']}/{key}.")
    extensions=("png","jpg","webp") if kind=="portrait" else ("mp3",)
    if path not in [valid+ext for ext in extensions]:
        raise HTTPException(503,"Saved Audition asset is outside its managed path.")
    # Compare the exact server-generated public URL to reject foreign storage.
    actual=store.storage.from_(bucket).get_public_url(path)
    if isinstance(actual,dict):
        actual=actual.get("publicUrl")
    if actual!=assets[kind]:
        raise HTTPException(503,"Saved Audition asset does not belong to this storage project.")
    return bucket,path


def verify_assets(store,business_id,assets):
    if not assets.get("catalog_voice") or not assets.get("custom_voice") or not assets.get("created_id"):
        raise HTTPException(409,"The saved receptionist assets are incomplete.")
    from .main import _fetch_elevenlabs_voice
    for voice in (assets["catalog_voice"],assets["custom_voice"]):
        if not PROVIDER_ID.fullmatch(voice):
            raise HTTPException(409,"A saved voice reference is invalid.")
        status,_ = _fetch_elevenlabs_voice(voice)
        if status=="unavailable":
            raise HTTPException(409,"A saved voice is missing.")
        if status!="available":
            raise HTTPException(503,"Voice availability could not be verified.")
    for kind in ("portrait","preview"):
        bucket,path=audition_path(store,assets,kind)
        if not storage_exists(store,bucket,path):
            raise HTTPException(409,"A saved Audition asset is missing.")


def run_reset_cleanup(store,owner,task=None):
    if task is None:
        try:
            task=cleanup_call(store,owner,"claim_reset",allow_empty=True)
        except HTTPException:
            LOG.warning("Demo reset cleanup could not be claimed")
            return
    if not task:
        return
    bid,generation=task["business_id"],task["generation"]
    problem=None
    try:
        remove_knowledge(bid,generation)
        for identifier in task.get("conversations",[]):
            remove_conversation(bid,generation,identifier)
        from .document_service import DOCUMENT_BUCKET
        for file in task["files"]:
            bucket,path=file.get("bucket"),file.get("path")
            legacy_audio = bucket=="call_recordings" and path and re.fullmatch(r"elevenlabs/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+\.mp3",path)
            if bucket not in (DOCUMENT_BUCKET,"call_recordings") or not path or not (path.startswith(f"business/{bid}/") or legacy_audio):
                raise HTTPException(503,"A prior file requires ownership reconciliation.")
            if any(part in ("",".","..") for part in path.split("/")) or "\\" in path:
                raise HTTPException(503,"A prior file path could not be verified.")
            remove_file(store,bucket,path)
    except Exception:
        LOG.warning("Demo reset cleanup incomplete for generation %s",generation)
        problem="Prior knowledge or file cleanup was not verified. Retry cleanup."
    try:
        cleanup_call(store,owner,"finish_reset",epoch=generation,worker=task["lease"],problem=problem)
    except HTTPException:
        LOG.warning("Demo reset cleanup outcome could not be recorded")


def run_delete(store,owner,target,task):
    problem=None
    lease=task["lease"]
    def recheck():
        return cleanup_call(store,owner,"check_delete",target=target,worker=lease)
    stage="knowledge"
    try:
        if task.get("uncertain"):
            stage="unconfirmed Audition voice save"
            raise HTTPException(409,"The original provider voice save must be reconciled before deletion.")
        for generation in task["generations"]:
            recheck()
            remove_knowledge(task["business_id"],generation)
        plan=recheck()
        assets=plan["assets"]
        voice=assets.get("custom_voice")
        stage="custom voice"
        if voice and not plan["keep_voice"]:
            if not PROVIDER_ID.fullmatch(voice):
                raise HTTPException(503,"Saved voice identity could not be verified.")
            provider_absent("https://api.elevenlabs.io/v1/voices/"+voice)
        for kind in ("portrait","preview"):
            stage=kind
            plan=recheck()
            if assets.get(kind) and not plan["keep_"+kind]:
                remove_file(store,*audition_path(store,assets,kind))
            elif not assets.get(kind) and not plan["keep_record"] and assets.get("candidate_id") and assets.get("owner_id"):
                # A draft may have uploaded a file before the provider save was
                # stopped. Its deterministic paths belong only to that candidate.
                key=uuid5(NAMESPACE_URL,f"nodemere:voice-design:{assets['owner_id']}:{assets['candidate_id']}")
                bucket="business-avatars" if kind=="portrait" else "voices"
                for ext in (("png","jpg","webp") if kind=="portrait" else ("mp3",)):
                    remove_file(store,bucket,f"generated-receptionists/{assets['owner_id']}/{key}.{ext}")
        plan=recheck()
        stage="logo"
        for entry in plan.get("logos",[]):
            logo=entry["url"]
            if not logo or entry["keep"]:
                continue
            path=object_path(logo,"business-avatars")
            # Public prospect websites can supply an external logo. Only Nodemere
            # uploads beneath this demo workspace are deletable.
            if path:
                expected=rf"[a-fA-F0-9-]{{36}}/{int(task['business_id'])}/avatar-[a-f0-9]{{32}}\.png"
                if not re.fullmatch(expected,path):
                    raise HTTPException(503,"Logo ownership could not be verified.")
                actual=store.storage.from_("business-avatars").get_public_url(path)
                if isinstance(actual,dict): actual=actual.get("publicUrl")
                if actual!=logo:
                    raise HTTPException(503,"Logo belongs to another storage project.")
                remove_file(store,"business-avatars",path)
    except Exception:
        LOG.warning("Saved demo cleanup incomplete")
        problem=f"Cleanup stopped at {stage}. Retry deletion to verify remaining assets."
    try:
        cleanup_call(store,owner,"finish_delete",target=target,worker=lease,problem=problem)
    except HTTPException:
        LOG.warning("Saved demo cleanup outcome could not be recorded")


def run_delete_after_reset(store,owner,target,version):
    run_reset_cleanup(store,owner)
    try:
        task=cleanup_call(store,owner,"claim_delete",target=target,version=version)
    except HTTPException:
        LOG.warning("Active demo deletion awaits reset cleanup")
        return
    run_delete(store,owner,target,task)
