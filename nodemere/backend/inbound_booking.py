"""Exact inbound scheduling input and final caller confirmation checks."""
from datetime import date, datetime
import json
import re

def bookable_staff(row):
    """Escalation-only contacts, including the legacy role, do not own slots."""
    return bool(row and row.get("is_active") is True and row.get("staff_type") not in {"transfer_contact", "authorized_representative"})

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

def _matches_slot(q, slot, service_name, staff_name, *, require_service=True):
    try:
        d=date.fromisoformat(str(slot["date"]));time=datetime.strptime(str(slot["time"])[:5],"%H:%M").time()
        month=d.strftime("%B").casefold()
        dp=rf"\b{month}\s+0?{d.day}(?:st|nd|rd|th)?\s*,?\s+{d.year}\b"
        if not (re.search(dp,q) or re.search(rf"(?<!\d){d.isoformat()}(?!\d)",q)):
            return False
        dates=re.findall(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*,?\s+\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b",q)
        times=re.findall(r"(?<![0-9:])\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?![a-z0-9])|(?<![0-9:])\d{2}:\d{2}(?![0-9:])|\b(?:noon|midnight)\b",q)
        if len(dates)!=1 or len(times)!=1:return False
        hr=time.hour%12 or 12; suffix="a" if time.hour<12 else "p"; mn=rf":{time.minute:02d}" if time.minute else r"(?::00)?"
        tp=rf"(?<![0-9:])0?{hr}{mn}\s*{suffix}\.?m\.?(?![a-z0-9])"
        iso=rf"(?<![0-9:]){time.hour:02d}:{time.minute:02d}(?![0-9:])"
        special=(time.hour==12 and time.minute==0 and re.search(r"\bnoon\b",q)) or (time.hour==0 and time.minute==0 and re.search(r"\bmidnight\b",q))
        if not (special or re.search(tp,q) or (not re.search(r"\b[ap]\.?m\.?(?![a-z])",q) and re.search(iso,q))):return False
        def words(v):return " ".join(re.findall(r"\w+",str(v).casefold().replace("&"," and ")))
        text=words(q)
        names = (service_name, staff_name) if require_service else (staff_name,)
        return all(v and re.search(r"\b"+re.escape(words(v))+r"\b",text) for v in names)
    except (ValueError, KeyError, TypeError):return False

def _reply_consistent(a, slot, staff_name):
    """Explicit contradictory dates/times in an affirmative are not consent."""
    try:
        d=date.fromisoformat(str(slot["date"]));t=datetime.strptime(str(slot["time"])[:5],"%H:%M").time()
        months="january|february|march|april|may|june|july|august|september|october|november|december"
        for m in re.finditer(rf"\b({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s+(\d{{4}}))?\b",a):
            if m.group(1)!=d.strftime("%B").casefold() or int(m.group(2))!=d.day or (m.group(3) and int(m.group(3))!=d.year):return False
        if any(v!=d.isoformat() for v in re.findall(r"\b\d{4}-\d{2}-\d{2}\b",a)):return False
        times=re.findall(r"(?<![0-9:])\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?![a-z0-9])|(?<![0-9:])\d{2}:\d{2}(?![0-9:])|\b(?:noon|midnight)\b",a)
        for value in times:
            v=re.sub(r"[.\s]","",value)
            if v=="noon":actual=(12,0)
            elif v=="midnight":actual=(0,0)
            elif v.endswith(("am","pm")):
                suffix=v[-2:];digits=v[:-2].split(":");actual=(int(digits[0])%12+(12 if suffix=="pm" else 0),int(digits[1]) if len(digits)>1 else 0)
            else:
                actual=tuple(map(int,v.split(":")))
            if actual!=(t.hour,t.minute):return False
        # A named different staff member in the affirmative is not equivalent.
        if re.search(r"\bwith\s+(?:another|a different|someone else)\b",a):return False
        if re.search(r"\bwith\s+[a-z]+\b",a) and not re.search(r"\b"+re.escape(str(staff_name).casefold())+r"\b",a) and not re.search(r"\bwith (?:the same|that|no)\b",a):return False
        return True
    except (TypeError,ValueError,KeyError):return False

def confirmed_slot(payload, slot, service_name, staff_name, *, reschedule=False, original=None):
    """Exact readback plus a separate genuine yes. Permit a single strictly
    informational duration clarification between exact offer and explicit
    acceptance, not a changed service/date/staff or ambiguous approval."""
    try:
        raw=payload.get("conversation_history")
        if not isinstance(raw,str) or len(raw)>512000:return False
        h=json.loads(raw)["entries"]
        turns=[(x["role"],x["message"].strip().casefold().replace("’","'")) for x in h if x.get("role") in ("agent","user") and isinstance(x.get("message"),str) and x["message"].strip()]
        # One harmless narration of an already authorized SAME-service/staff
        # move may follow the final yes. Do not skip arbitrary agent turns,
        # changing values, proposed changes, or a new question.
        if reschedule and original and turns and turns[-1][0]=="agent" and original.get("staff_id")==slot.get("staff_id",original.get("staff_id")) and original.get("service_id")==slot.get("service_id",original.get("service_id")):
            narration=turns[-1][1]
            if re.fullmatch(r"(?:i'll|i will) (?:update|move|reschedule) your appointment to .+, keeping (?:the )?service and stylist the same[.!]?",narration) and _reply_consistent(narration,slot,staff_name):
                turns=turns[:-1]
        if not reschedule and turns and turns[-1][0]=="agent" and re.fullmatch(r"(?:i'll|i will|let me) (?:quickly )?(?:check|look up|pull up|retrieve) (?:the )?(?:caller(?:'s)?|your)(?: current)? (?:booking|customer) (?:record|profile|account)[.!]?",turns[-1][1]):
            turns=turns[:-1]
        if len(turns)<2 or turns[-2][0]!="agent" or turns[-1][0]!="user":return False
        q,a=turns[-2][1],turns[-1][1]
        a=re.sub(r"^(?:(?:uh+|um+|hmm+|well|great)[, .!]+)+","",a)
        if reschedule:a=re.sub(r"\b(?:nothing else should change|nothing else changes|no other changes)\b","",a)
        positive=r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|absolutely|correct|that's right|that works|that's fine|that's good|please do|go ahead|sounds good|perfect)\b"
        negative=r"\b(?:no|not|never|don't|can't|cannot|won't|didn't|but|instead|wrong|different|wait|actually)\b"
        action=r"\b(?:book|booking|schedule|reschedule|move|change|confirm|correct|right|sound good|work for you)\w*\b"
        # An agent may answer an informational duration question and append
        # one complete final booking question in the same spoken turn.
        # Only the final QUESTION can authorize a write, not earlier times.
        final_question=re.split(r"(?<=[.!])\s+(?=[a-z])",q)[-1]
        if "?" in final_question and "?" not in a and re.search(action,final_question) and re.match(positive,a) and not re.search(negative,a) and not re.search(r"\b(?:if|though|provided that|as long as)\b",a) and (_matches_slot(q,slot,service_name,staff_name) or _matches_slot(final_question,slot,service_name,staff_name)) and _reply_consistent(a,slot,staff_name):
            return True
        # A replacement offer can state the exact date, start time and staff
        # in the sentence immediately before a booking question. Only accept
        # this shorter question when the caller independently states EVERY
        # exact slot field (including service and year) and explicitly says
        # to book it. A bare yes, a question, or a changed detail is not enough.
        if (not reschedule and "?" in final_question and "?" not in a
                and re.search(r"\b(?:would you like me to book|shall i book|can i book|may i book|should i book)\b", final_question)
                and re.match(positive, a) and re.search(r"\b(?:book|schedule)\b", a)
                and not re.search(negative, a)
                and not re.search(r"\b(?:if|though|provided that|as long as)\b", a)
                and _matches_slot(q, slot, service_name, staff_name, require_service=False)
                and _matches_slot(a, slot, service_name, staff_name)
                and _reply_consistent(a, slot, staff_name)):
            return True
        # Natural reschedule confirmation may contrast the one existing
        # appointment with the intended new slot. Remove only the exact
        # original date/time belonging to the already verified record, and
        # require the caller to explicitly identify the NEW date/time.
        if reschedule and original and "?" in q and "?" not in a and re.match(positive,a) and not re.search(negative,a) and re.search(r"\b(?:move|reschedule|change)\b",q)  :
            old=date.fromisoformat(str(original["date"]));new=date.fromisoformat(str(slot["date"]))
            if old!=new:
                oldt=datetime.strptime(str(original["time"])[:5],"%H:%M").time()
                olddate=rf"(?:\b{old.strftime('%B').casefold()}\s+0?{old.day}(?:st|nd|rd|th)?\s*,?\s+{old.year}\b|(?<!\d){old.isoformat()}(?!\d))"
                oldhr=oldt.hour%12 or 12;oldsuf="a" if oldt.hour<12 else "p";oldmn=rf":{oldt.minute:02d}" if oldt.minute else r"(?::00)?"
                oldtime=rf"(?<!\d){oldhr}{oldmn}\s*{oldsuf}\.?m\.?(?![a-z0-9])"
                if oldt.hour==12 and not oldt.minute:oldtime=rf"(?:{oldtime}|\bnoon\b)"
                if oldt.hour==0 and not oldt.minute:oldtime=rf"(?:{oldtime}|\bmidnight\b)"
                reduced,n=re.subn(olddate+rf"(?:\s+at\s+{oldtime})?","the original appointment",q)
                targetdate=rf"(?:\b{new.strftime('%B').casefold()}\s+0?{new.day}(?:st|nd|rd|th)?(?:\s*,?\s+{new.year})?\b|(?<!\d){new.isoformat()}(?!\d))"
                if n==1 and _matches_slot(reduced,slot,service_name,staff_name) and re.search(targetdate,a) and re.search(r"(?<!\d)\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?|\b(?:noon|midnight)\b",a) and _reply_consistent(a,slot,staff_name):
                    return True
        if len(turns)<4 or reschedule:return False
        (r0,q0),(r1,u1)=turns[-4:-2]
        # Only an unchanged exact BOOKING offer followed by a duration question
        # and an informational answer that asks for booking/fit confirmation.
        if r0!="agent" or r1!="user" or "?" not in q0 or not re.search(r"\bbook(?:ing)?\b",q0) or not _matches_slot(q0,slot,service_name,staff_name):
            return False
        if "?" not in u1 or not re.search(r"\b(?:how long|duration|finish|end|fit|whole service|whole haircut|whole appointment|whole color and cut|before then|before noon)\b",u1):
            return False
        if re.search(r"\b(?:instead|different|change|move|reschedule|another|cancel|don't book|not book|wait|hold off|start at|come at|begin at|arrive at)\b",u1):return False
        if "?" not in q or not re.search(r"\b(?:scheduled for|lasts|takes|finish|run|end)\b",q) or not re.search(r"\b(?:would you like me to book it|would that still work for you|shall i book it|can i book it)\b",q):
            return False
        if re.search(r"\b(?:instead|different|change|move|reschedule|another|cancel|don't|can't|unavailable)\b",q):return False
        # Explicit final booking command, not simply agreement about the duration.
        if "?" in a or not re.search(r"(?:^|[.!?;,]\s+|\b)(?:yes[, ]*please book it|go ahead and book it|please go ahead and book it|please book it)\b",a):return False
        if re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|didn't|instead|wrong|different|wait|actually|if|another|change|reschedule)\b",a):return False
        if "but" in a and not re.search(r"\bbut (?:i think that works|that works|it works)\b",a):return False
        command=re.search(r"\b(?:yes[, ]*please book it|go ahead and book it|please book it)\b",a)
        return bool(command) and _reply_consistent(a[command.end():],slot,staff_name)
    except (ValueError,KeyError,TypeError,IndexError,AttributeError):return False
