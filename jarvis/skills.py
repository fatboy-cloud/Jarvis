"""Built-in abilities that don't need the language model.

These answer instantly and correctly from the home dashboard running on this Pi
(http://127.0.0.1:8080), which already fetches weather, stocks, the printer and
the to-do list. Anything not matched here goes to the local LLM.
"""
import difflib
import json
import logging
import re
import threading
import time
import urllib.error
from dataclasses import dataclass, field
from datetime import datetime

from . import localhttp
from .persona import (greeting, join_list, pick, say_date, say_duration, say_time, words)

log = logging.getLogger("jarvis.skills")

WMO = {
    0: "clear skies", 1: "mostly clear skies", 2: "partly cloudy skies", 3: "overcast skies",
    45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain",
    65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
    75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
    96: "thunderstorms with hail", 99: "thunderstorms with heavy hail",
}


@dataclass
class Reply:
    text: str
    end: bool = False                       # close the conversation after speaking
    panels: dict = field(default_factory=dict)  # what the HUD should show


class Dashboard:
    def __init__(self, cfg):
        self.url = localhttp.assert_local(cfg["dashboard"]["url"].rstrip("/"))

    def get(self, path, timeout=6):
        try:
            data = localhttp.get_json(self.url + path, timeout=timeout)
            return None if isinstance(data, dict) and data.get("error") else data
        except Exception as exc:
            log.warning("dashboard %s: %s", path, exc)
            return None

    def command(self, path, body, timeout=30):
        """POST a printer command. Returns None on success, else a short reason it failed."""
        try:
            localhttp.send_json(self.url + path, body, timeout=timeout)
            return None
        except urllib.error.HTTPError as exc:
            try:
                return json.load(exc).get("error") or f"error {exc.code}"
            except Exception:
                return f"error {exc.code}"
        except Exception as exc:
            log.warning("dashboard POST %s: %s", path, exc)
            return "the dashboard didn't answer"

    def send(self, path, body, method="POST"):
        try:
            return localhttp.send_json(self.url + path, body, method=method)
        except Exception as exc:
            log.warning("dashboard %s %s: %s", method, path, exc)
            return None


def _norm(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"^\s*(hey |ok |okay )?jarvis[,.!]?\s*", "", text)
    return re.sub(r"[^a-z0-9'&%\- ]+", " ", text).strip()


def _num(x, digits=0):
    if x is None:
        return None
    return round(float(x)) if digits == 0 else round(float(x), digits)


class Skills:
    def __init__(self, cfg, player=None, notify=None):
        self.cfg = cfg
        self.notify = notify          # speak later (e.g. "homing complete"); None = wait instead
        self.pending = None           # (kind, value, expires) while waiting for "yes" or a material
        self.title = cfg["user"]["title"]
        self.name = cfg["user"].get("name", "")
        self.dash = Dashboard(cfg)
        self.player = player
        self.rules = [
            # first, so "cancel the print" isn't taken as "cancel" (dismiss)
            (r".", self.printer_control),
            (r"^(that('s| is| will be) all|never ?mind|nothing|no thanks?|cancel|stop|goodbye|"
             r"good ?night|that's it|go to sleep|dismissed)\b", self.dismiss),
            (r"^(thanks?|thank you|cheers)( jarvis| very much| so much)?$", self.thanks),
            (r"\b(brief(ing)?|brief me|morning report|catch me up|run ?down|what did i miss)\b",
             self.briefing_skill),
            (r"\b(add|put)\b .+ \b(to|on)\b (my |the )?(to-?do |shopping )?(list|to-?dos?)\b|"
             r"^remind me to\b", self.todo_add),
            (r"\b(mark|tick|cross|check)\b .*\b(off|done|complete|completed)\b|"
             r"^i('ve| have)? (finished|done|did) ", self.todo_done),
            (r"\b(to-?dos?|to do|my list|my tasks|tasks|agenda)\b", self.todo_read),
            (r"\b(weather|temperature|forecast|rain|raining|snow|snowing|umbrella|jacket|coat|"
             r"cold|hot|warm) ?(out|outside|today|tomorrow)?\b", self.weather),
            (r"\b(printer|print job|printing|the print|3d print)\b", self.printer),
            # after the to-do rules, so "mark feed the fish as done" still ticks the list
            (r"\b(feeder|fish (been |get |got |were )?fed|fed the fish|feed(ing)? the fish|"
             r"fish food|next feed(ing)?|feeds? left|pockets? left)\b", self.feeder),
            (r"\b(stocks?|markets?|s&p|s and p|dow|nasdaq|bitcoin|crypto|portfolio)\b", self.markets),
            (r"\b(volume|louder|quieter|softer|speak up|too loud|turn (it )?(up|down))\b", self.volume),
            (r"\bwhat('s| is)? (the )?time\b|\btime is it\b", self.time),
            (r"\bwhat('s| is)? (the |today's )?date\b|\bwhat day is (it|today)\b|"
             r"\bwhat's today\b", self.date),
            (r"\b(system status|status report|diagnostics|how are you|how hot are you|cpu)\b",
             self.status),
        ]
        self.rules = [(re.compile(p), fn) for p, fn in self.rules]

    # ---------------------------------------------------------------- routing
    def handle(self, text):
        t = _norm(text)
        if not t:
            return None
        for pattern, fn in self.rules:
            if pattern.search(t):
                try:
                    reply = fn(t)
                except Exception:
                    log.exception("skill %s failed", fn.__name__)
                    reply = Reply(f"I'm afraid that went sideways, {self.title}. "
                                  "The dashboard may be unavailable.")
                if reply is not None:
                    return reply
        return None

    # ------------------------------------------------------------ simple ones
    def dismiss(self, t):
        return Reply(pick(f"Very good, {self.title}.", "As you wish.",
                          f"I'll be here, {self.title}.", "Of course."), end=True)

    def thanks(self, t):
        return Reply(pick(f"You're welcome, {self.title}.", "A pleasure, as always.",
                          "Happy to help."), end=True)

    def time(self, t):
        return Reply(pick(f"It's {say_time()}, {self.title}.",
                          f"The time is {say_time()}."), panels=self.clock_panel())

    def date(self, t):
        return Reply(f"Today is {say_date()}.", panels=self.clock_panel())

    def clock_panel(self):
        now = datetime.now()
        return {"clock": {"time": now.strftime("%-I:%M"), "ampm": now.strftime("%p"),
                          "date": now.strftime("%A, %B %-d")}}

    def volume(self, t):
        if not self.player:
            return None
        m = re.search(r"\b(\d{1,3})\b", t)
        if m:
            n = int(m.group(1))
            v = n / 100 if n > 10 else n / 10
        elif re.search(r"louder|speak up|turn (it )?up|up", t):
            v = self.player.volume + 0.15
        elif re.search(r"quieter|softer|too loud|turn (it )?down|down", t):
            v = self.player.volume - 0.15
        else:
            return Reply(f"Volume is at {round(self.player.volume * 10)} out of ten.")
        self.player.volume = min(1.0, max(0.1, v))
        return Reply(pick("How's this?", f"Volume set to {round(self.player.volume * 10)}.",
                          "Adjusted."))

    def status(self, t):
        s = self.dash.get("/api/system") or {}
        temp = s.get("temp_c")
        cpu = s.get("cpu")
        bits = []
        if temp is not None:
            bits.append(f"core temperature {round(temp)} degrees Celsius")
        if cpu is not None:
            bits.append(f"processor load {round(cpu)} percent")
        detail = (", " + join_list(bits)) if bits else ""
        return Reply(f"All systems operational, {self.title}{detail}.")

    # ---------------------------------------------------------------- weather
    def weather_data(self):
        w = self.dash.get("/api/weather")
        if not w or "current" not in w:
            return None
        cur, daily = w["current"], w.get("daily", {})

        def day(i, key):
            vals = daily.get(key) or []
            return vals[i] if len(vals) > i else None

        return {
            "place": w.get("location_name") or "",
            "temp": _num(cur.get("temperature_2m")),
            "feels": _num(cur.get("apparent_temperature")),
            "desc": WMO.get(cur.get("weather_code"), "unsettled weather"),
            "wind": _num(cur.get("wind_speed_10m")),
            "wind_unit": w.get("wind_unit", "mph"),
            "hi": _num(day(0, "temperature_2m_max")), "lo": _num(day(0, "temperature_2m_min")),
            "rain": _num(day(0, "precipitation_probability_max")),
            "t_hi": _num(day(1, "temperature_2m_max")), "t_lo": _num(day(1, "temperature_2m_min")),
            "t_rain": _num(day(1, "precipitation_probability_max")),
            "t_desc": WMO.get(day(1, "weather_code"), "unsettled weather"),
        }

    def weather_sentence(self, d):
        s = f"It's currently {d['temp']} degrees with {d['desc']}"
        if d["feels"] is not None and abs(d["feels"] - d["temp"]) >= 4:
            s += f", though it feels like {d['feels']}"
        s += "."
        if d["hi"] is not None:
            s += f" Expect a high of {d['hi']} and a low of {d['lo']}"
            if d["rain"]:
                s += f", with a {d['rain']} percent chance of rain"
            s += "."
        return s

    def weather_panel(self, d):
        return {"weather": {"temp": d["temp"], "desc": d["desc"], "hi": d["hi"], "lo": d["lo"],
                            "rain": d["rain"], "place": d["place"]}}

    def weather(self, t):
        d = self.weather_data()
        if not d:
            return Reply(f"I can't reach the weather service at the moment, {self.title}.")
        if "tomorrow" in t:
            return Reply(f"Tomorrow, expect {d['t_desc']}, a high of {d['t_hi']} and a low of "
                         f"{d['t_lo']}, with a {d['t_rain'] or 0} percent chance of rain.",
                         panels=self.weather_panel(d))
        text = self.weather_sentence(d)
        if re.search(r"umbrella|rain", t) and d["rain"] is not None:
            text += pick(" I'd take an umbrella.", " An umbrella would be prudent.") \
                if d["rain"] >= 40 else " You should stay dry."
        elif re.search(r"jacket|coat|cold", t) and d["temp"] is not None:
            text += " A coat is advisable." if d["temp"] < 55 else " You can leave the coat."
        return Reply(text, panels=self.weather_panel(d))

    # ----------------------------------------------------------------- to-dos
    def open_todos(self):
        items = self.dash.get("/api/todos")
        if items is None:
            return None
        return [i for i in items if not i.get("done")]

    def todo_sentence(self, items, morning=False):
        if not items:
            return pick("Your to-do list is clear.", "Nothing on your list today.")
        names = [i["text"] for i in items]
        n = len(names)
        count = "one thing" if n == 1 else f"{words(n) if n < 20 else n} things"
        if n > 4:
            return f"You have {count} on your list, starting with {join_list(names[:3])}."
        return f"You have {count} on your list: {join_list(names)}."

    def todo_read(self, t):
        items = self.open_todos()
        if items is None:
            return Reply(f"I can't reach the to-do list, {self.title}.")
        return Reply(self.todo_sentence(items), panels={"todos": [i["text"] for i in items]})

    def todo_add(self, t):
        m = (re.search(r"\b(?:add|put) (.+?) (?:to|on) (?:my |the )?(?:to-?do |shopping )?"
                       r"(?:list|to-?dos?)\b", t) or re.search(r"^remind me to (.+)$", t))
        if not m:
            return None
        task = m.group(1).strip()
        task = task[:1].upper() + task[1:]
        if self.dash.send("/api/todos", {"text": task}) is None:
            return Reply(f"I couldn't update the list, {self.title}.")
        items = self.open_todos() or []
        return Reply(pick(f"Added {task} to your list.", f"{task}. Noted.", "Done."),
                     panels={"todos": [i["text"] for i in items]})

    def todo_done(self, t):
        items = self.open_todos()
        if not items:
            return None
        phrase = re.sub(r"\b(mark|tick|cross|check|off|as|done|complete|completed|i|i've|"
                        r"i have|finished|did|the|my|from|list|to-?do)\b", " ", t)
        phrase = re.sub(r"\s+", " ", phrase).strip()
        texts = [i["text"].lower() for i in items]
        match = difflib.get_close_matches(phrase, texts, n=1, cutoff=0.45)
        if not match:
            match = [x for x in texts if phrase and phrase in x][:1]
        if not match:
            return Reply(f"I couldn't find {phrase or 'that'} on your list, {self.title}.")
        item = items[texts.index(match[0])]
        self.dash.send(f"/api/todos/{item['id']}", {"done": True}, method="PATCH")
        left = [i["text"] for i in items if i["id"] != item["id"]]
        tail = pick(" Well done.", " One down.", "") if left else " That clears the list."
        return Reply(f"Marked {item['text']} as done.{tail}", panels={"todos": left})

    # ---------------------------------------------------------------- printer
    def printer_data(self):
        p = self.dash.get("/api/printer")
        if not p or not p.get("configured"):
            return None
        return p

    @staticmethod
    def _job_name(filename):
        name = re.sub(r"\.(gcode|bgcode|ufp)$", "", (filename or "").split("/")[-1], flags=re.I)
        name = re.sub(r"[_\-]+", " ", name)
        name = re.sub(r"\b\d+h\d*m?\b|\b\d+(\.\d+)?(h|m|mm|g|min)\b|\b(PLA|PETG|ABS|TPU|ASA)\b", "", name,
                      flags=re.I)
        return re.sub(r"\s+", " ", name).strip()[:40] or "the current job"

    def printer_sentence(self, p, brief=False):
        if not p.get("online"):
            return None if brief else "The printer appears to be offline."
        state = p.get("state")
        job = self._job_name(p.get("filename"))
        pct = round((p.get("progress") or 0) * 100)
        if state == "printing":
            s = f"The printer is {pct} percent through {job}"
            if p.get("remaining"):
                s += f", with about {say_duration(p['remaining'])} to go"
            return s + "."
        if state == "paused":
            return f"The print of {job} is paused at {pct} percent."
        if state == "complete":
            return f"Your print of {job} has finished."
        if state == "error":
            return f"The printer reports an error, {self.title}. You may want to take a look."
        return None if brief else "The printer is idle."

    def printer_panel(self, p):
        return {"printer": {"state": p.get("state"), "job": self._job_name(p.get("filename")),
                            "progress": p.get("progress") or 0, "remaining": p.get("remaining"),
                            "nozzle": p.get("nozzle"), "bed": p.get("bed")}}

    def printer(self, t):
        p = self.printer_data()
        if not p:
            return Reply("There's no printer connected to the dashboard.")
        return Reply(self.printer_sentence(p), panels=self.printer_panel(p) if p.get("online") else {})

    # ----------------------------------------------------------- fish feeder
    def feeder_data(self):
        f = self.dash.get("/api/feeder")
        if not f or not f.get("configured"):
            return None
        return f

    @staticmethod
    def _feeds_left(f):
        total = int(f.get("moves_total") or 0)
        return max(total - int(f.get("moves_done") or 0), 0), total

    @staticmethod
    def _in(seconds):
        seconds = int(seconds or 0)
        return "less than a minute" if seconds < 60 else say_duration(seconds)

    def feeder_sentence(self, f, brief=False):
        if not f.get("online"):
            return "The fish feeder appears to be offline."
        state = f.get("state")
        left, total = self._feeds_left(f)
        if state == "error":
            err = (f.get("error") or "").strip().rstrip(".")
            return (f"The fish feeder reports a fault, {self.title}"
                    + (f": {err}." if err else ". You may want to take a look."))
        if state == "done" or (total and left == 0):
            return f"The fish feeder is empty, {self.title}. It will need refilling."
        if state == "homing":
            return None if brief else "The fish feeder is finding its home position."
        if state == "moving":
            return "The fish feeder is dispensing now."
        s = f"The fish feeder has {left} feed{'s' if left != 1 else ''} left"
        if left <= 2:
            s += ", so it will need refilling soon"
        nxt = f.get("next_move_in_s")
        if not brief and nxt is not None and nxt >= 0:
            s += f". The next one is in {self._in(nxt)}"
        return s + "."

    def feeder_panel(self, f):
        left, total = self._feeds_left(f)
        return {"feeder": {"state": f.get("state"), "left": left, "total": total,
                           "next": f.get("next_move_in_s"), "error": f.get("error") or ""}}

    def feeder(self, t):
        f = self.feeder_data()
        if not f:
            return Reply("There's no fish feeder connected to the dashboard.")
        return Reply(self.feeder_sentence(f), panels=self.feeder_panel(f) if f.get("online") else {})

    # ------------------------------------------------------- printer controls
    # Each one is a POST to the dashboard, which passes it to Moonraker/Klipper.
    PC_CANCEL = re.compile(r"\b(cancel|stop|abort|kill|end)\b.*\b(print|printing|job)\b")
    PC_POWER = re.compile(r"\b(turn|switch|power|shut)\b (off|down) (the )?printer\b|"
                          r"\b(turn|switch|power|shut)\b (the )?printer (off|down)\b")
    PC_QGL = re.compile(r"\b(quad gantry|gantry|q ?g ?l)\b|\blevel (the )?printer\b")
    PC_HOME = re.compile(r"\bhome\b.*\b(printer|axes|axis|all|toolhead)\b|\bprinter\b.*\bhome\b")
    PC_COOL = re.compile(r"\bcool ?down\b|\bcool (it|the printer|the heaters?) down\b|"
                         r"\b(turn|switch) (off )?(the )?heaters?( off)?\b|\bheaters? off\b")
    PC_HEAT = re.compile(r"\bpre ?-?heat\b|\b(heat|warm) (up )?(the )?(printer|nozzle|bed)\b|"
                         r"\b(heat|warm) (it )?up for\b")
    YES = re.compile(r"^(yes|yeah|yep|yup|confirm(ed)?|do it|go ahead|affirmative|sure|"
                     r"please do|correct|proceed)\b")
    NO = re.compile(r"^(no|nope|don't|do not|negative|never ?mind|cancel that|abort|leave it)\b")
    BUSY = {"home": "Homing", "qgl": "Gantry levelling"}
    START = {"home": "Homing the printer", "qgl": "Levelling the gantry"}

    def printer_control(self, t):
        if self.pending:
            kind, value, expires = self.pending
            self.pending = None
            if time.monotonic() < expires:
                if kind == "confirm":
                    if self.YES.search(t):
                        return self._run_action(value)
                    if self.NO.search(t):
                        return Reply(pick(f"Very well, {self.title}. I'll leave it be.",
                                          "Understood. Standing down."))
                elif kind == "material":
                    name = self._match_preset(t, value)
                    if name:
                        return self._preheat(name)
                    if self.NO.search(t):
                        return Reply("Very well.")
        if self.PC_CANCEL.search(t):
            return self._confirm("cancel")
        if self.PC_POWER.search(t):
            return self._confirm("power_off")
        if self.PC_COOL.search(t):
            return self._preheat("__cooldown__")
        if self.PC_HEAT.search(t):
            presets = self._presets()
            if presets is None:
                return Reply(f"I can't reach the printer, {self.title}.")
            name = self._match_preset(t, presets)
            if name:
                return self._preheat(name)
            if not presets:
                return Reply("There are no preheat presets set up.")
            self.pending = ("material", presets, time.monotonic() + 20)
            return Reply(f"For which material, {self.title}? I have " + join_list(presets).replace(" and ", " or ") + ".")
        if self.PC_QGL.search(t):
            return self._start_action("qgl")
        if self.PC_HOME.search(t):
            return self._start_action("home")
        return None

    def _presets(self):
        d = self.dash.get("/api/printer/detail")
        if not d or not d.get("online"):
            return None
        return (d.get("controls") or {}).get("presets") or []

    @staticmethod
    def _match_preset(t, presets):
        """Find a preset name in speech, allowing letters said one by one ("p l a", "pet g")."""
        for name in presets:
            letters = re.sub(r"[^a-z0-9]", "", name.lower())
            if letters and re.search(r"(?<![a-z0-9])" + " ?".join(map(re.escape, letters)) + r"(?![a-z0-9])", t):
                return name
        return None

    def _printer_state(self):
        """(online, state) from the dashboard, or None if no printer is set up."""
        p = self.printer_data()
        return None if not p else (bool(p.get("online")), p.get("state"))

    def _check(self, action):
        """A spoken reason not to run `action` right now, or None if it's fine."""
        st = self._printer_state()
        if st is None:
            return "There's no printer connected to the dashboard."
        online, state = st
        if not online:
            return f"The printer appears to be offline, {self.title}."
        printing = state in ("printing", "paused")
        if action == "cancel" and not printing:
            return "There's no print running to cancel."
        if action != "cancel" and printing:
            return f"Not while a print is running, {self.title}."
        return None

    def _confirm(self, action):
        reason = self._check(action)
        if reason:
            return Reply(reason)
        if action == "cancel":
            job = self._job_name((self.printer_data() or {}).get("filename"))
            q = f"Cancel {job}? Say yes to confirm."
        else:
            q = f"Power off the printer, {self.title}? Say yes to confirm."
        self.pending = ("confirm", action, time.monotonic() + 20)
        return Reply(q)

    def _run_action(self, action):
        reason = self._check(action)
        if reason:
            return Reply(reason)
        err = self.dash.command("/api/printer/action", {"action": action})
        if err:
            return Reply(f"That didn't work, {self.title}: {err}.")
        if action == "cancel":
            return Reply(pick("Print cancelled.", f"Done, {self.title}. The print is cancelled."))
        return Reply(pick("Powering down the printer.", f"The printer is shutting down, {self.title}."))

    def _start_action(self, action):
        """Home and QGL take a while: start them, and say when they finish."""
        reason = self._check(action)
        if reason:
            return Reply(reason)
        what = self.BUSY[action]

        def work():
            err = self.dash.command("/api/printer/action", {"action": action}, timeout=620)
            return f"{what} failed: {err}." if err else f"{what} complete, {self.title}."

        if self.notify is None:          # one-off --ask: just wait for it
            return Reply(work())
        threading.Thread(target=lambda: self.notify(work()), daemon=True, name="printer-" + action).start()
        return Reply(pick(f"{self.START[action]} now, {self.title}.", f"Right away. {self.START[action]}."))

    def _preheat(self, name):
        reason = self._check("preheat")
        if reason:
            return Reply(reason)
        err = self.dash.command("/api/printer/preheat", {"preset": name})
        if err:
            return Reply(f"I couldn't set the heaters, {self.title}: {err}.")
        if name == "__cooldown__":
            return Reply(pick("Heaters off. Cooling down.", f"Cooling the printer down, {self.title}."))
        return Reply(pick(f"Preheating for {name}, {self.title}.", f"Heating up for {name}."))

    # ---------------------------------------------------------------- markets
    def market_rows(self):
        s = self.dash.get("/api/stocks", timeout=12)
        if not s:
            return None
        return [q for row in s.get("rows", []) for q in row if q.get("change_pct") is not None]

    @staticmethod
    def _move(q):
        pct = q["change_pct"]
        if abs(pct) < 0.05:
            return f"{q['name']} is flat"
        return f"{q['name']} {'up' if pct > 0 else 'down'} {abs(pct):.1f} percent"

    def markets_sentence(self, quotes, focus=None):
        if focus:
            q = focus
            price = q.get("price")
            s = self._move(q)
            if price and q["symbol"].startswith("^"):
                s += f", at {round(price)} points"
            elif price:
                s += f", at {round(price)} dollars" if price >= 100 else f", at {price:.2f} dollars"
            return s[0].upper() + s[1:] + "."
        top = quotes[:4]
        return "Markets: " + join_list(self._move(q) for q in top) + "."

    def markets_panel(self, quotes):
        return {"markets": [{"name": q["name"], "pct": round(q["change_pct"], 2)} for q in quotes[:8]]}

    def markets(self, t):
        quotes = self.market_rows()
        if not quotes:
            return Reply(f"I can't reach the market data, {self.title}.")
        focus = None
        for q in quotes:
            names = {q["name"].lower(), q["symbol"].lower().lstrip("^").replace("-usd", "")}
            if "bitcoin" in t and q["symbol"].upper().startswith("BTC"):
                focus = q
            elif any(n and re.search(rf"\b{re.escape(n)}\b", t) for n in names):
                focus = q
            if focus:
                break
        if re.search(r"s&p|s and p", t):
            focus = next((q for q in quotes if q["symbol"] == "^GSPC"), focus)
        return Reply(self.markets_sentence(quotes, focus), panels=self.markets_panel(quotes))

    # --------------------------------------------------------------- briefing
    def briefing(self, morning=False):
        """The full rundown. Returns a Reply with every HUD panel filled in."""
        now = datetime.now()
        panels = self.clock_panel()
        title = self.title
        if morning:
            opener = pick(
                f"Good morning, {title}. It's {say_time()}.",
                f"Wakey wakey, {title}. It's {say_time()}.",
                f"Good morning, {title}. It's {say_time()}, and the day awaits.",
            )
        else:
            opener = f"{greeting(title)} It's {say_time()}."
        parts = [opener, f"Today is {say_date()}."]
        w = self.weather_data()
        if w:
            place = f" in {w['place']}" if w["place"] else ""
            parts.append(f"Outside{place}, it's " + self.weather_sentence(w)[len("It's "):])
            panels.update(self.weather_panel(w))
        todos = self.open_todos()
        if todos is not None:
            parts.append(self.todo_sentence(todos, morning=True))
            panels["todos"] = [i["text"] for i in todos]
        p = self.printer_data()
        if p:
            line = self.printer_sentence(p, brief=True)
            if line:
                parts.append(line)
                panels.update(self.printer_panel(p))
        f = self.feeder_data()
        if f:
            line = self.feeder_sentence(f, brief=True)
            if line:
                parts.append(line)
                if f.get("online"):
                    panels.update(self.feeder_panel(f))
        if now.weekday() < 5:
            quotes = self.market_rows()
            if quotes:
                parts.append("At the last close, " + join_list(self._move(q) for q in quotes[:3]) + ".")
                panels.update(self.markets_panel(quotes))
        parts.append(pick("Anything else before you start the day?",
                          f"Will there be anything else, {title}?",
                          "Shall I leave you to it?") if morning else
                     f"Will there be anything else, {title}?")
        return Reply(" ".join(parts), panels=panels)

    def briefing_skill(self, t):
        return self.briefing(morning=datetime.now().hour < 11)

    # ------------------------------------------------------------ LLM context
    def facts(self):
        """A compact summary of the household for the LLM's system prompt."""
        bits = []
        w = self.weather_data()
        if w:
            bits.append(f"weather {w['temp']} degrees, {w['desc']}, high {w['hi']}, low {w['lo']}, "
                        f"{w['rain'] or 0}% chance of rain")
        todos = self.open_todos()
        if todos is not None:
            bits.append(f"to-do list: {', '.join(i['text'] for i in todos[:6]) or 'empty'}")
        p = self.printer_data()
        if p and p.get("online"):
            bits.append(f"3D printer {p.get('state')}, {round((p.get('progress') or 0) * 100)}% done")
        f = self.feeder_data()
        if f:
            if f.get("online"):
                left, total = self._feeds_left(f)
                bits.append(f"fish feeder {f.get('state')}, {left} of {total} feeds left"
                            + (f", fault: {f['error']}" if f.get("error") else ""))
            else:
                bits.append("fish feeder offline")
        return "; ".join(bits)

    # ------------------------------------------------------ speech-recognition hints
    def vocabulary(self):
        """Names Jarvis is likely to hear, so speech recognition spells them right."""
        words = []
        todos = self.open_todos() or []
        words += [i["text"] for i in todos[:15]]
        words += [q["name"] for q in (self.market_rows() or [])[:12]]
        words += self._presets() or []
        return words
