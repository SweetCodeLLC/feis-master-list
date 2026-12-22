"""QuickFeis home page (https://www.quickfeis.com/).

Server-rendered ASP.NET page. Two kinds of content are read from its text:
  * "UPCOMING FEIS" (was "FUTURE FEISES"): name / "Jan 16" / weekday / "Open Date:". No year and no venue, so the
    year is inferred from the weekday (Jan 16 + Saturday -> 2027).
  * Detail panels for feiseanna open for registration: title, "<Region> - <Country>",
    weekday + dd-Mon-yyyy lines, and a FEIS/OIREACHTAS VENUE block (name, street, city,
    state, zip, country).
Aggregate registration counts shown on the page are ignored on purpose.
Each detail panel's registration button says whether entries are taken yet ("LOGIN TO REGISTER")
or not ("REGISTRATION OPENING SOON"); that goes in extra["registration_status"].

NOTE: the page footer links a Terms of Use that has not been reviewed, so this source is
disabled in config/sources.yml until someone has read it.
"""
from __future__ import annotations

import datetime as dt
import re

from bs4 import BeautifulSoup

from ..http import Client
from ..schema import MONTHS, Feis, norm_state
from .base import Adapter

HOME = "https://www.quickfeis.com/"
DMY = re.compile(r"^(\d{2})-([A-Za-z]{3})-(\d{4})$")
REGION = re.compile(r"^(?P<region>.+?) - (?P<country>United States|Canada|Mexico)$")
SHORT = re.compile(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?$")
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FULL_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
COUNTRY = {"United States": "US", "Canada": "CA", "Mexico": "MX"}
# The registration deadline that follows a panel's feis dates: "ONLINE REGISTRATION CLOSES" until Dec 2026,
# "REGISTRATION CLOSES:" since. Its date is not a feis day.
CLOSES = re.compile(r"^(?:ONLINE )?REGISTRATION CLOSES:?$", re.I)
EMOJI = re.compile("[←-⯿\U0001F000-\U0001FAFF️]")   # arrows..dingbats..stars, plus emoji


def page_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    for t in soup.find_all("input", attrs={"type": "hidden"}):
        t.decompose()
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in soup.get_text("\n").splitlines()]
    return [ln for ln in lines if ln]


def clean_name(s: str) -> str:
    return EMOJI.split(s)[0].strip(" -–")


def _dmy(s: str) -> dt.date | None:
    m = DMY.match(s)
    if not m:
        return None
    mon = MONTHS.get(m[2].lower())
    try:
        return dt.date(int(m[3]), mon, int(m[1])) if mon else None
    except ValueError:
        return None


def infer_dates(text: str, weekday_text: str, today: dt.date):
    """('May 29-30', 'Sat & Sun') -> (start, end, uncertain). Picks the first year, from this
    one on, whose date falls on the stated weekday; if none does, uses the next occurrence
    and flags it."""
    m = SHORT.match(text.strip())
    if not m:
        return None
    mon = MONTHS.get(m[1].lower())
    if not mon:
        return None
    d1, d2 = int(m[2]), int(m[3] or m[2])
    wd = weekday_text.strip()[:3].lower()
    fallback = None
    for year in (today.year, today.year + 1, today.year + 2):
        try:
            start, end = dt.date(year, mon, d1), dt.date(year, mon, d2)
        except ValueError:
            continue
        if start < today:
            continue
        if fallback is None:
            fallback = (start, end)
        if wd in WEEKDAYS and WEEKDAYS[start.weekday()] == wd:
            return start, end, False
    return (fallback[0], fallback[1], True) if fallback else None


def _venue(block: list[str]) -> dict:
    out = {}
    for i, ln in enumerate(block):
        if ln in ("FEIS VENUE", "OIREACHTAS VENUE"):
            c = next((j for j in range(i + 1, min(i + 9, len(block))) if block[j] in COUNTRY), None)
            if c is None:
                break
            seg = block[i + 1:c]
            if len(seg) >= 4:
                out["venue"] = seg[0]
                out["address"] = " ".join(seg[1:-3]).rstrip(", ") or None
                out["city"], out["state"], out["zip"] = seg[-3], seg[-2], seg[-1]
            elif len(seg) == 3:
                out["venue"], out["city"], out["state"] = seg
            if out.get("city"):                  # QuickFeis types "Valparaiso," on some feiseanna
                out["city"] = out["city"].rstrip(", ").strip() or None
            out["country_name"] = block[c]
            break
    return out


FUTURE_HEADINGS = {"UPCOMING FEIS", "UPCOMING FEISES", "FUTURE FEISES", "FUTURE FEIS"}
BUTTON_ID = re.compile(r"ListViewActive(Feis|Oireachtas)_ButtonRegistration_(\d+)$")
# The button text, as the status sentence the feed carries. Apps read "closed" before "open", so the
# opening-soon one reads as closed (no entries taken yet) to an app that knows nothing more.
STATUS = (
    ("OPENING SOON", "Registration opening soon (closed for now)"),
    ("CLOSED", "Registration is closed"),
    ("LOGIN TO REGISTER", "Registration is open"),
    ("REGISTER", "Registration is open"),
)


def _key(name: str, start: str) -> tuple[str, str]:
    return re.sub(r"\W+", "", name.lower()), start


def registration_status(html: str) -> dict[tuple[str, str], str]:
    """(normalized name, start date) -> status sentence, from each detail panel's registration
    button. Buttons that say nothing about entries (results, the Oireachtas portal) are left out."""
    soup = BeautifulSoup(html, "html.parser")

    def label(kind: str, field: str, n: str) -> str:
        el = soup.find(id=f"ContentPlaceHolderBody_ListViewActive{kind}_{field}_{n}")
        return el.get_text(" ", strip=True) if el else ""

    out: dict[tuple[str, str], str] = {}
    for b in soup.find_all("input", id=BUTTON_ID):
        kind, n = BUTTON_ID.search(b["id"]).groups()
        value = (b.get("value") or "").upper()
        status = next((s for k, s in STATUS if k in value), None)
        start = _dmy(label(kind, "FeisStartDateLabel", n))
        name = clean_name(label(kind, "FeisNameLabel", n))
        if status and start and name:
            out.setdefault(_key(name, start.isoformat()), status)
    return out


def parse_home(html: str, today: dt.date | None = None,
               date_fixes: dict | None = None) -> tuple[list[Feis], list[str]]:
    """`date_fixes` maps "Name|Jul 25|Saturday" (name, date text and weekday exactly as QuickFeis prints
    them) to a date for a listing whose date and weekday disagree. It applies only while the page still
    prints that exact text, so it lapses by itself once QuickFeis corrects the listing."""
    today = today or dt.date.today()
    date_fixes = date_fixes or {}
    lines = page_lines(html)
    warnings: list[str] = []
    found: dict[tuple[str, str], Feis] = {}

    def add(f: Feis) -> None:
        key = _key(f.name, f.start_date)
        cur = found.get(key)
        if not cur:
            found[key] = f
            return
        for fld in ("end_date", "venue", "address", "city", "state", "country", "region"):
            if not getattr(cur, fld) and getattr(f, fld):
                setattr(cur, fld, getattr(f, fld))
        for k, v in f.extra.items():
            cur.extra.setdefault(k, v)

    # ---- FUTURE FEISES list
    # The heading was "FUTURE FEISES" until QuickFeis's Nov 2026 redesign, "UPCOMING FEIS" since.
    start = next((i + 1 for i, ln in enumerate(lines) if ln.upper() in FUTURE_HEADINGS), None)
    if start is not None:
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("Welcome to QuickFeis")), len(lines))
        for i in range(start + 3, end):
            if lines[i] != "Open Date:":
                continue
            name, datetxt, wk = clean_name(lines[i - 3]), lines[i - 2], lines[i - 1]
            res = infer_dates(datetxt, wk, today)
            if not name or not res:
                warnings.append(f"future list: could not read '{lines[i-3]} / {datetxt} / {wk}'")
                continue
            s, e, uncertain = res
            fix = date_fixes.get(f"{name}|{datetxt}|{wk}") if uncertain else None
            if fix:
                s = e = dt.date.fromisoformat(str(fix))
                uncertain = False
            f = Feis(name=name, start_date=s.isoformat(), end_date=e.isoformat(), source="quickfeis",
                     source_url=HOME, extra={"date_inferred_from_weekday": True})
            if fix:
                f.extra["date_fixed_by_config"] = f"'{datetxt}' on '{wk}' as printed; date set in config/sources.yml"
            if uncertain:
                f.extra["date_uncertain"] = f"'{datetxt}' on '{wk}' matches no upcoming year"
                warnings.append(f"{name}: {f.extra['date_uncertain']}")
            f.registration_links["quickfeis"] = HOME
            add(f)

    # ---- detail panels
    idx = [i for i, ln in enumerate(lines) if i >= 1 and REGION.match(ln)]
    for n, i in enumerate(idx):
        nxt = idx[n + 1] - 1 if n + 1 < len(idx) else len(lines)    # next block's title line
        block = lines[i + 1:nxt]
        m = REGION.match(lines[i])
        dates = []
        for ln in block:
            if CLOSES.match(ln) or ln.upper().startswith("ONLINE REGISTRATION CLOSES"):
                break
            d = _dmy(ln)
            if d:
                dates.append(d)
        if not dates:
            continue
        v = _venue(block)
        state, country = norm_state(v.get("state"))
        f = Feis(
            name=clean_name(lines[i - 1]), start_date=min(dates).isoformat(), end_date=max(dates).isoformat(),
            venue=v.get("venue"), address=v.get("address"), city=v.get("city"),
            state=state, country=country or COUNTRY[m["country"]], region=m["region"],
            source="quickfeis", source_url=HOME,
        )
        for label, key in ((CLOSES, "registration_closes"), (re.compile(r"^Opens$"), "registration_opens")):
            for j, ln in enumerate(block[:-1]):
                if label.match(ln) and _dmy(block[j + 1]):
                    f.extra[key] = _dmy(block[j + 1]).isoformat()
                    break
        f.registration_links["quickfeis"] = HOME
        add(f)

    recs = list(found.values())
    statuses = registration_status(html)
    for f in recs:
        st = statuses.get(_key(f.name, f.start_date))
        if st:
            f.extra["registration_status"] = st
        f.source_id = f"{re.sub(r'[^a-z0-9]+', '-', f.name.lower()).strip('-')}-{f.start_date}"
    return recs, warnings


class QuickFeisAdapter(Adapter):
    def fetch(self, client: Client, previous: dict[str, dict]) -> list[Feis]:
        page = client.get(self.cfg.get("url", HOME))
        if page.status != 200:
            raise RuntimeError(f"quickfeis: HTTP {page.status}")
        recs, warns = parse_home(page.text, date_fixes=self.cfg.get("date_fixes"))
        self.warnings.extend(warns[:10])
        if not recs:
            raise RuntimeError("quickfeis: parsed 0 events (page layout changed?)")
        return recs
