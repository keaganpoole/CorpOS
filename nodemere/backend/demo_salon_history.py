"""Fictional salon histories. Stable choices per client, freshly dated on each build."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from random import Random

DAY = timedelta(days=1)
UTC = timezone.utc
POPULATION = 200
DEMO_PRODUCTS = (
    "Hydration Mask", "Curl Cream", "Heat Shield", "Gloss Serum",
    "Lightweight Mousse", "Smoothing Balm", "Scalp Cleanser",
)

FIRST = """Ada Aisha Alina Amari Andre Anika Anton Ari Bea Ben Bianca Caleb Cam Carmen
Casey Celeste Chase Chloe Chris Cody Dani Daphne Devon Drew Elena Emilia Evan Ezra Fatima Finn
Frances Gabe Gia Grace Harper Hazel Henry Iris Isabelle Ivy Jack Jade Jamal Jamie Jess Jonah
Jules Kai Kendra Kenji Kiara Lana Leila Leo Liam Luca Luis Lydia Marcus Mateo Max Mei Micah
Miles Mira Morgan Naomi Nico Noor Nora Omar Owen Paige Parker Pablo Priya Quinn Rafael Remy
Riley Robin Rowan Sabrina Sage Sasha Sean Shiloh Sofia Taylor Tessa Tyler Val Vera Victor
Vivian Wesley Zara Zoe""".split()
LAST = """Abbott Allen Alvarez Banks Bennett Bishop Brown Bryant Campbell Carter Castillo
Cooper Cruz Davis Diaz Evans Foster Flores Ford Francis Garcia Grant Gray Green Gupta Hall
Harris Hart Hassan Hayes Hill Hughes Jackson James Jones Kapoor Kelly Khan Kim King Knight
Lee Lewis Lin Lopez Martin Miller Moore Morgan Murphy Nelson Nguyen Ortiz Patel Perez Perry
Price Reed Robinson Ross Ruiz Santos Shah Singh Smith Stone Sullivan Taylor Thomas Torres
Tran Turner Walker Wang White Wilson Wong Wright Young Zhang""".split()

# Keep the client's stated goal and their home routine together.
GOALS = (
    ("Keep length", "Growing it out for a braid. Show exactly how much would come off before picking up scissors."),
    ("Shape", "Wears glasses. Check how the sides sit with the frames on before calling it done."),
    ("More movement", "Likes movement around the face but needs the front to tuck behind the ears."),
    ("Easy mornings", "Usually has ten minutes before school drop-off. Show one thing that works without a round brush."),
    ("Natural finish", "Air dries most days and wants to see the shape without much product."),
    ("Volume", "Focus on lift at the crown. Heavy oils make the roots fall flat by lunch."),
    ("Low maintenance", "Between shifts there isn't much time for styling. Likes a look that grows out softly."),
    ("Soft finish", "Can feel product on the ends for days. Go light and ask before adding anything else."),
    ("More definition", "Wants definition without a stiff finish. Bring out a mirror for the back too."),
    ("Grow out fringe", "Growing out a short fringe. Please leave the front long enough to pin back."),
    ("Protect ends", "Swims most weeks. Wants to keep the ends from catching under the swim cap."),
    ("Less heat", "Puts the dryer away in summer. Asked for a way to finish at home without heat."),
    ("Work-friendly shape", "Wears a headset all day. Keep the shape comfortable around the ears."),
    ("Hold", "Cycles to work. Wants a style that can be fixed quickly after taking off a helmet."),
    ("Flexibility", "Has to tie everything back in the kitchen at work. Check with a hair tie before finishing."),
    ("Soft edges", "Dislikes a hard part. Likes the edges to fall naturally whichever way the hair is brushed."),
    ("Photo-ready finish", "Works on camera. Watch for flyaways under the lights and avoid a shiny finish."),
    ("Simpler routine", "Travels with carry-on luggage only. Would rather learn a technique than pack another bottle."),
)
PREFERENCES = (
    "Happy to chat at first, then usually reads.", "Use the quieter chair if it's open.",
    "Checks the price before agreeing to extras.", "Show the product label so they can take a picture.",
    "Likes a heads-up before the dryer comes on.", "Bring the hand mirror around twice, especially near the neckline.",
    "Usually has a hard stop for the bus. Confirm the finish time.", "Prefers to skip the head massage.",
    "Runs cold at the sink. Offer a second towel.", "Please explain changes before starting.",
    "Comes in with photos saved on the phone.", "Prefers a dry consultation before going to the sink.",
    "Likes an honest estimate of upkeep.", "Prefers lukewarm water at the basin.",
    "Leave a little extra time to talk through options.", "Likes to see a side view before leaving.",
    "Will take a last-minute opening if there's time to drive in.", "Prefers the station away from the front window.",
    "Often working from the chair. Check before starting a conversation.", "Usually brings a notebook for care instructions.",
)
CALL_NOTES = (
    "If the call goes to voicemail, leave the appointment time slowly.",
    "Usually picks up over lunch. Morning calls go straight to voicemail.",
    "Shares a home phone. Leave just the salon name and callback number.",
    "Ask about the work rota before offering a return date.",
    "Best reached after the school run.", "Call twice only if the appointment time has changed.",
    "Prefers to call back after checking the family calendar.",
    "If running behind, call before they leave home. It's a 40-minute drive.",
    "Generally answers on the way home from work.", "Doesn't check voicemail often. Try again after four.",
    "Ask whether a ride is arranged before moving a booking.",
    "Can usually fill a cancellation with an hour's notice by phone.",
    "Read the day of the week back with the date.", "Prefers a quick call the afternoon before a visit.",
    "Call after noon on weekdays. Works nights.", "Will call in when the next shift list is posted.",
)

# Fictional, varied, concise notes inspired by the polished salon CRM. They are
# independent of the business's real customers and avoid inventing its policies.
POLISHED_NOTES = (
    "Has difficulty hearing high-pitched voices. Speak clearly and face the client.",
    "Interested in participating in a salon-sponsored community event.",
    "Interested in a complete makeover but nervous about making permanent changes.",
    "Owns a bridal boutique and often works weekends.",
    "Has a sensitive neck and appreciates a little extra support at the sink.",
    "Has recommended the salon to friends and local colleagues.",
    "Owns a wedding planning business and sometimes asks about bridal appointments.",
    "Asked whether the salon supports local school fundraisers.",
    "Feels dizzy when reclining too far. Check the chair position first.",
    "Previously had a cut elsewhere without confirming the length. Show the plan first.",
    "Runs a local photography business and often books around events.",
    "Prefers to know before anyone touches their hair.",
    "Recently retired and has more flexibility during the week.",
    "Asked about privacy for clients who wear head coverings.",
    "Interested in a consultation about transitioning away from chemical treatments.",
    "Offered to introduce the team to a local chamber of commerce contact.",
    "Several family members also come to the salon.",
    "Interested in learning more about caring for textured hair at home.",
    "Previously asked whether there is a loyalty program.",
    "Would like to recommend the salon to an employer's event team.",
    "Nervous about losing length after an earlier haircut elsewhere.",
    "Asked whether a larger bridal party could be accommodated.",
    "Needs a little extra time to explain what they want.",
    "Left detailed positive feedback about a previous visit.",
    "Finds it difficult to sit for a long time without a short break.",
    "Offered to introduce the salon to a local photographer.",
    "Has a public social media following and occasionally shares local businesses.",
    "A family member is also interested in booking a service.",
    "Does not want photos published online. Ask before taking any pictures.",
    "Usually checks the price before agreeing to add-ons.",
    "Works nights and prefers calls after noon.",
    "Planning a graduation and asked about a simple special-occasion style.",
    "Uses a wheelchair; confirm the station has room before arrival.",
    "Likes to read during the appointment after a quick consultation.",
    "Has a long commute and appreciates a call if the team is running behind.",
    "Brings reference photos but prefers a realistic discussion about upkeep.",
    "Asked for a quieter spot away from the front window when available.",
    "Likes to see the side and back with a hand mirror before leaving.",
    "Has a tight schedule on school days and likes an estimate of finish time.",
    "Interested in a lower-maintenance routine between visits.",
    "Sensitive to strong fragrances; discuss product choices first.",
    "Prefers a dry consultation before going to the sink.",
    "Travels frequently and may call to move appointments around work.",
    "Would like a heads-up before the dryer is turned on.",
    "Asked about booking for a family member who is new to the area.",
    "Appreciates being shown the product label for future reference.",
    "Likes to bring a notebook for care instructions.",
    "Usually takes the bus and needs to leave promptly after the visit.",
    "Interested in seasonal changes but wants to keep home styling simple.",
    "Would like the stylist to explain each step before trying something new.",
)

POLISHED_EXTRA = (
    "Prefers a quick call when an opening becomes available.",
    "Usually books around a changing work schedule.",
    "Likes time to consider options before deciding.",
    "May bring a photo to the next consultation.",
)


def polished_note(index):
    """Give each fictional client a short, useful note with varied context."""
    primary = POLISHED_NOTES[index % len(POLISHED_NOTES)]
    cycle = index // len(POLISHED_NOTES)
    return primary if cycle == 0 else primary + " " + POLISHED_EXTRA[(cycle - 1) % len(POLISHED_EXTRA)]


def profiles(core):
    rng = Random("salon-v2:people")
    names = rng.sample([(a, b) for a in FIRST for b in LAST], POPULATION - len(core))
    yield from core
    for first, last in names:
        goal, note = rng.choice(GOALS)
        yield f"{first} {last}", rng.choice(("Straight", "Wavy", "Curly", "Coily")), goal, note


def profile_rng(ref):
    """Stable independent random stream for fictional per-person details."""
    return Random("salon-v3:profile:" + str(ref))


def since(today):
    year, month = divmod(today.year * 12 + today.month - 1 - 18, 12)
    return date(year, month + 1, min(today.day, monthrange(year, month + 1)[1]))


def _targets(index, core_count, rng, span):
    """Separate loyal, occasional, lapsed and first-visit customers."""
    if index <= core_count:
        count, end = rng.randint(4, 9), rng.randint(65, 92)
    elif index <= 44:
        count, end = rng.randint(14, 18), rng.randint(2, 33)
    elif index <= 109:
        count, end = rng.randint(9, 13), rng.randint(1, 65)
    elif index <= 154:
        count, end = rng.randint(4, 8), rng.randint(9, 112)
    elif index <= 179:
        count, end = rng.randint(2, 4), rng.randint(110, 280)
    elif index > 190:
        return [-rng.randint(1, 12)]
    else:
        return [-rng.randint(1, span)]
    start = min(span - rng.randrange(42), end + (count - 1) * rng.randint(35, 72))
    step = (start - end) / (count - 1)
    targets = [round(-start + n * step) for n in range(count)]
    if core_count < index <= 109 and end >= 12 and rng.random() < .52:
        targets.append(rng.randint(2, 24))
    return targets


MISSED = (
    ("Work schedule", "My shift changed and I completely lost track of time."),
    ("Work schedule", "The meeting ran over. By the time I got out it was too late."),
    ("Childcare", "My sitter had to go home early and I couldn't find a backup."),
    ("Transportation", "I missed the connection and the next bus wasn't for another hour."),
    ("Date mix-up", "I put it down for next week. That's on me."),
    ("Transportation", "The car wouldn't start and I left my phone in the house."),
    ("Family emergency", "I had to pick up a family member unexpectedly."),
    ("Date mix-up", "I wrote the right day but the wrong time on the fridge."),
)
CANCELLED = (
    ("Work schedule", "I got called in to cover a shift."),
    ("Travel", "My flight home was pushed back a day."),
    ("Childcare", "School is closing early and I'm on pickup duty."),
    ("Personal", "Something came up. I'd rather call back to book another time."),
    ("Budget", "I need to put it off until payday."),
    ("Schedule conflict", "I double-booked myself with an appointment across town."),
)
VISIT_NOTES = (
    "Check how it sits once dry.", "Asked for the care steps again before leaving.",
    "Brought a reference picture.", "Checked the back with a second mirror.",
    "Discussed upkeep between visits.", "Kept the finish light.",
    "Client wanted to compare two options before starting.", "Reviewed the plan together at the chair.",
    "Asked how to protect the finish overnight.", "Went over timing at check-in.",
)


def schedule(calendar, people, core_count):
    archive = defaultdict(list)
    moves = []
    today = calendar.now.date()
    span = (today - since(today)).days
    skipped = 0
    # A local random stream per person keeps unrelated profiles stable on restore.
    for index, (ref, person) in enumerate(people.items(), 1):
        rng = Random("salon-v2:visits:" + ref)
        targets = _targets(index, core_count, rng, span)
        favorite = rng.choices(calendar.offerings, weights=[1 / (i + 1) ** .6
                               for i in range(len(calendar.offerings))])[0]
        for n, target in enumerate(targets):
            # Move dates within a bounded window. Holiday demand and weekends
            # pull some visits away from quieter weeks without overriding hours.
            offsets = [d for d in range(target - 8, target + 9)
                       if -span <= d <= 28 and (d >= 2 if target > 0 else d <= -1)]
            def priority(offset):
                day = today + offset * DAY
                demand = {1: .55, 6: 1.2, 11: 1.4, 12: 1.8}.get(day.month, 1)
                return rng.random() * demand * (1.35 if day.weekday() in (4, 5) else 1)
            offsets.sort(key=priority, reverse=True)
            preferred = favorite if rng.random() < .72 else rng.choice(calendar.offerings)
            row = calendar.book(f"archive:{ref}:{n}", ref, offsets, preferred=preferred, optional=True)
            if not row:
                skipped += 1
                continue
            archive[ref].append(row)
            start = datetime.fromisoformat(row["date"] + "T" + row["time"]).replace(tzinfo=calendar.now.tzinfo)
            lead = rng.randint(2, 19)
            created = min(start - lead * DAY, calendar.now - rng.randint(1, 5) * DAY)
            row["created_at"] = created.astimezone(UTC).isoformat()
            if target > 0:
                row.update(status=rng.choice(("pending", "confirmed")), updated_at=row["created_at"],
                           notes=person["notes"])
                continue
            # A few clients have recurring difficulties. Morning visits are
            # a little more vulnerable to missed connections and shift changes.
            risk = .16 if index % 13 == 0 else .032
            roll = rng.random()
            if roll < risk + (.035 if start.hour < 11 else 0):
                row.update(status="missed", notes="Did not arrive. No reason recorded.")
            elif roll < risk + .12:
                row.update(status="cancelled", notes="Cancelled before the appointment.",
                           updated_at=(start - DAY).astimezone(UTC).isoformat())
            else:
                row["notes"] = rng.choice(VISIT_NOTES)
                if (index <= 154 and rng.random() < .026 and start.date() >= since(today) + 10 * DAY
                        and row["service_id"] == preferred.service_id and row["staff_id"] == preferred.staff_id):
                    offset = (start.date() - today).days
                    old = calendar.book(f"move:{ref}:{n}", ref, range(offset - 7, offset - 2),
                                        only=preferred, status="cancelled", optional=True)
                    if old:
                        moves.append((old, row))
                        archive[ref].remove(row)
    if skipped:
        calendar.warnings.append(f"Skipped {skipped} visits because no suitable time was available.")
    return archive, moves


# One-off stories are never reused within a salon. The note is written in
# the front desk's voice and the caller describes the same event in their own.
STORIES = (
    ("Service recovery", "Chair opened 35 minutes late. Client missed a train and left a poor review. Front desk apologized. Call ahead about delays.",
     "I already put this in my review, but I missed my train because you were running so late.",
     "I'm sorry we kept you waiting. I'll flag the delay for the manager and ask the desk to call ahead next time."),
    ("Compliment", "Child visiting with parent was afraid of the dryer. Showing the cool setting on a doll helped. Family asked us to thank the team.",
     "My little one used to cry at the sound of a dryer. Now the doll gets a blowout every morning.",
     "That's lovely. I'll pass that along and make a note about the doll for next time."),
    ("Referral", "Sent two coworkers our way after a presentation. They may call separately. Don't share the client's appointment details.",
     "Two people stopped me after my talk to ask where I get my hair done. I gave them your number.",
     "Thank you for recommending us. They can call whenever they're ready."),
    ("Lost property", "Left a green scarf at the wash station. Matched the embroidered initials by phone and held it at the desk for pickup.",
     "Did anyone turn in a green scarf with my initials? I think I left it by the sink.",
     "Yes, we matched the initials. I'll put it in a bag at reception for you."),
    ("Concern", "Client felt rushed at checkout and didn't understand the product recommendation. Asked for a simpler explanation before buying anything.",
     "I felt a bit rushed out. I got home with three names written down and no idea which one I actually need.",
     "I'm sorry that wasn't clear. I'll ask the stylist to walk you through one option at a time."),
    ("Compliment", "Walked in soaked from the rain. Really appreciated the spare sweatshirt while the jacket dried. Asked for a thank-you to be passed on.",
     "I wanted to thank whoever dug out that sweatshirt. I would have been freezing the whole time.",
     "I'll make sure the team hears that. I'm glad we could help."),
    ("Preference noted", "Mirror lights were uncomfortable. Use a side station with natural light when available.",
     "Could I sit by the window next time? The lights over the middle mirror were a bit much.",
     "I'll put a window seat preference on your profile so the desk can check when you book."),
    ("Follow-up", "Power flickered halfway through the visit. Team finished by the window. Client was happy with how it turned out in daylight.",
     "I was worried when the lights went out. I just saw the pictures and it looks so good outside.",
     "Glad you liked it. I'll pass the feedback on to the team."),
    ("Concern", "Music made the consultation hard to hear. Repeat the agreed plan before starting. Client declined a manager callback.",
     "I could barely hear the conversation over the music. I don't need a manager to call, just wanted you to know.",
     "Thanks for telling us. I'll note the volume issue and that you don't need a call back."),
    ("Compliment", "Found a handwritten care card in the bag. Client said the drawings helped more than a video and asked for the same format next time.",
     "The little drawings on the card actually made sense to me. Can I get that again?",
     "Of course, I'll note that you like illustrated instructions."),
    ("Service recovery", "Front desk mixed up two guests with the same first name. Sorted it out before service. Confirm last name on arrival.",
     "There were two of us with the same name. We nearly swapped chairs. Can you check the last name next time?",
     "I'm sorry for the mix-up. I'll make a note to confirm both names at check-in."),
    ("Referral", "Gave our number to a sibling after seeing the family reunion pictures. Keep each family member on a separate record.",
     "My sister wants to come in after seeing the reunion photos. Should she call on her own?",
     "Yes, please have her call so we can set up her own profile."),
    ("Concern", "Client was surprised by the final total. Asked for the cost to be read back before future extras. No refund requested.",
     "The total surprised me. I don't want anything back. I just want to know what it costs before I say yes.",
     "I understand. I'll flag that you'd like the price confirmed before any extras."),
    ("Compliment", "Team helped pin a loose veil before a courthouse wedding. Client offered to bring in a print for the staff room.",
     "We made it to the courthouse on time. The veil didn't move once. Can I bring you a picture?",
     "We'd love to see it. Congratulations and thanks for calling."),
    ("Preference noted", "Client's child got nervous watching another appointment and wanted to leave. Next family visit should start with a look around before sitting down.",
     "My son was fine until he saw the clippers. Could we let him look around first next time?",
     "Absolutely. I'll note that a slow introduction would help. There's no need to rush him."),
    ("Follow-up", "Client rang about a missing earring, then found it inside a folded collar while still on the call. No search needed.",
     "I thought I lost an earring at the salon. Wait, I can feel it in my collar. Sorry about that!",
     "I'm glad you found it. No trouble at all."),
    ("Compliment", "Guest was running late after a minor traffic collision. Grateful the desk found time to finish the visit without rushing.",
     "Thank you for fitting me in after that fender bender. I was pretty shaken up when I got there.",
     "I'm glad you made it in safely. I'll let the desk know you appreciated it."),
    ("Concern", "Coat was returned with a damp sleeve. Client wanted the hooks near the sink checked. No replacement requested.",
     "My coat sleeve was wet when I left. You might want to move the hooks away from the sink.",
     "Sorry about your coat. I'll ask the desk to check where the coats are hanging."),
    ("Preference noted", "Client loved the result but does not want before-and-after pictures taken. Check this note before bringing out a camera.",
     "I love how it looks, but I'd rather skip photos altogether in future.",
     "Understood. I'll add that to your preferences."),
    ("Compliment", "Stayed after the visit to help a guest find a misplaced bus pass. Client called to say the driver waited and both got home.",
     "We found the bus pass under the mat. We both caught the bus! Tell the receptionist thanks for looking.",
     "That's great news. I'll let reception know."),
    ("Service recovery", "Booking time was read back incorrectly on the phone. Client arrived early. Desk apologized and agreed to repeat the weekday and time.",
     "I sat for half an hour because I was given the wrong time over the phone.",
     "I'm sorry about the wait. I'll ask the desk to repeat both the day and the time when confirming."),
    ("Compliment", "Client recognized the song from a first dance. Asked the team for the name of the cover artist.",
     "The last song before I left was our wedding song, but it was a different singer. Could you find out who?",
     "I'll ask the team to check the playlist. I can't promise we'll find it, but we can try."),
    ("Follow-up", "Client tried the suggested routine after a swim and reported it took half as long to get ready.",
     "I tried that trick after swimming. It actually cut my morning routine in half.",
     "That's good to hear. I'll let the stylist know it worked for you."),
    ("Concern", "Guest asked for a quieter handoff at the desk after a private conversation was repeated within earshot of others.",
     "I'd prefer to discuss things at the chair. It was awkward having to repeat it in front of the line.",
     "I'm sorry that happened. I'll ask the team to keep the conversation at the chair."),
)


STORY_OUTCOMES = {s[0] for s in STORIES}


def _review(calendar, add, ref, row, story, rng):
    outcome, detail, question, response = story
    visit = calendar.description(row)
    row["notes"] += " " + detail
    return add("review:" + row["id"], date.fromisoformat(row["date"]) + DAY, rng.randint(10, 16),
               rng.randrange(60), ref, outcome, f"{visit}. {detail}", question, response,
               booking=row, seconds=rng.randint(47, 95),
               exchange=(("agent", f"Was this the visit for {visit}?"), ("user", "Yes, that's the one.")),
               closing=rng.choice(("Thanks for listening.", "Okay, that's all I needed.", "Thanks for taking my call.")))


def _exception(calendar, add, ref, row, rng):
    missed = row["status"] == "missed"
    visit = calendar.description(row)
    day = date.fromisoformat(row["date"])
    reason, quote = rng.choice(MISSED if missed else CANCELLED)
    if missed:
        summary = f"Missed {visit}. {reason}. {quote}"
        question = "I'm sorry I didn't make it in yesterday. " + quote
        reply = f"Thanks for letting us know. I've made a note on the missed visit for {visit}."
        outcome = "Missed visit follow-up"
    else:
        summary = f"Cancelled {visit}. {reason}. {quote}"
        question = "I need to cancel tomorrow's visit. " + quote
        reply = f"I've cancelled {visit}. You can call back when you know what works."
        outcome = "Cancelled"
    stamp = add("change:" + row["id"], day + DAY if missed else day - DAY, rng.randint(9, 17),
                rng.randrange(60), ref, outcome, summary, question, reply, booking=row,
                seconds=rng.randint(31, 63), closing=rng.choice(("Thanks for understanding.", "All right, thanks.", "I appreciate it.")))
    row.update(updated_at=stamp, notes=f"{outcome}. {reason}. Caller said, “{quote}”")


def _routine(calendar, add, ref, row, rng):
    from .main import get_business_schedule_for_date

    visit = calendar.description(row)
    day = date.fromisoformat(row["date"])
    after = day + DAY
    if rng.random() < .32:
        service = calendar.services[row["service_id"]]["name"]
        question = rng.choice(("I'd like to book ", "Do you have room for ", "Can you fit me in for "))
        stamp = add("book:" + row["id"], day - rng.randint(2, 16) * DAY, rng.randint(9, 17),
                    rng.randrange(60), ref, "Booked", f"Booked {visit}.", question + service + "?",
                    f"You're booked for {visit}.", booking=row, seconds=rng.randint(45, 84),
                    exchange=(("agent", f"I have {visit}. How does that sound?"),
                              ("user", rng.choice(("That works.", "Yes, please book it.", "I can make that.")))),
                    closing=rng.choice(("Thanks, see you then.", "Great, I'll put it on my calendar.")))
        row["created_at"] = stamp
        return
    if rng.random() < .48 and after.isoformat() not in calendar.closed_dates:
        hours = get_business_schedule_for_date(calendar.business, after.isoformat(), layer="outbound")
        low, high = (max(720, hours["start_minutes"]), min(1080, hours["end_minutes"])) if hours else (720, 1020)
        if (not hours or hours["enabled"]) and high - low >= 2:
            minute = rng.randrange(low, high - 1)
            comment = rng.choice((
                "It held up really well even after I slept on it.", "I liked it. I just need more practice at home.",
                "Everything was fine. I'm walking into work so I can't talk long.",
                "The dry time is much better. I'll call when I know my next day off.",
                "I liked the result but needed a little more time to ask questions.",
                "It looked good in the photos. Please thank the team.", "The front took some getting used to, but I like it now.",
                "I'd like to go over the upkeep again when I'm back in.", "Everyone was lovely. Parking was a bit tricky.",
                "Happy with the visit. I'd prefer an earlier time next time.",
            ))
            add("follow:" + row["id"], after, minute // 60, minute % 60, ref, "Check-in",
                f"{visit}. {comment}", f"How did everything go with {visit}?", comment,
                booking=row, outgoing=True, seconds=rng.randint(27, 57))
            return
    question = rng.choice((
        "I'm filling out my work calendar. When am I due in?", "Can you check who I'm booked with?",
        "I think I wrote the time down wrong. Can you read it back?", "Could you check my appointment for me?",
        "I'm sorting out a ride. What time am I expected?", "Just making sure my appointment is still on.",
        "I lost the appointment card. Can you look me up?", "Can I double-check the day and the time?",
    ))
    row["notes"] += " Client called to confirm."
    add("confirm:" + row["id"], day - DAY, rng.randint(9, 17), rng.randrange(60), ref,
        "Confirmed", f"Confirmed {visit}.", question, rng.choice(("You're all set for ", "I have you down for ",
        "I see your booking for ")) + visit + ".", booking=row, seconds=rng.randint(23, 58),
        closing=rng.choice(("Great, see you then.", "Thanks. I've got it written down now.", "Okay, that's what I thought.")))


def annotate(calendar, people, calls, add):
    """Create dated calls from actual visits, then write CRM notes from both."""
    rng = Random("salon-v2:events")
    cutoff = (calendar.now.date() - 2 * DAY).isoformat()
    completed, changes = [], []
    for old, new in calendar.moves:
        before, after = calendar.description(old), calendar.description(new)
        reason = rng.choice(("My ride fell through.", "I have to work late.", "My plans changed.",
                             "I need to be out of town.", "I have a school conference."))
        stamp = add("move:" + old["id"], date.fromisoformat(old["date"]) - DAY, rng.randint(9, 17),
                    rng.randrange(60), old["person_ref"], "Rescheduled", f"Moved {before} to {after}. {reason}",
                    reason + " Can we move my appointment?", f"I've moved you to {after}.",
                    exchange=(("agent", f"I see {before}. Would {after} work better?"),
                              ("user", "Yes, please keep me with the same stylist.")),
                    booking=new, seconds=rng.randint(50, 88))
        old.update(updated_at=stamp, notes=f"Rescheduled to {after}. Caller said, “{reason}”")
        new.update(created_at=stamp, notes=f"Moved from {before}. " + new["notes"])
    # Spread unusual experiences around the roster. Keep some concerns
    # on the last visit so we don't always imply a successful recovery.
    clients = list(calendar.archive)
    rng.shuffle(clients)
    stories = iter(STORIES)
    for ref in clients:
        rows = calendar.archive[ref]
        visits = sorted((r for r in rows if r["date"] <= cutoff and r["status"] == "completed"),
                        key=lambda r: r["date"])
        changes.extend(r for r in rows if r["date"] <= cutoff and r["status"] in ("cancelled", "missed"))
        if visits:
            story = next(stories, None)
            if story:
                row = visits.pop(-1 if story[0] == "Concern" else rng.randrange(len(visits)))
                _review(calendar, add, ref, row, story, rng)
                if story[0] == "Service recovery":
                    next_visit = next((r for r in visits if r["date"] > row["date"]), None)
                    if next_visit:
                        next_visit["notes"] += " Desk checked in about the previous visit. Client appreciated the follow-up."
        completed.extend(visits)

    # Unknown reasons remain unknown. Do not attribute every absence to a cause.
    rng.shuffle(changes)
    for row in changes[:min(105, round(.62 * len(changes)))]:
        _exception(calendar, add, row["person_ref"], row, rng)
    rng.shuffle(completed)
    for row in completed[:max(0, 400 - len(calls))]:
        _routine(calendar, add, row["person_ref"], row, rng)

    visits_by_ref, calls_by_ref = defaultdict(list), defaultdict(list)
    for row in calendar.rows:
        visits_by_ref[row["person_ref"]].append(row)
    for call in sorted(calls, key=lambda c: c["started_at"]):
        calls_by_ref[call["person_ref"]].append(call)
    for ref, person in people.items():
        visits = visits_by_ref[ref]
        logs = calls_by_ref[ref]
        completed = sorted((r for r in visits if r["status"] == "completed"), key=lambda r: (r["date"], r["time"]))
        fields = person.setdefault("custom_fields", {})
        if completed:
            field_rng = profile_rng(ref)
            field_rng.choice((None, "light", "light", "full"))
            fields["custom_products_last_visit"] = field_rng.sample(DEMO_PRODUCTS, field_rng.choice((1, 1, 2)))
            keratin = [r for r in completed if "keratin" in calendar.services[r["service_id"]]["name"].casefold()]
            if keratin:
                fields["custom_last_keratin_treatment"] = keratin[-1]["date"]
        dates = [datetime.fromisoformat(r["created_at"]) for r in visits]
        dates.extend(datetime.fromisoformat(c["started_at"]) for c in logs)
        first = min(dates, default=calendar.now)
        lead = rng.randint(60, 1100) if len(visits) >= 12 else rng.randint(0, 6)
        person["created_at"] = (first - lead * DAY).astimezone(UTC).isoformat()
        person["notes"] = _notes(calendar, person, visits, logs, Random("salon-v2:notes:" + ref))
        if fields.get("custom_last_keratin_treatment"):
            person["notes"] += f"\nLast recorded keratin service: {fields['custom_last_keratin_treatment']}."


def _notes(calendar, person, visits, logs, rng):
    completed = [r for r in visits if r["status"] == "completed"]
    details = [person["notes"], rng.choice(PREFERENCES), rng.choice(CALL_NOTES)]
    rng.shuffle(details)
    if completed:
        last = completed[-1]
        if len(completed) >= 12:
            details.append(f"Longtime regular. {len(completed)} completed visits since {completed[0]['date']}.")
        elif len(completed) == 1:
            details.append("One completed visit on file.")
        details.append(rng.choice(("Last in for ", "Most recent visit was ", "Last service here was "))
                       + calendar.description(last) + ".")
    elif not visits:
        details.append("Intake only. No suitable appointment found yet.")
    else:
        details.append("No completed visit on file yet. Check the calendar before offering a return visit.")

    # Surface exceptional calls even if a routine confirmation came later.
    special = [c for c in logs if c["outcome"] in STORY_OUTCOMES]
    changes = [c for c in logs if c["outcome"] in ("Missed visit follow-up", "Rescheduled")]
    selected = special[-1:] or changes[-1:] or logs[-1:]
    if selected:
        call = selected[0]
        when = datetime.fromisoformat(call["started_at"]).astimezone(calendar.now.tzinfo).date()
        summary = call["summary"].split(": ", 1)[1]
        if completed and call["appointment_id"] == completed[-1]["id"]:
            summary = summary.removeprefix(calendar.description(completed[-1]) + ". ")
            if call["outcome"] in ("Confirmed", "Booked"):
                summary = "Client confirmed the time." if call["outcome"] == "Confirmed" else "Booked with the front desk."
        details.append(f"{when} · {'Outgoing' if call['direction'] == 'outgoing' else 'Incoming'} call. {summary}")
        if call["outcome"] in ("Concern", "Service recovery"):
            later = next((r for r in completed if r["date"] > when.isoformat()), None)
            details.append(f"Returned on {later['date']}." if later else "No completed return visit since the call.")
    elif completed:
        details.append(completed[-1]["notes"])
    missed = [r for r in visits if r["status"] == "missed"]
    if len(missed) > 1:
        details.append(f"{len(missed)} missed visits, most recently {missed[-1]['date']}. Confirm timing by phone.")
    elif len(completed) >= 5:
        favorites = [calendar.staff[v["staff_id"]]["full_name"] for v in completed]
        if favorites.count(favorites[-1]) >= len(favorites) * .75:
            details.append(f"Usually sees {favorites[-1]}. Check before switching stylists.")
        elif len(completed) >= 10 and not any(v["status"] in ("pending", "confirmed") for v in visits):
            details.append("Nothing on the books right now. Ask about the next visit if they call.")
    if len(details) >= 5 and rng.random() < .6:
        return " ".join(details[:3]) + "\n" + " ".join(details[3:])
    return " ".join(details)
