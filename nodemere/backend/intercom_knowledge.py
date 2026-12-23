"""Render and sync per-business Intercom facts without duplicating their source data."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from datetime import datetime, timezone
from pathlib import Path

import requests


TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "NODEMERE_KNOWLEDGE_BASE" / "01_BUSINESS_INFORMATION"
RECEPTIONIST_STORIES_PATH = TEMPLATE_DIR.parent / "RECEPTIONIST_BACKSTORY" / "receptionist_stories.md"
GENERAL_DIR = TEMPLATE_DIR.parent
GENERAL_FOLDERS = ("04_CONVERSATION_REFERENCE", "05_ERROR_AND_RECOVERY", "06_PERSONALITY_EXPRESSION")
SERVICE_FIELDS = "id,name,description,price_type,price_min,price_max,unit,category,is_active,sort_order"
STAFF_FIELDS = "id,full_name,first_name,last_name,role,is_active,working_hours,knowledge,staff_type,phone,escalations,escalation_hours"
SHARED_PREFIXES = ("Nodemere — 04_", "Nodemere — 05_", "Nodemere — 06_")
ELEVENLABS_BASE = "https://api.elevenlabs.io/v1/convai"
_general_cache_lock = Lock()
_general_cache: tuple[str, str, list[dict]] | None = None
_business_id_lock = Lock()
_validated_business_ids: set[str] = set()
_business_document_cache: dict[str, dict[str, tuple[str, str]]] = {}
_business_reference_cache: dict[tuple[str, str], tuple[str, list[dict]]] = {}
_business_sync_state_lock = Lock()
_business_sync_generation: dict[str, int] = {}
_business_sync_running: set[str] = set()
_business_sync_businesses: dict[str, dict] = {}
_business_sync_agents: dict[str, tuple[str, ...]] = {}
_business_sync_reasons: dict[str, str] = {}
_business_sync_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nodemere-kb")


def business_source_signature() -> tuple[tuple[str, int, int], ...]:
    """Return a cheap signature for the business-information source files."""
    paths = sorted(TEMPLATE_DIR.glob("*.md"))
    if RECEPTIONIST_STORIES_PATH.exists():
        paths.append(RECEPTIONIST_STORIES_PATH)
    signature = []
    for path in paths:
        try:
            metadata = path.stat()
        except FileNotFoundError:
            continue
        signature.append((str(path), metadata.st_mtime_ns, metadata.st_size))
    return tuple(signature)


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _markdown(value) -> str:
    # Source fields may contain prose or JSON. Never invent a prose interpretation.
    if isinstance(value, (dict, list)):
        import json
        return json.dumps(value, ensure_ascii=False, indent=2)
    return _text(value)


def _price(service: dict) -> str:
    kind = _text(service.get("price_type"))
    minimum, maximum = service.get("price_min"), service.get("price_max")
    unit = _text(service.get("unit"))
    suffix = f" per {unit}" if unit else ""
    if kind == "free":
        return "Free"
    if kind == "quote":
        return "Quote required"
    if minimum is None:
        return ""
    if kind == "range" and maximum is not None:
        return f"${minimum}–${maximum}{suffix}"
    if kind == "starting_at":
        return f"From ${minimum}{suffix}"
    return f"${minimum}{suffix}"


def _services(rows: list[dict]) -> str:
    blocks = []
    for row in sorted(rows, key=lambda item: (_text(item.get("category")), item.get("sort_order") or 0, _text(item.get("name")))):
        if row.get("is_active") is not True or not _text(row.get("name")):
            continue
        lines = [f"## {_text(row['name'])}"]
        if _text(row.get("id")):
            lines.append(f"Service ID: {_text(row['id'])}")
        for label, value in (("Category", row.get("category")), ("Description", row.get("description")), ("Price", _price(row))):
            if _text(value):
                lines.append(f"{label}: {_text(value)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _coerce_schedule(value):
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _schedule_lines(value, *, closed_label: str) -> list[str]:
    schedule = _coerce_schedule(value)
    if not isinstance(schedule, dict):
        return []
    lines = []
    for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
        entry = next((item for key, item in schedule.items() if _text(key).lower()[:3] == day[:3].lower()), None)
        if not isinstance(entry, dict) or entry.get("enabled") is False:
            lines.append(f"{day}: {closed_label}")
            continue
        opening = entry.get("open", entry.get("start"))
        closing = entry.get("close", entry.get("end"))
        lines.append(f"{day}: {_text(opening)}–{_text(closing)}" if opening is not None and closing is not None else f"{day}: Hours not specified")
    return lines


def _has_enabled_schedule(value) -> bool:
    schedule = _coerce_schedule(value)
    if not isinstance(schedule, dict):
        return False
    return any(isinstance(entry, dict) and entry.get("enabled") is not False for entry in schedule.values())


def _staff(rows: list[dict]) -> str:
    blocks = []
    for row in sorted(rows, key=lambda item: _text(item.get("full_name") or item.get("first_name"))):
        if row.get("is_active") is not True:
            continue
        escalation_enabled = row.get("escalations") is not False and _has_enabled_schedule(row.get("escalation_hours"))
        if _text(row.get("staff_type")).lower() == "transfer_contact" and not escalation_enabled:
            continue
        name = _text(row.get("full_name")) or " ".join(filter(None, [_text(row.get("first_name")), _text(row.get("last_name"))]))
        if not name:
            continue
        lines = [f"## {name}"]
        if _text(row.get("id")):
            lines.append(f"Staff ID: {_text(row['id'])}")
        if _text(row.get("role")):
            lines.append(f"Role: {_text(row['role'])}")
        if _markdown(row.get("knowledge")):
            lines.append(f"Profile: {_markdown(row['knowledge'])}")
        working_schedule = _schedule_lines(row.get("working_hours"), closed_label="Not working")
        if working_schedule:
            lines.append("Appointment schedule:\n" + "\n".join(working_schedule))
        if escalation_enabled:
            lines.append("Escalations: Enabled")
            lines.append("Escalation transfer number: use the dynamic variable {{escalations_phone_number}}.")
            escalation_schedule = _schedule_lines(row.get("escalation_hours"), closed_label="Not available for escalations")
            if escalation_schedule:
                lines.append("Escalation schedule:\n" + "\n".join(escalation_schedule))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _clock(value) -> str:
    try:
        minutes = round(float(value) * 60)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    except (TypeError, ValueError):
        return _text(value)


def _hours(business: dict) -> str:
    schedule = business.get("business_hours")
    if isinstance(schedule, str):
        import json
        try:
            schedule = json.loads(schedule)
        except ValueError:
            return ""
    if not isinstance(schedule, dict):
        return ""
    days = schedule.get("days") if isinstance(schedule.get("days"), dict) else schedule
    lines = []
    for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
        entry = days.get(day) if isinstance(days, dict) else None
        if not isinstance(entry, dict):
            continue
        if entry.get("enabled") is False:
            lines.append(f"{day}: Closed")
            continue
        layer = entry.get("layers", {}).get("business") if isinstance(entry.get("layers"), dict) else entry
        if not isinstance(layer, dict) or layer.get("enabled") is False:
            lines.append(f"{day}: Closed")
            continue
        start = layer.get("start", layer.get("open"))
        end = layer.get("end", layer.get("close"))
        if start is not None and end is not None:
            lines.append(f"{day}: {_clock(start)}–{_clock(end)}")
    if _text(business.get("business_timezone")):
        lines.append(f"Time zone: {_text(business['business_timezone'])}")
    return "\n".join(lines)


def _about(business: dict) -> str:
    lines = []
    if _text(business.get("about_us")):
        lines.append(_text(business["about_us"]))
    for label, value in (("Phone", business.get("phone")), ("Email", business.get("email")), ("Website", business.get("website"))):
        if _text(value):
            lines.append(f"{label}: {_text(value)}")
    address = ", ".join(filter(None, [_text(business.get("address")), _text(business.get("city")), _text(business.get("state")), _text(business.get("zip"))]))
    if address:
        lines.append(f"Address: {address}")
    return "\n\n".join(lines)


def render_documents(business: dict, services: list[dict], staff: list[dict]) -> dict[str, str]:
    name = _text(business.get("name")) or "This business"
    sections = {
        "policies": _markdown(business.get("policies")),
        "services": _services(services),
        "staff": _staff(staff),
        "about": _about(business),
        "faq": _markdown(business.get("faq")),
        "hours": _hours(business),
        "receptionist_stories": RECEPTIONIST_STORIES_PATH.read_text(encoding="utf-8").strip() if RECEPTIONIST_STORIES_PATH.exists() else "",
    }
    result = {}
    for kind, section in sections.items():
        if not section:
            result[kind] = ""
            continue
        if kind == "receptionist_stories":
            result[kind] = section
            continue
        template = (TEMPLATE_DIR / f"{kind}.md").read_text(encoding="utf-8")
        result[kind] = template.replace("{{business_name}}", name).replace(f"{{{{{kind}}}}}", section).strip()
    return result


def _provider_json(response):
    response.raise_for_status()
    return response.json()


def _existing_text_documents(business_id, api_key: str, http=requests) -> dict[str, dict]:
    """Find this business's existing provider documents without a DB cache."""
    prefix = f"Nodemere business {business_id} —"
    response = http.get(
        f"{ELEVENLABS_BASE}/knowledge-base",
        headers={"xi-api-key": api_key},
        params={"search": prefix, "types": "text", "page_size": 100},
        timeout=10,
    )
    documents = (_provider_json(response).get("documents") or [])
    if not isinstance(documents, list):
        documents = []
    return {
        str(row["name"]): row
        for row in documents
        if isinstance(row, dict) and row.get("name") and row.get("id")
        and str(row["name"]).startswith(prefix)
    }


def live_branch_configuration(api_key: str, agent_id: str, http=requests) -> tuple[str, dict]:
    headers = {"xi-api-key": api_key}
    branches = _provider_json(http.get(f"{ELEVENLABS_BASE}/agents/{agent_id}/branches", headers=headers, timeout=10)).get("results") or []
    live = [row for row in branches if float(row.get("current_live_percentage") or 0) == 100]
    if len(live) != 1:
        raise ValueError("Intercom must have one fully live ElevenLabs branch for a complete KB override")
    branch_id = live[0]["id"]
    config = _provider_json(http.get(f"{ELEVENLABS_BASE}/agents/{agent_id}", headers=headers, params={"branch_id": branch_id}, timeout=10))
    allowed = (((config.get("platform_settings") or {}).get("overrides") or {}).get("conversation_config_override") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base")
    if allowed is not True:
        raise ValueError("The live Intercom branch does not allow KB overrides")
    return branch_id, config


def active_shared_documents(api_key: str, agent_id: str, http=requests) -> tuple[str, list[dict]]:
    branch_id, config = live_branch_configuration(api_key, agent_id, http=http)
    prompt = (config.get("conversation_config") or {}).get("agent", {}).get("prompt", {})
    attached = prompt.get("knowledge_base") or []
    shared = [dict(row) for row in attached if _text(row.get("name")).startswith(SHARED_PREFIXES) and row.get("id")]
    if not shared:
        raise ValueError("The live Intercom branch has no shared Nodemere documents")
    return branch_id, shared


def ensure_general_prompt_mode(api_key: str, agent_id: str, branch_id: str, document_ids: set[str], config: dict, http=requests) -> None:
    """Make the branch attachment settings match the per-call prompt override."""
    conversation = dict(config.get("conversation_config") or {})
    agent = dict(conversation.get("agent") or {})
    prompt = dict(agent.get("prompt") or {})
    attached = [dict(row) for row in (prompt.get("knowledge_base") or [])]
    changed = False
    for row in attached:
        if row.get("id") in document_ids and row.get("usage_mode") != "prompt":
            row["usage_mode"] = "prompt"
            changed = True
    if not changed:
        return
    prompt["knowledge_base"] = attached
    prompt.pop("tools", None)
    agent["prompt"] = prompt
    conversation["agent"] = agent
    headers = {"xi-api-key": api_key, "Content-Type": "application/json"}
    response = http.patch(
        f"{ELEVENLABS_BASE}/agents/{agent_id}", headers=headers,
        params={"branch_id": branch_id}, json={"conversation_config": conversation}, timeout=20,
    )
    response.raise_for_status()
    checked = _provider_json(http.get(
        f"{ELEVENLABS_BASE}/agents/{agent_id}", headers={"xi-api-key": api_key},
        params={"branch_id": branch_id}, timeout=10,
    ))
    checked_rows = (checked.get("conversation_config") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base") or []
    actual = {row.get("id"): row.get("usage_mode") for row in checked_rows}
    if any(actual.get(document_id) != "prompt" for document_id in document_ids):
        raise ValueError("ElevenLabs branch did not retain prompt mode for general documents")


def cached_general_documents(agent_id: str) -> tuple[str, list[dict]] | None:
    with _general_cache_lock:
        if _general_cache and _general_cache[0] == agent_id:
            return _general_cache[1], [dict(row) for row in _general_cache[2]]
    return None


def sync_general_documents(api_key: str, agent_id: str, http=requests) -> tuple[str, list[dict]]:
    """Make project Markdown authoritative for the general ElevenLabs documents.

    Runs at backend startup, not per call. Existing file IDs are preserved;
    only changed source files are uploaded. The resulting IDs are cached for
    conversation overrides until the next backend restart/deployment.
    """
    global _general_cache
    branch_id, config = live_branch_configuration(api_key, agent_id, http=http)
    branch_documents = (config.get("conversation_config") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base") or []
    attached = [dict(row) for row in branch_documents if _text(row.get("name")).startswith(SHARED_PREFIXES) and row.get("id")]
    # A document already attached to this branch has been validated by
    # ElevenLabs; reuse that evidence instead of making six separate GETs on
    # the first call after every deployment.
    with _business_id_lock:
        _validated_business_ids.update(row["id"] for row in branch_documents if _text(row.get("name")).startswith("Nodemere business ") and row.get("id"))
    by_name = {}
    for row in attached:
        if row["name"] in by_name:
            raise ValueError(f"Duplicate general document attachment: {row['name']}")
        by_name[row["name"]] = row
    paths = [path for folder in GENERAL_FOLDERS for path in sorted((GENERAL_DIR / folder).glob("*.md"))]
    if len(paths) != 15 or len({path.name for path in paths}) != 15:
        raise ValueError(f"Expected 15 distinct general Markdown files, found {len(paths)}")
    references = []
    newly_created = []
    updated_count = 0
    headers = {"xi-api-key": api_key}
    for path in paths:
        name = f"Nodemere — {path.parent.name} — {path.name}"
        existing = by_name.get(name)
        if existing:
            if existing.get("type") != "file":
                raise ValueError(f"General document is not a file: {name}")
            document_id = existing["id"]
            source = _provider_json(http.get(
                f"{ELEVENLABS_BASE}/knowledge-base/{document_id}/source-file-url",
                headers=headers, timeout=15,
            ))
            remote = http.get(source["signed_url"], timeout=15)
            remote.raise_for_status()
            if remote.content != path.read_bytes():
                with path.open("rb") as markdown:
                    updated = _provider_json(http.patch(
                        f"{ELEVENLABS_BASE}/knowledge-base/{document_id}/update-file",
                        headers=headers, files={"file": (path.name, markdown, "text/markdown")}, timeout=30,
                    ))
                if updated.get("id") != document_id:
                    raise ValueError(f"General document ID changed during sync: {name}")
                updated_count += 1
            reference = dict(existing)
            # General speech and behavior guidance must be available on every
            # turn.  Existing documents may have been created as ``auto``;
            # normalize the per-call reference so content updates also switch
            # them to ElevenLabs' always-include-in-prompt mode.
            reference["usage_mode"] = "prompt"
        else:
            with path.open("rb") as markdown:
                created = _provider_json(http.post(
                    f"{ELEVENLABS_BASE}/knowledge-base/file", headers=headers,
                    files={"file": (path.name, markdown, "text/markdown"), "name": (None, name)}, timeout=30,
                ))
            reference = {"type": "file", "name": name, "id": created["id"], "usage_mode": "prompt"}
            newly_created.append(reference)
        references.append(reference)
    if newly_created:
        attach_documents_to_branch(api_key, agent_id, branch_id, newly_created, http=http)
    ensure_general_prompt_mode(api_key, agent_id, branch_id, {row["id"] for row in references}, config, http=http)
    with _general_cache_lock:
        _general_cache = (agent_id, branch_id, [dict(row) for row in references])
    return branch_id, references


def safe_general_override(api_key: str, agent_id: str, http=requests) -> tuple[str, list[dict]]:
    """A safe fallback: only verified general documents, never the branch default."""
    cached = cached_general_documents(agent_id)
    branch_id, config = live_branch_configuration(api_key, agent_id, http=http)
    attached_ids = {row.get("id") for row in (config.get("conversation_config") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base") or []}
    if cached and cached[0] == branch_id and all(row["id"] in attached_ids for row in cached[1]):
        return cached
    return sync_general_documents(api_key, agent_id, http=http)


def sync_business_documents(store, business: dict, api_key: str, http=requests) -> list[dict]:
    def current_demo():
        if not business.get("is_demo"):
            return
        rows = (store.table("businesses").select("id").eq("id",business["id"]).eq("is_demo",True)
                .eq("demo_generation",business["demo_generation"]).eq("demo_state","active").limit(1).execute().data or [])
        if not rows:
            raise ValueError("The demo generation has ended")
    current_demo()
    business_id = business["id"]
    services = (store.table("services").select(SERVICE_FIELDS).eq("business_id", business_id).limit(1000).execute().data or [])
    staff = (store.table("staff").select(STAFF_FIELDS).eq("business_id", business_id).limit(200).execute().data or [])
    content_by_type = render_documents(business, services, staff)
    from .demo import knowledge_key
    business_id = knowledge_key(business)
    provider_documents = _existing_text_documents(business_id, api_key, http=http)
    cached_documents = _business_document_cache.setdefault(str(business_id), {})
    references = []
    headers = {"xi-api-key": api_key, "Content-Type": "application/json"}
    for kind, content in content_by_type.items():
        try:
            if not content:
                continue
            name = f"Nodemere business {business_id} — {kind}.md"
            existing_provider = provider_documents.get(name) or {}
            document_id = existing_provider.get("id")
            cached = cached_documents.get(kind)
            if not document_id:
                # Recheck while holding the process-wide sync lock so two
                # simultaneous calls cannot both create the same document.
                with _business_id_lock:
                    current_demo()
                    existing_provider = _existing_text_documents(business_id, api_key, http=http).get(name) or {}
                    if existing_provider.get("id"):
                        document_id = existing_provider["id"]
                    else:
                        created = _provider_json(http.post(f"{ELEVENLABS_BASE}/knowledge-base/text", headers=headers, json={"name": name, "text": content}, timeout=20))
                        document_id = created["id"]
            elif not cached or cached != (document_id, content):
                with _business_id_lock:
                    current_demo()
                    _provider_json(http.patch(f"{ELEVENLABS_BASE}/knowledge-base/{document_id}", headers=headers, json={"name": name, "content": content}, timeout=20))
            cached_documents[kind] = (document_id, content)
            references.append({"type": "text", "name": name, "id": document_id, "usage_mode": "auto"})
        except Exception:
            raise
    return references


def forget_demo_knowledge(business_id, generation):
    key = f"{business_id} demo {generation}"
    with _business_sync_state_lock:
        _business_document_cache.pop(key,None)
        for cache_key in list(_business_reference_cache):
            if cache_key[0]==key:
                _business_reference_cache.pop(cache_key,None)


def _remember_business_knowledge(business_id, agent_id: str, branch_id: str, documents: list[dict]) -> None:
    with _business_sync_state_lock:
        _business_reference_cache[(str(business_id), str(agent_id))] = (
            str(branch_id),
            [dict(document) for document in documents],
        )


def cached_business_knowledge(business_id, agent_id: str) -> tuple[str, list[dict]] | None:
    """Return the last successful branch/document snapshot without network I/O."""
    with _business_sync_state_lock:
        snapshot = _business_reference_cache.get((str(business_id), str(agent_id)))
        if not snapshot:
            return None
        branch_id, documents = snapshot
        return branch_id, [dict(document) for document in documents]


def load_branch_business_knowledge(api_key: str, agent_id: str, business_id, http=requests) -> tuple[str, list[dict]]:
    """Read already-attached business documents without creating or updating them."""
    branch_id, config = live_branch_configuration(api_key, agent_id, http=http)
    prefix = f"Nodemere business {business_id} —"
    attached = (((config.get("conversation_config") or {}).get("agent") or {}).get("prompt") or {}).get("knowledge_base") or []
    documents = [dict(row) for row in attached if isinstance(row, dict) and _text(row.get("name")).startswith(prefix) and row.get("id")]
    if documents:
        _remember_business_knowledge(business_id, agent_id, branch_id, documents)
    return branch_id, documents


def attach_documents_to_branch(api_key: str, agent_id: str, branch_id: str, documents: list[dict], http=requests) -> set[str]:
    """Ensure per-business documents are valid resources for this branch override.

    ElevenLabs rejects an override reference unless the document is attached to
    the selected agent branch. Attachments are additive; the per-call override
    still controls which business documents are actually used for the call.
    """
    if not documents:
        return set()
    headers = {"xi-api-key": api_key}
    current = _provider_json(http.get(
        f"{ELEVENLABS_BASE}/agents/{agent_id}", headers=headers,
        params={"branch_id": branch_id}, timeout=10,
    ))
    conversation = dict(current.get("conversation_config") or {})
    agent = dict(conversation.get("agent") or {})
    prompt = dict(agent.get("prompt") or {})
    attached = list(prompt.get("knowledge_base") or [])
    known = {row.get("id") for row in attached if row.get("id")}
    requested_modes = {document.get("id"): document.get("usage_mode") for document in documents if document.get("id")}
    changed = False
    for row in attached:
        requested_mode = requested_modes.get(row.get("id"))
        if requested_mode and row.get("usage_mode") != requested_mode:
            row["usage_mode"] = requested_mode
            changed = True
    for document in documents:
        if document.get("id") and document["id"] not in known:
            attached.append(document)
            known.add(document["id"])
            changed = True
    if not changed:
        return known
    prompt["knowledge_base"] = attached
    # Agent GET expands tool_ids into tools; the update API rejects both.
    prompt.pop("tools", None)
    agent["prompt"] = prompt
    conversation["agent"] = agent
    response = http.patch(
        f"{ELEVENLABS_BASE}/agents/{agent_id}", headers={**headers, "Content-Type": "application/json"},
        params={"branch_id": branch_id}, json={"conversation_config": conversation}, timeout=20,
    )
    response.raise_for_status()
    checked = _provider_json(http.get(
        f"{ELEVENLABS_BASE}/agents/{agent_id}", headers=headers,
        params={"branch_id": branch_id}, timeout=10,
    ))
    checked_ids = {row.get("id") for row in (checked.get("conversation_config") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base") or []}
    checked_rows = (checked.get("conversation_config") or {}).get("agent", {}).get("prompt", {}).get("knowledge_base") or []
    checked_modes = {row.get("id"): row.get("usage_mode") for row in checked_rows}
    if not {row["id"] for row in documents}.issubset(checked_ids):
        raise ValueError("ElevenLabs branch did not retain the knowledge attachments")
    if any(checked_modes.get(row["id"]) != row.get("usage_mode") for row in documents):
        raise ValueError("ElevenLabs branch did not retain the requested knowledge usage modes")
    return checked_ids


def build_intercom_knowledge(store, business: dict, api_key: str, agent_id: str, http=requests) -> tuple[str, list[dict]]:
    # Intercom calls receive only the current business documents. General
    # Nodemere conversation/recovery/personality files are intentionally not
    # included in the per-call override.
    branch_id, _config = live_branch_configuration(api_key, agent_id, http=http)
    business_documents = sync_business_documents(store, business, api_key, http=http)
    if not business_documents:
        raise ValueError("No business knowledge documents are available for this call")
    if business.get("is_demo"):
        with _business_id_lock:
            rows=(store.table("businesses").select("id").eq("id",business["id"]).eq("is_demo",True)
                  .eq("demo_generation",business["demo_generation"]).eq("demo_state","active").limit(1).execute().data or [])
            if not rows:
                raise ValueError("The demo generation has ended")
            attach_documents_to_branch(api_key, agent_id, branch_id, business_documents, http=http)
    else:
        attach_documents_to_branch(api_key, agent_id, branch_id, business_documents, http=http)
    from .demo import knowledge_key
    _remember_business_knowledge(knowledge_key(business), agent_id, branch_id, business_documents)
    return branch_id, business_documents


def _run_business_knowledge_sync(store, business: dict, api_key: str, agent_ids: tuple[str, ...], reason: str, generation: int) -> None:
    business_id = str(business.get("id"))
    failures = []
    try:
        for agent_id in agent_ids:
            if not agent_id:
                continue
            try:
                build_intercom_knowledge(store, business, api_key, agent_id)
            except Exception:
                failures.append(agent_id)
                logging.exception(
                    "intercom_knowledge.background_sync_agent_failed business_id=%s agent_id=%s generation=%s reason=%s",
                    business_id,
                    agent_id,
                    generation,
                    reason,
                )
        if failures:
            logging.warning(
                "intercom_knowledge.background_sync_partial business_id=%s failed_agents=%s generation=%s reason=%s",
                business_id,
                len(failures),
                generation,
                reason,
            )
        else:
            logging.info(
                "intercom_knowledge.background_sync_ready business_id=%s generation=%s reason=%s",
                business_id,
                generation,
                reason,
            )
    except Exception:
        # A failed refresh must not invalidate the last successful snapshot or
        # prevent a call from using it.
        logging.exception(
            "intercom_knowledge.background_sync_failed business_id=%s generation=%s reason=%s",
            business_id,
            generation,
            reason,
        )
    finally:
        with _business_sync_state_lock:
            _business_sync_running.discard(business_id)
            latest_generation = _business_sync_generation.get(business_id, generation)
            if latest_generation > generation:
                latest_business = dict(_business_sync_businesses.get(business_id) or business)
                latest_agents = _business_sync_agents.get(business_id, agent_ids)
                latest_reason = _business_sync_reasons.get(business_id, "queued change")
                _business_sync_running.add(business_id)
                _business_sync_executor.submit(
                    _run_business_knowledge_sync,
                    store,
                    latest_business,
                    api_key,
                    latest_agents,
                    latest_reason,
                    latest_generation,
                )


def schedule_business_knowledge_sync(
    store,
    business: dict,
    api_key: str,
    agent_ids: list[str] | tuple[str, ...],
    *,
    reason: str = "business information changed",
) -> bool:
    """Queue a deduplicated, non-blocking refresh for a business.

    Calls can request another refresh while one is running. That request is
    recorded as a new generation and runs immediately after the current job,
    preventing a change made during a refresh from being lost.
    """
    if not business or business.get("id") is None or not api_key:
        return False
    normalized_agents = tuple(dict.fromkeys(str(agent_id).strip() for agent_id in agent_ids if str(agent_id or "").strip()))
    if not normalized_agents:
        return False
    business_id = str(business["id"])
    with _business_sync_state_lock:
        generation = _business_sync_generation.get(business_id, 0) + 1
        _business_sync_generation[business_id] = generation
        _business_sync_businesses[business_id] = dict(business)
        _business_sync_agents[business_id] = normalized_agents
        _business_sync_reasons[business_id] = reason
        if business_id in _business_sync_running:
            return True
        _business_sync_running.add(business_id)
    _business_sync_executor.submit(
        _run_business_knowledge_sync,
        store,
        dict(business),
        api_key,
        normalized_agents,
        reason,
        generation,
    )
    return True


def queue_all_business_knowledge_sync(store, api_key: str, agent_ids: list[str] | tuple[str, ...]) -> int:
    """Queue a startup refresh for every business without blocking startup."""
    if not api_key:
        return 0
    rows = store.table("businesses").select("*").limit(5000).execute().data or []
    queued = 0
    for business in rows:
        if schedule_business_knowledge_sync(store, business, api_key, agent_ids, reason="backend startup"):
            queued += 1
    return queued
