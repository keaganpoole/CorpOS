"""Read-only preflight for the two ElevenLabs changes needed at release."""

import os
from copy import deepcopy

import requests

from .env_loader import load_project_env


IMMEDIATE = 'Once the objective is clear, say something natural like "Got it, calling him now," use `dispatch_call`, and hang up after dispatching.'
SCHEDULED = (
    'If the user asks for a call at a future date or time, resolve when in the business time zone '
    'and look up the saved customer first. For a relative delay such as "in 10 minutes", send the '
    'whole number in `scheduled_in_minutes`; the backend calculates the exact business-local time. '
    'For a specific date and time, send `scheduled_at`. Never send both. Call `dispatch_call` with `person_id`, '
    '`task_title`, and `repeat` for a recurring request. Keep the mission brief and leave the '
    'customer phone number out of the title and mission. Clarify an ambiguous time. '
    'When the tool returns `scheduled: true`, confirm the date and time that it returned.'
)


def update_dispatch_tool(original):
    config = deepcopy(original)
    url = config["api_schema"]["url"].rstrip("/")
    if config["name"] != "dispatch_call" or url.rsplit("/", 1)[-1].replace("_", "-") != "dispatch-call":
        raise ValueError("Unexpected Intercom dispatch tool.")
    schema = config["api_schema"]["request_body_schema"]
    if not {"mission", "to_phone"}.issubset(schema["required"]):
        raise ValueError("The existing dispatch schema changed.")
    fields = {
        "scheduled_in_minutes": {"type": "integer", "description": "For a relative delay from now, the whole number of minutes. Omit for an immediate call or when using scheduled_at."},
        "scheduled_at": {"type": "string", "description": "Future call date and time in ISO 8601. Without an offset, use the business's local time. Omit entirely for an immediate or relative-delay call."},
        "task_title": {"type": "string", "description": "Short title for a scheduled call, without the customer's phone number. Omit for immediate calls."},
        "repeat": {"type": "string", "description": "For scheduled calls only: once, daily, or weekly. Omit for a one-time call."},
    }
    for name, definition in fields.items():
        schema["properties"][name] = definition
    config["description"] = (
        "Dispatch an outbound call for a specific mission. For a relative delay, supply scheduled_in_minutes; "
        "for a specific future date and time, supply scheduled_at. Include a saved customer's person_id. "
        "Omit scheduling fields for an immediate call."
    )
    return config


def update_dispatch_prompt(original):
    if SCHEDULED in original:
        return original
    if original.count(IMMEDIATE) != 1:
        raise ValueError("The live prompt's call-dispatch instruction changed. Review it before updating.")
    immediate = IMMEDIATE.replace("Once the objective is clear", "For immediate calls, once the objective is clear")
    return original.replace(IMMEDIATE, SCHEDULED + "\n\n" + immediate, 1)


def main():
    load_project_env()
    agent = os.getenv("ELEVENLABS_AGENT_ID_INTERCOM") or os.environ["ELEVENLABS_AGENT_ID_NEST"]
    headers = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
    base = f"https://api.elevenlabs.io/v1/convai/agents/{agent}"
    response = requests.get(f"{base}/branches", headers=headers, timeout=15)
    response.raise_for_status()
    live = [item for item in response.json()["results"] if item.get("current_live_percentage") == 100]
    if len(live) != 1:
        raise ValueError("Expected one live Intercom branch.")
    response = requests.get(base, params={"branch_id": live[0]["id"]}, headers=headers, timeout=15)
    response.raise_for_status()
    prompt = response.json()["conversation_config"]["agent"]["prompt"]
    dispatch = next(item for item in prompt["tools"] if item["name"] == "dispatch_call")
    patched = update_dispatch_tool(dispatch)
    update_dispatch_prompt(prompt["prompt"])
    added = sorted(set(patched["api_schema"]["request_body_schema"]["properties"])
                   - set(dispatch["api_schema"]["request_body_schema"]["properties"]))
    print(f"Intercom scheduling preflight passed. New optional fields: {', '.join(added) or 'none'}.")
    print("Existing immediate call inputs preserved. Prompt change limited to the call dispatch instructions.")


if __name__ == "__main__":
    main()
