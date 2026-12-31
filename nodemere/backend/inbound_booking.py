"""Exact inbound scheduling input and final caller confirmation checks."""
from datetime import date, datetime
import json
import re

def exact_fields(values, *, require_time=True):
    d = str(values.get("date") or "")
    t = str(values.get("time") or "")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            return False
        date.fromisoformat(d)
        if require_time or t:
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t):
                return False
        duration = values.get("duration")
        return not isinstance(duration, bool) and float(duration).is_integer() and 1 <= int(duration) <= 1440
    except (TypeError, ValueError, OverflowError):
        return False

def future_slot(values, now):
    try:
        d = date.fromisoformat(str(values["date"]))
        if not values.get("time"):
            return d >= now.date()
        return datetime.fromisoformat(f"{values['date']}T{values['time']}") > now.replace(tzinfo=None)
    except (ValueError, KeyError, TypeError):
        return False

def confirmed_slot(payload, slot, service_name, staff_name, *, reschedule=False):
    """Exact date/time/service/staff readback plus a separate genuine yes.
    The caller may confirm an informationally complete question naturally;
    contradictory/changed replies fail closed.
    """
    try:
        raw = payload.get("conversation_history")
        if not isinstance(raw, str) or len(raw) > 512000:
            return False
        h = json.loads(raw)["entries"]
        turns = [(x["role"],x["message"].strip().casefold().replace("’","'")) for x in h
                 if x.get("role") in ("agent","user") and isinstance(x.get("message"),str) and x["message"].strip()]
        if len(turns)<2 or turns[-2][0]!="agent" or turns[-1][0]!="user":
            return False
        q,a=turns[-2][1],turns[-1][1]
        a=re.sub(r"^(?:(?:uh+|um+|hmm+|well)[, .!]+)+","",a)
        if "?" not in q or not re.match(r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|absolutely|correct|that's right|please do|go ahead|sounds good|perfect)\b",a):
            return False
        if re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|didn't|but|instead|wrong|different|wait|actually)\b",a):
            return False
        if not re.search(r"\b(?:book|booking|schedule|reschedule|move|change|confirm|correct|right|sound good|work for you)\w*\b",q):
            return False
        d=date.fromisoformat(str(slot["date"]));time=datetime.strptime(str(slot["time"])[:5],"%H:%M").time()
        month=d.strftime("%B").casefold()
        dp=rf"\b{month}\s+0?{d.day}(?:st|nd|rd|th)?\s*,?\s+{d.year}\b"
        if not (re.search(dp,q) or re.search(rf"(?<!\d){d.isoformat()}(?!\d)",q)):
            return False
        # Confirmation must contain one unambiguous resolved DATE and TIME.
        dates=re.findall(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*,?\s+\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b",q)
        times=re.findall(r"(?<![0-9:])\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?![a-z0-9])|(?<![0-9:])\d{2}:\d{2}(?![0-9:])|\b(?:noon|midnight)\b",q)
        if len(dates)!=1 or len(times)!=1:
            return False
        hr=time.hour%12 or 12; suffix="a" if time.hour<12 else "p"
        mn=rf":{time.minute:02d}" if time.minute else r"(?::00)?"
        tp=rf"(?<![0-9:])0?{hr}{mn}\s*{suffix}\.?m\.?(?![a-z0-9])"
        iso=rf"(?<![0-9:]){time.hour:02d}:{time.minute:02d}(?![0-9:])"
        special = (time.hour==12 and time.minute==0 and re.search(r"\bnoon\b",q)) or (time.hour==0 and time.minute==0 and re.search(r"\bmidnight\b",q))
        if not (special or re.search(tp,q) or (not re.search(r"\b[ap]\.?m\.?(?![a-z])",q) and re.search(iso,q))):
            return False
        def words(v):return " ".join(re.findall(r"\w+",str(v).casefold().replace("&"," and ")))
        text=words(q)
        if not service_name or not staff_name:
            return False
        return all(re.search(r"\b"+re.escape(words(v))+r"\b",text) for v in (service_name,staff_name))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return False
