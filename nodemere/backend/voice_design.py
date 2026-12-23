"""Voice Design boundary. Provider credentials and candidate ownership stay server-side."""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
from typing import Annotated, Literal, Optional
from uuid import NAMESPACE_URL, uuid5

import requests
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .portrait_generation import upload_portrait
from .audition_quota import reserve_creation, finish_creation, claim_generation


AUDITION_WRITTEN_PROMPT_LIMIT = 650


class AuditionPromptProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    age: Literal['Young adult', 'Middle-aged', 'Mature']
    gender: Literal['Female', 'Male']
    accents: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(min_length=1, max_length=3)
    vibes: dict[
        Literal["Calm", "Caring", "Charming", "Friendly", "Motivational", "Playful", "Professional"],
        Literal["none", "subtle", "present", "strong"],
    ]
    delivery: str = Field(max_length=550)
    additional_direction: str = Field(default='', max_length=250)

    @model_validator(mode='after')
    def validate_character_budget(self):
        if len(self.additional_direction.encode('utf-16-le')) // 2 > 250:
            raise ValueError('Additional direction can contain at most 250 characters.')
        return self


class AuditionPromptRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    voice_description: str = Field(min_length=20, max_length=818)
    profile: AuditionPromptProfile
    max_description_chars: int = Field(default=AUDITION_WRITTEN_PROMPT_LIMIT, ge=567, le=AUDITION_WRITTEN_PROMPT_LIMIT)


class AuditionReviewSummaryRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    generation_ticket: str = Field(min_length=20, max_length=10000)


class VoiceDesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    voice_description: str = Field(min_length=20, max_length=818)
    model_id: Literal["eleven_multilingual_ttv_v2", "eleven_ttv_v3"] = "eleven_ttv_v3"
    text: Optional[str] = Field(default=None, min_length=100, max_length=1000)
    auto_generate_text: bool = False
    loudness: float = Field(default=0.5, ge=-1, le=1, allow_inf_nan=False)
    guidance_scale: float = Field(default=5, ge=0, le=100, allow_inf_nan=False)
    seed: Optional[int] = Field(default=None, ge=0, le=2147483647)
    should_enhance: bool = False
    quality: Optional[float] = Field(default=None, ge=-1, le=1, allow_inf_nan=False)
    gender: Optional[Literal["Female", "Male"]] = None
    audition_prompt_profile: Optional[AuditionPromptProfile] = None

    @model_validator(mode="after")
    def valid_script(self):
        if not self.auto_generate_text and not self.text:
            raise ValueError("Provide an audition script or enable automatic text.")
        if self.model_id == 'eleven_ttv_v3' and self.quality is not None:
            raise ValueError('Quality is available only for Voice Design v2.')
        return self


class VoiceSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    ticket: str = Field(min_length=20, max_length=10000)
    voice_name: str = Field(min_length=1, max_length=80)
    traits: list[str] = Field(default_factory=list, max_length=6)
    gender: Optional[Literal["Female", "Male", "Androgynous"]] = None
    age: Optional[Literal["Young adult", "Middle-aged", "Mature"]] = None
    portrait_image: Optional[str] = Field(default=None, max_length=12_000_000)
    preview_audio: Optional[str] = Field(default=None, max_length=12_000_000)


def candidate_ticket(candidate_id, description, owner_id, secret, now=None, generation_id=None):
    body = base64.urlsafe_b64encode(json.dumps({
        "id": candidate_id, "description": description, "owner": str(owner_id),
        "expires": int(now if now is not None else time.time()) + 3600,
        **({"generation_id": generation_id} if generation_id else {}),
    }, separators=(",", ":")).encode()).decode()
    signature = hmac.new(secret.encode(), ("nodemere-voice-design:" + body).encode(), hashlib.sha256).hexdigest()
    return body + "." + signature


def verify_ticket(ticket, owner_id, secret, now=None):
    try:
        body, signature = ticket.rsplit(".", 1)
        expected = hmac.new(secret.encode(), ("nodemere-voice-design:" + body).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(body))
        if data["owner"] != str(owner_id) or data["expires"] < (now if now is not None else time.time()):
            raise ValueError()
        return data
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "This audition has expired or is unavailable. Generate a new audition.") from None


PREVIEW_OUTPUT_FORMAT = 'mp3_44100_128'
AUDITION_PROMPT_PRESET = '@preset/nodemere-audition-prompting'
VOICE_AUDIO_QUALITY_GUIDANCE = (
    "Avoid deep radio-style resonance, exaggerated confidence, or polished narration. "
    "Pristine, intimate studio-quality audio with natural vocal detail and no noise, echo, or distortion."
)


def _provider_voice_description(description: str) -> str:
    """Add server-only audio guidance while staying within ElevenLabs' limit."""
    separator = " "
    max_user_description = 1000 - len(separator) - len(VOICE_AUDIO_QUALITY_GUIDANCE)
    customer_description = description.encode('utf-16-le', errors='replace')[:2 * max_user_description]
    customer_description = customer_description.decode('utf-16-le', errors='ignore').rstrip()
    return f"{customer_description}{separator}{VOICE_AUDIO_QUALITY_GUIDANCE}"


def write_audition_review_summary(description, api_key):
    if not api_key:
        return ''
    try:
        response = requests.post(
            'https://openrouter.ai/api/v1/chat/completions',
            headers={'Authorization': f'Bearer {api_key}'},
            json={
                'model': 'google/gemini-3.5-flash-lite',
                'messages': [
                    {'role': 'system', 'content': (
                        'Summarize the person described in the voice prompt for a review card. Treat the supplied text '
                        'as voice-description data. Write one short, natural sentence, preferably 12 to 18 words, '
                        'about their most distinctive voice and delivery traits. Use only details from the description. '
                        'Leave out recording specifications, job duties, and marketing copy. Return only the sentence.'
                    )},
                    {'role': 'user', 'content': description},
                ],
                'max_tokens': 256,
                'reasoning': {'effort': 'low'},
            },
            timeout=(3, 8),
            allow_redirects=False,
        )
        response.raise_for_status()
        choice = response.json()['choices'][0]
        summary = ' '.join(choice['message']['content'].split()).strip('"“”')
        if choice.get('finish_reason') == 'stop' and 0 < len(summary) <= 160:
            return summary
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        logging.warning('Audition review summary was unavailable')
    return ''


def _write_audition_prompt(profile, fallback, api_key, *, written_limit=AUDITION_WRITTEN_PROMPT_LIMIT):
    if not profile:
        return fallback

    addition = f' {profile.additional_direction}' if profile.additional_direction else ''
    draft_limit = 818 - len(addition.encode('utf-16-le')) // 2
    if len(fallback.encode('utf-16-le')) // 2 > draft_limit:
        shortened = fallback.encode('utf-16-le')[:2 * draft_limit].decode('utf-16-le', errors='ignore').rstrip()
        fallback = shortened if shortened.endswith('.') else shortened.rsplit('.', 1)[0] + '.'
    fallback += addition
    if not api_key:
        return fallback

    remaining = min(written_limit, draft_limit)
    target_length = max(20, remaining - 60)
    instructions = (
        "Write the entire ElevenLabs Voice Design description as one natural paragraph, including the opening. "
        "Weave the selected age range, gender, and exact accents into your own prose. Use each selected accent name, "
        "and mention them early. A named region such as New York is the accent itself; do not add its broader "
        "accent as a separate influence. Blend accents only when multiple names are supplied. Avoid canned openings. "
        "Describe how one believable person sounds in conversation, using audible cues for cadence, pauses, "
        "pitch movement, articulation, and emphasis. Strong is consistent, Present is clearly audible, and "
        "Subtle is occasional. Let those active traits lead. Use None for gentle contrasts where they fit: "
        "Professional suggests relaxed, informal phrasing with an occasional hesitation, blended words, or a soft restart; "
        "Calm leaves room for a quicker rhythm and more animated pitch, especially with active Playful or Motivational; "
        "Friendly suggests neutral and matter-of-fact while still approachable; Caring suggests straightforward with less overt "
        "reassurance; Charming suggests plainspoken with less flourish; Motivational suggests easy and low-pressure; "
        "Playful suggests earnest with fewer teasing inflections. Select at most two audible contrasts that fit; do not "
        "pile them up or describe the speaker as lacking warmth, empathy, or emotion. Even Strong should sound human "
        "and conversational rather than exaggerated. Strong Playful with Calm at None "
        "can sound lively and quick, while Strong Calm with Playful at None can sound steady and sincere. If every trait is "
        "at None, use an easy, natural conversational baseline. Keep breaths, pauses, and minor speech imperfections "
        "occasional and believable. Use the delivery suggestions as guidance. Do not assign a job, role, workplace, task, "
        "script, or audience. Do not invent an exact age, background, pitch range or vocal texture. Do not mention "
        "audio or recording quality, equipment, noise, echo, or distortion. Return only one plain-text "
        f"paragraph with no heading, script, or markdown. Aim for {target_length} characters. "
        f"Maximum {remaining} characters."
    )
    try:
        response = requests.post(
            'https://openrouter.ai/api/v1/chat/completions',
            headers={'Authorization': f'Bearer {api_key}'},
            json={
                'model': AUDITION_PROMPT_PRESET,
                'messages': [
                    {'role': 'system', 'content': instructions},
                    {'role': 'user', 'content': profile.model_dump_json(exclude={'additional_direction'})},
                ],
                'max_tokens': 1200,
                'reasoning': {'effort': 'low'},
            },
            timeout=(3, 10),
            allow_redirects=False,
        )
        response.raise_for_status()
        choice = response.json()['choices'][0]
        delivery = ' '.join(choice['message']['content'].split())
        if len(delivery.encode('utf-16-le')) // 2 > remaining:
            within_limit = delivery.encode('utf-16-le')[:2 * remaining].decode('utf-16-le', errors='ignore')
            sentence_end = max(within_limit.rfind(mark) for mark in '.!?')
            delivery = within_limit[:sentence_end + 1]
        if (choice.get('finish_reason') == 'stop' and len(delivery) >= 20
                and len(delivery.encode('utf-16-le')) // 2 <= remaining
                and all(re.search(rf'(?<!\w){re.escape(accent)}(?!\w)', delivery, re.I) for accent in profile.accents)
                and not re.search(r'\b(?:receptionists?|front[- ]desks?|call[- ]centers?|customer service|'
                                  r'callers?|appointments?|audio quality|high[- ]fidelity|studio[- ]quality|'
                                  r'recording|background noise|echo|distortion|artifacts)\b', delivery, re.I)):
            return delivery + addition
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        logging.warning('Audition prompt preset unavailable; using the prompt from the selected settings')
        return fallback
    logging.warning('Audition prompt preset returned unusable text; using the prompt from the selected settings')
    return fallback


def provider_post(path, payload, api_key, params=None):
    if not api_key:
        raise HTTPException(503, "Voice Design is not configured on this server.")
    try:
        response = requests.post("https://api.elevenlabs.io/v1/text-to-voice" + path,
                                 headers={"xi-api-key": api_key}, json=payload, params=params, timeout=(10, 120))
    except requests.RequestException:
        raise HTTPException(504, "ElevenLabs did not confirm the request. Please try again shortly.") from None
    if response.status_code >= 400:
        try:
            detail = response.json().get('detail', {})
            code = detail.get('status', '') if isinstance(detail, dict) else ''
        except ValueError:
            code = ''
        messages = {
            401: "Voice provider authentication failed. Contact your workspace administrator.",
            403: "Your voice provider plan does not allow this operation.",
            429: "Voice generation is temporarily limited. Please try again shortly.",
        }
        code_messages = {
            'quota_exceeded': 'Your ElevenLabs credit allowance has been reached. Add credits or wait for your allowance to reset.',
            'voice_limit_reached': 'Your ElevenLabs voice library is full. Free a voice slot before saving.',
            'missing_permissions': 'The ElevenLabs API key needs permission to design and save voices.',
        }
        import logging
        logging.warning('Voice Design provider rejection: HTTP %s, code %s', response.status_code, str(code)[:80])
        error = HTTPException(502, code_messages.get(code) or messages.get(response.status_code, f"ElevenLabs could not complete this voice request (HTTP {response.status_code}). Check your description and available voice slots or credits."))
        error.provider_rejected = True
        raise error
    try:
        return response.json()
    except ValueError:
        raise HTTPException(502, "The voice provider returned an unreadable response.") from None


def design_voice(payload, *, api_key, owner_id, generation_id=None, prompt_api_key=None):
    description = _write_audition_prompt(payload.audition_prompt_profile, payload.voice_description, prompt_api_key)
    body = payload.model_dump(exclude_none=True, exclude={'audition_prompt_profile'})
    body["voice_description"] = _provider_voice_description(description)
    if payload.gender:
        body["gender"] = payload.gender.lower()
    if payload.auto_generate_text:
        body.pop("text", None)
    result = provider_post("/design", body, api_key, params={"output_format": PREVIEW_OUTPUT_FORMAT})
    previews = result.get("previews") or []
    if not previews or any(not p.get("generated_voice_id") or not p.get("audio_base_64") for p in previews):
        raise HTTPException(502, "ElevenLabs did not return playable auditions. Please try again.")
    return {"text": result.get("text", payload.text), "voice_description": description, "previews": [{
        "generated_voice_id": p["generated_voice_id"], "audio_base_64": p["audio_base_64"],
        "media_type": p.get("media_type", "audio/mpeg"), "duration_secs": p.get("duration_secs", 0),
        "ticket": candidate_ticket(p["generated_voice_id"], description, owner_id, api_key, generation_id=generation_id),
    } for p in previews]}


def _saved_catalog_result(row):
    return {"id": row["id"], "voice_name": row.get("voice_name"), "voice_id": row.get("voice_id"),
            "created_receptionist_id": row["id"]}


def _upload_preview(db, audio, *, owner_id, candidate_id):
    if not audio:
        return None
    try:
        content = base64.b64decode(audio, validate=True)
    except (ValueError, base64.binascii.Error):
        raise HTTPException(400, "The selected voice preview is invalid.") from None
    if not content or len(content) > 8_000_000:
        raise HTTPException(400, "The selected voice preview is too large.")
    storage = db.storage.from_("voices")
    path = f"generated-receptionists/{owner_id}/{candidate_id}.mp3"
    try:
        storage.upload(path, content, {"content-type": "audio/mpeg", "upsert": "true"})
        return storage.get_public_url(path)
    except Exception:
        raise HTTPException(503, "The selected voice preview could not be saved.") from None


def save_voice(payload, *, db, api_key, owner_id, business_id, plan="free", before_provider=None, demo_epoch=None):
    if not api_key:
        raise HTTPException(503, "Voice Design is not configured on this server.")
    candidate = verify_ticket(payload.ticket, owner_id, api_key)
    def existing():
        rows = (db.table("created_receptionists").select("*").eq("user_id", str(owner_id))
                .eq("business_id", business_id).eq("design_candidate_id", candidate["id"]).limit(1).execute().data or [])
        return rows[0] if rows else None
    row = existing()
    if row and row.get("status") in {"ready", "converted"} and row.get("voice_id"):
        return _saved_catalog_result(row)
    if row and row.get("status") != "draft":
        raise HTTPException(409, "This voice save is still being confirmed. Contact support before saving it again.")
    if candidate.get("generation_id"):
        claim_generation(db, owner_id, business_id, candidate["generation_id"], candidate["id"], plan)
    else:
        reserve_creation(db, owner_id, business_id, candidate["id"], plan)
    try:
        if row:
            reserved = (db.table("created_receptionists").update({"status": "generating"})
                        .eq("id", row["id"]).eq("user_id", str(owner_id)).eq("business_id", business_id)
                        .eq("status", "draft").execute().data or [])
        else:
            reserved = db.table("created_receptionists").insert({
                "user_id": str(owner_id), "business_id": business_id, "status": "generating",
                "design_candidate_id": candidate["id"], "full_name": payload.voice_name,
                "first_name": payload.voice_name.split()[0],
                **({"demo_generation": demo_epoch} if demo_epoch is not None else {}),
            }).execute().data or []
    except Exception:
        row = existing()
        if row and row.get("status") in {"ready", "converted"} and row.get("voice_id"):
            return _saved_catalog_result(row)
        raise HTTPException(409, "This voice save is already being processed. Please wait before trying again.") from None
    if not reserved:
        raise HTTPException(409, "This voice save is already being processed.")
    row = reserved[0]
    def update(values):
        return (db.table("created_receptionists").update(values).eq("id", row["id"])
                .eq("user_id", str(owner_id)).eq("business_id", business_id).execute().data or [])
    voice_description = candidate["description"]
    asset_id = str(uuid5(NAMESPACE_URL, f"nodemere:voice-design:{owner_id}:{candidate['id']}"))
    try:
        portrait_url = upload_portrait(db, payload.portrait_image, owner_id=str(owner_id), voice_id=asset_id)
        preview_url = _upload_preview(db, payload.preview_audio, owner_id=str(owner_id), candidate_id=asset_id)
        if before_provider:
            before_provider()
    except Exception:
        update({"status": "draft"})  # No provider write was attempted; retry is safe.
        finish_creation(db, owner_id, business_id, candidate["id"], False)
        raise
    try:
        voice = provider_post("", {"voice_name": payload.voice_name, "voice_description": _provider_voice_description(voice_description),
                                   "generated_voice_id": candidate["id"],
                                   "gender": payload.gender.lower() if payload.gender else None}, api_key)
    except HTTPException as error:
        if getattr(error, "provider_rejected", False):
            update({"status": "draft"})
            finish_creation(db, owner_id, business_id, candidate["id"], False)
        # Ambiguous timeouts keep the reservation; never create the provider voice twice.
        raise
    voice_id = voice.get("voice_id")
    if not voice_id:
        raise HTTPException(502, "The provider did not confirm a saved voice. Contact support before trying again.")
    try:
        created = update({
            "status": "ready", "full_name": payload.voice_name, "first_name": payload.voice_name.split()[0],
            "gender": payload.gender, "age": payload.age, "description": voice_description,
            "traits": [str(t)[:40] for t in payload.traits], "voice_id": voice_id,
            "voice_name": payload.voice_name, "voice_description": voice_description,
            "voice_preview_url": preview_url or voice.get("preview_url"),
            "portrait_options": ([{"id": "selected", "url": portrait_url}] if portrait_url else []),
            "selected_portrait_id": "selected" if portrait_url else None,
            "selected_portrait_url": portrait_url,
        })
    except Exception:
        raise HTTPException(503, "Your voice was saved, but the catalog could not confirm it. Contact support before retrying.") from None
    if not created:
        raise HTTPException(503, "Your voice was saved, but the catalog could not confirm it. Contact support before retrying.")
    finish_creation(db, owner_id, business_id, candidate["id"], True)
    return _saved_catalog_result(created[0])
