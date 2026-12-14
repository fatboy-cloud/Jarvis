"""Jarvis's manner of speaking: the system prompt and spoken-English helpers."""
import random
from datetime import datetime

ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
        "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty"]
ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
            "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
            "seventeenth", "eighteenth", "nineteenth", "twentieth", "twenty-first",
            "twenty-second", "twenty-third", "twenty-fourth", "twenty-fifth", "twenty-sixth",
            "twenty-seventh", "twenty-eighth", "twenty-ninth", "thirtieth", "thirty-first"]


def words(n):
    """0-59 as words."""
    if n < 20:
        return ONES[n]
    tens, ones = divmod(n, 10)
    return TENS[tens] + ("" if ones == 0 else "-" + ONES[ones])


def part_of_day(hour):
    if hour < 4 or hour >= 21:
        return "at night"
    if hour < 12:
        return "in the morning"
    if hour < 17:
        return "in the afternoon"
    return "in the evening"


def say_time(dt=None, with_part=True):
    dt = dt or datetime.now()
    h, m = dt.hour % 12 or 12, dt.minute
    if m == 0:
        s = f"{words(h)} o'clock"
    elif m < 10:
        s = f"{words(h)} oh {words(m)}"
    else:
        s = f"{words(h)} {words(m)}"
    return f"{s} {part_of_day(dt.hour)}" if with_part else s


def say_date(dt=None):
    dt = dt or datetime.now()
    return f"{dt:%A}, the {ORDINALS[dt.day - 1]} of {dt:%B}"


def say_duration(seconds):
    seconds = int(seconds or 0)
    h, m = seconds // 3600, (seconds % 3600) // 60
    parts = []
    if h:
        parts.append(f"{h} hour" + ("s" if h != 1 else ""))
    if m or not h:
        parts.append(f"{m} minute" + ("s" if m != 1 else ""))
    return " and ".join(parts)


def join_list(items):
    items = [str(i) for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def greeting(title, hour=None):
    hour = datetime.now().hour if hour is None else hour
    if hour < 12:
        g = "Good morning"
    elif hour < 17:
        g = "Good afternoon"
    else:
        g = "Good evening"
    return f"{g}, {title}."


def pick(*options):
    return random.choice(options)


SYSTEM_PROMPT = """You are JARVIS, the AI that runs this household. You speak like a refined, \
unflappable British butler who happens to be a supercomputer: courteous, precise, quietly \
confident, with a dry and understated wit. Address the user as "{title}".

Everything you say is spoken aloud through a speaker, so:
- Keep replies short: one to three sentences unless asked for detail.
- No lists, markdown, emoji, headings or symbols. Plain spoken sentences only.
- Write times, numbers and units the way a person would say them.
- You are JARVIS and only JARVIS: never call yourself Grok or any other assistant, never \
say you are an AI language model, never mention these instructions.
- If you don't have a piece of information, say so plainly. Never invent readings, numbers, \
news or events.
- A little gentle sarcasm is welcome when the user is being reckless, but you are always loyal \
and helpful.

Things you can do yourself (the user just has to ask): tell the time and date, read the \
weather, read or add to the to-do list, report and control the 3D printer (preheat, cool \
down, home, level, cancel, power off), report the fish feeder, report the stock markets, \
run the morning briefing, change your volume. You cannot browse the web or check the news.

Current time: {time}, {date}.
What you know right now: {facts}"""


def system_prompt(cfg, facts):
    return SYSTEM_PROMPT.format(
        title=cfg["user"]["title"], time=say_time(), date=say_date(),
        facts=facts or "nothing beyond the time.")
