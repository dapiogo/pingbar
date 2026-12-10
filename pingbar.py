#!/usr/bin/env python3
"""
Pingbar – ikonka w pasku menu macOS z powiadomieniami z:
  * Jira Cloud      (nowe taski, zmiany statusu, komentarze)
  * Bitbucket Cloud (PR-y do review, komentarze/approve w Twoich PR-ach)
  * Kalendarz       (Outlook przez link ICS albo Kalendarz macOS – przypomnienia + link do Teams)
  * Slack           (opcjonalnie: wzmianki i wiadomości DM)

Konfiguracja: ~/.config/pingbar/config.json
Tokeny:       pęk kluczy macOS (Keychain), usługa "pingbar"
Log:          ~/.config/pingbar/pingbar.log

Użycie:
  pingbar.py              – uruchamia aplikację w pasku menu
  pingbar.py set NAZWA    – zapisuje sekret: jira | bitbucket | slack | ics
  pingbar.py doctor       – sprawdza konfigurację i wszystkie połączenia
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
import rumps

APP_NAME = "Pingbar"
CONFIG_DIR = Path.home() / ".config" / "pingbar"
CONFIG_PATH = CONFIG_DIR / "config.json"
STATE_PATH = CONFIG_DIR / "state.json"
LOG_PATH = CONFIG_DIR / "pingbar.log"
KEYCHAIN_SERVICE = "pingbar"
LAUNCH_LABEL = "com.pingbar.agent"

DEFAULTS: Dict[str, Any] = {
    "email": "",
    "poll_seconds": 90,
    "jira_enabled": True,
    "jira_site": "",                    # np. https://twojafirma.atlassian.net
    "jira_jql": "(assignee = currentUser() OR watcher = currentUser()) "
                "AND updated >= -14d ORDER BY updated DESC",
    "jira_notify_status_changes": True,
    "jira_notify_comments": True,
    "bitbucket_enabled": True,
    "bitbucket_workspace": "",          # np. twojafirma (z adresu bitbucket.org/twojafirma/...)
    "bitbucket_repos": [],              # np. ["backend", "frontend"]
    "calendar_enabled": True,
    "calendar_names": [],               # puste = wszystkie kalendarze
    "meeting_reminder_minutes": [5, 1],
    "slack_enabled": False,
    "menu_bar_show_next_meeting": True,
}

MEETING_LINK_RE = re.compile(
    r"https://(?:[\w.-]*teams\.microsoft\.com/l/meetup-join/[^\s\"<>]+"
    r"|[\w.-]*zoom\.us/j/[^\s\"<>]+"
    r"|meet\.google\.com/[^\s\"<>]+"
    r"|teams\.live\.com/meet/[^\s\"<>]+)"
)

log = logging.getLogger("pingbar")


# --------------------------------------------------------------------------- #
# Narzędzia
# --------------------------------------------------------------------------- #
def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except Exception as e:  # noqa: BLE001
            log.error("Błędny config.json: %s", e)
    return cfg


def get_secret(account: str) -> Optional[str]:
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
            capture_output=True, text=True, timeout=10,
        )
        val = out.stdout.strip()
        return val or None
    except Exception:  # noqa: BLE001
        return None


def _terminal_notifier() -> Optional[str]:
    for p in (shutil.which("terminal-notifier"),
              "/opt/homebrew/bin/terminal-notifier", "/usr/local/bin/terminal-notifier"):
        if p and os.path.exists(p):
            return p
    return None


def notify(title: str, message: str, subtitle: str = "", url: Optional[str] = None,
           group: Optional[str] = None) -> None:
    """Natywne powiadomienie macOS. Z terminal-notifier kliknięcie otwiera link."""
    log.info("NOTIFY %s | %s | %s", title, subtitle, message)
    message = (message or " ")[:240]
    tn = _terminal_notifier()
    try:
        if tn:
            args = [tn, "-title", title, "-message", message, "-sound", "default"]
            if subtitle:
                args += ["-subtitle", subtitle]
            if url:
                args += ["-open", url]
            if group:
                args += ["-group", group]
            subprocess.run(args, timeout=10)
        else:
            subprocess.run(
                ["osascript",
                 "-e", "on run argv",
                 "-e", "display notification (item 2 of argv) with title (item 1 of argv) "
                       "subtitle (item 3 of argv) sound name \"default\"",
                 "-e", "end run",
                 title, message, subtitle],
                timeout=10,
            )
    except Exception as e:  # noqa: BLE001
        log.error("Nie udało się wysłać powiadomienia: %s", e)


def open_url(url: str) -> None:
    subprocess.run(["open", url])


def adf_to_text(node: Any) -> str:
    """Wyciąga zwykły tekst z Atlassian Document Format (komentarze Jira v3)."""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        if node.get("type") == "mention":
            return node.get("attrs", {}).get("text", "@")
        return " ".join(adf_to_text(c) for c in node.get("content", []) or [])
    if isinstance(node, list):
        return " ".join(adf_to_text(c) for c in node)
    return ""


WEEKDAYS = ["pn", "wt", "śr", "czw", "pt", "sob", "nd"]


def fmt_when(ts: float) -> str:
    """'Dziś 14:00', 'Jutro 09:30', 'Wczoraj 16:10', 'pt 12.12 10:00'."""
    d = datetime.fromtimestamp(ts)
    days = (d.date() - datetime.now().date()).days
    hm = d.strftime("%H:%M")
    if days == 0:
        return f"Dziś {hm}"
    if days == 1:
        return f"Jutro {hm}"
    if days == -1:
        return f"Wczoraj {hm}"
    return f"{WEEKDAYS[d.weekday()]} {d.strftime('%d.%m')} {hm}"


def fmt_when_iso(s: Optional[str]) -> str:
    if not s:
        return "?"
    try:
        s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s.replace("Z", "+00:00"))
        return fmt_when(datetime.fromisoformat(re.sub(r"\.\d+", "", s)).timestamp())
    except Exception:  # noqa: BLE001
        return s[:16]


def short(s: str, n: int = 60) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


class State:
    """Pamięta, co już widzieliśmy – żeby nie powiadamiać dwa razy."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.data: Dict[str, Any] = {}
        if STATE_PATH.exists():
            try:
                self.data = json.loads(STATE_PATH.read_text())
            except Exception:  # noqa: BLE001
                self.data = {}

    def section(self, name: str) -> Dict[str, Any]:
        with self.lock:
            return self.data.setdefault(name, {})

    def save(self) -> None:
        with self.lock:
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data))
            tmp.replace(STATE_PATH)


# --------------------------------------------------------------------------- #
# Jira
# --------------------------------------------------------------------------- #
class Jira:
    def __init__(self, site: str, email: str, token: str) -> None:
        self.site = site.rstrip("/")
        self.s = requests.Session()
        self.s.auth = (email, token)
        self.s.headers["Accept"] = "application/json"
        self.account_id: Optional[str] = None
        self.api: Optional[str] = None  # baza URL do REST API – ustalana w me()

    def _gateway(self) -> str:
        """Tokeny z zakresami działają tylko przez bramkę api.atlassian.com/ex/jira/{cloudId}."""
        r = requests.get(f"{self.site}/_edge/tenant_info", timeout=20)
        r.raise_for_status()
        return f"https://api.atlassian.com/ex/jira/{r.json()['cloudId']}"

    def me(self) -> str:
        if not self.account_id:
            # 1) zwykły token → bezpośrednio na stronę, 2) token z zakresami → bramka
            last_exc: Optional[Exception] = None
            for base in (self.site, None):
                try:
                    base = base or self._gateway()
                    r = self.s.get(f"{base}/rest/api/3/myself", timeout=20)
                    r.raise_for_status()
                    self.account_id, self.api = r.json()["accountId"], base
                    log.info("Jira: połączono przez %s", base)
                    break
                except requests.HTTPError as e:
                    last_exc = e
                    if e.response is None or e.response.status_code not in (401, 403):
                        raise
            if not self.account_id:
                raise RuntimeError(f"Jira odrzuca token (401) – sprawdź token i zakresy ({last_exc})")
        return self.account_id

    def search(self, jql: str) -> List[Dict[str, Any]]:
        r = self.s.get(
            f"{self.api}/rest/api/3/search/jql",
            params={"jql": jql, "maxResults": 50,
                    "fields": "summary,status,assignee,updated,comment"},
            timeout=30,
        )
        r.raise_for_status()
        return r.json().get("issues", [])

    def browse(self, key: str) -> str:
        return f"{self.site}/browse/{key}"


def poll_jira(cfg: Dict[str, Any], jira: Jira, state: State) -> List[Dict[str, Any]]:
    me = jira.me()
    issues = jira.search(cfg["jira_jql"])
    seen = state.section("jira")
    first_run = not seen.get("_initialized")
    items = []

    for it in issues:
        key = it["key"]
        f = it.get("fields", {})
        summary = f.get("summary", "")
        status = (f.get("status") or {}).get("name", "")
        done = ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "done"
        assignee = (f.get("assignee") or {}).get("accountId")
        comments = ((f.get("comment") or {}).get("comments")) or []
        last_c = comments[-1] if comments else None
        last_c_id = last_c.get("id") if last_c else None
        url = jira.browse(key)

        prev = seen.get(key)
        if not first_run:
            if assignee == me and (prev is None or prev.get("assignee") != me):
                notify("Jira: nowy task dla Ciebie", short(summary, 120), key, url, f"jira-{key}")
            elif prev is not None:
                if cfg["jira_notify_status_changes"] and prev.get("status") != status:
                    notify(f"Jira: {key}", f"{prev.get('status')} → {status}",
                           short(summary), url, f"jira-{key}")
                if (cfg["jira_notify_comments"] and last_c_id and last_c_id != prev.get("last_comment")
                        and (last_c.get("author") or {}).get("accountId") != me):
                    who = (last_c.get("author") or {}).get("displayName", "Ktoś")
                    notify(f"Jira: {who} skomentował(a) {key}",
                           short(adf_to_text(last_c.get("body")), 200), short(summary), url,
                           f"jira-{key}")

        seen[key] = {"status": status, "assignee": assignee, "last_comment": last_c_id}
        if assignee == me and not done:
            items.append({"id": f"jira-{key}", "ver": f.get("updated"),
                          "title": f"{key} · {short(summary, 50)}  [{status}]",
                          "sub": f"zaktualizowano {fmt_when_iso(f.get('updated'))}",
                          "url": url})

    seen["_initialized"] = True
    state.save()
    return items


# --------------------------------------------------------------------------- #
# Bitbucket
# --------------------------------------------------------------------------- #
class Bitbucket:
    API = "https://api.bitbucket.org/2.0"

    def __init__(self, email: str, token: str, workspace: str) -> None:
        self.s = requests.Session()
        self.s.auth = (email, token)
        self.s.headers["Accept"] = "application/json"
        self.ws = workspace
        self.uuid: Optional[str] = None

    def me(self) -> str:
        if not self.uuid:
            r = self.s.get(f"{self.API}/user", timeout=20)
            r.raise_for_status()
            self.uuid = r.json()["uuid"]
        return self.uuid

    def prs(self, repo: str, q: str) -> List[Dict[str, Any]]:
        out, url = [], f"{self.API}/repositories/{self.ws}/{repo}/pullrequests"
        params: Optional[Dict[str, Any]] = {"q": q, "pagelen": 50,
                                            "fields": "+values.participants,+values.comment_count"}
        while url and len(out) < 200:
            r = self.s.get(url, params=params, timeout=30)
            r.raise_for_status()
            j = r.json()
            out += j.get("values", [])
            url, params = j.get("next"), None
        return out

    def pr(self, repo: str, pr_id: int) -> Dict[str, Any]:
        r = self.s.get(f"{self.API}/repositories/{self.ws}/{repo}/pullrequests/{pr_id}", timeout=30)
        r.raise_for_status()
        return r.json()


def poll_bitbucket(cfg: Dict[str, Any], bb: Bitbucket, state: State) -> Dict[str, List[Dict[str, Any]]]:
    me = bb.me()
    seen = state.section("bitbucket")
    first_run = not seen.get("_initialized")
    to_review, mine = [], []

    for repo in cfg["bitbucket_repos"]:
        # PR-y, w których jesteś reviewerem
        for pr in bb.prs(repo, f'state="OPEN" AND reviewers.uuid="{me}"'):
            k = f"{repo}#{pr['id']}"
            url = pr["links"]["html"]["href"]
            author = (pr.get("author") or {}).get("display_name", "?")
            if not first_run and k not in seen.get("review", {}):
                notify("Bitbucket: nowy PR do review", short(pr.get("title", ""), 150),
                       f"{author} · {k}", url, f"bb-{k}")
            seen.setdefault("review", {})[k] = True
            my_part = next((p for p in pr.get("participants") or []
                            if (p.get("user") or {}).get("uuid") == me), {})
            if my_part.get("approved"):
                continue  # już zatwierdzone – nie czeka na Ciebie
            mark = " (prosiłeś o zmiany)" if my_part.get("state") == "changes_requested" else ""
            to_review.append({
                "id": f"bb-review-{k}", "ver": pr.get("updated_on"),
                "title": f"#{pr['id']} · {short(pr.get('title', ''), 48)} — {author}{mark}",
                "sub": f"zaktualizowano {fmt_when_iso(pr.get('updated_on'))} · "
                       f"💬 {pr.get('comment_count', 0)}",
                "url": url})

        # Twoje PR-y – komentarze, approve, prośby o zmiany
        for pr in bb.prs(repo, f'state="OPEN" AND author.uuid="{me}"'):
            k = f"{repo}#{pr['id']}"
            url = pr["links"]["html"]["href"]
            prev = seen.setdefault("mine", {}).get(k)
            cc = pr.get("comment_count", 0)
            participants = pr.get("participants")
            if participants is None:  # API nie zwróciło – dociągnij szczegóły
                participants = bb.pr(repo, pr["id"]).get("participants", [])
            parts = [p for p in participants if (p.get("user") or {}).get("uuid") != me]
            approved = sorted(p["user"].get("display_name", "?") for p in parts if p.get("approved"))
            changes = sorted(p["user"].get("display_name", "?") for p in parts
                             if p.get("state") == "changes_requested")
            if not first_run and prev is not None:
                title = short(pr.get("title", ""), 120)
                if cc > prev.get("comments", 0):
                    notify(f"Bitbucket: nowe komentarze w Twoim PR #{pr['id']}", title,
                           f"+{cc - prev.get('comments', 0)} komentarz(y)", url, f"bb-{k}")
                for who in set(approved) - set(prev.get("approved", [])):
                    notify(f"Bitbucket: {who} zatwierdził(a) PR ✅", title, k, url, f"bb-{k}")
                for who in set(changes) - set(prev.get("changes", [])):
                    notify(f"Bitbucket: {who} prosi o zmiany", title, k, url, f"bb-{k}")
            seen["mine"][k] = {"comments": cc, "approved": approved, "changes": changes,
                               "updated": pr.get("updated_on")}
            badge = f" ✅{len(approved)}" if approved else ""
            badge += " ⚠️ zmiany" if changes else ""
            sub = []
            if approved:
                sub.append("zatwierdzili: " + ", ".join(approved))
            if changes:
                sub.append("prośba o zmiany: " + ", ".join(changes))
            sub.append(f"💬 {cc} · zaktualizowano {fmt_when_iso(pr.get('updated_on'))}")
            mine.append({"id": f"bb-mine-{k}", "ver": pr.get("updated_on"),
                         "title": f"#{pr['id']} · {short(pr.get('title', ''), 50)}{badge}",
                         "sub": " · ".join(sub), "url": url})

    seen["_initialized"] = True
    state.save()
    return {"review": to_review, "mine": mine}


# --------------------------------------------------------------------------- #
# Slack (opcjonalnie)
# --------------------------------------------------------------------------- #
class Slack:
    API = "https://slack.com/api"

    def __init__(self, token: str) -> None:
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.user_id: Optional[str] = None

    def call(self, method: str, **params: Any) -> Dict[str, Any]:
        r = self.s.get(f"{self.API}/{method}", params=params, timeout=30)
        r.raise_for_status()
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"Slack {method}: {j.get('error')}")
        return j

    def me(self) -> str:
        if not self.user_id:
            self.user_id = self.call("auth.test")["user_id"]
        return self.user_id

    def search(self, query: str) -> List[Dict[str, Any]]:
        j = self.call("search.messages", query=query, sort="timestamp", sort_dir="desc", count=20)
        return (j.get("messages") or {}).get("matches", [])


def poll_slack(cfg: Dict[str, Any], slack: Slack, state: State) -> List[Dict[str, Any]]:
    me = slack.me()
    seen = state.section("slack")
    first_run = not seen.get("_initialized")
    ids = seen.setdefault("ids", [])
    items: Dict[str, Dict[str, Any]] = {}

    # wzmianki + DM-y do mnie
    for query, kind in ((f"<@{me}>", "wzmianka"), ("to:me", "DM")):
        for m in slack.search(query):
            if m.get("user") == me:
                continue
            mid = f"{(m.get('channel') or {}).get('id')}:{m.get('ts')}"
            if mid in items:
                continue
            who = m.get("username") or m.get("user") or "?"
            ch = m.get("channel") or {}
            where = "DM" if ch.get("is_im") or kind == "DM" else f"#{ch.get('name', '?')}"
            text = re.sub(r"<@\w+>", "@…", m.get("text", ""))
            url = m.get("permalink")
            items[mid] = {"id": f"slack-{mid}", "ver": "1",
                          "title": f"{who} ({where}): {short(text, 50)}", "url": url,
                          "sub": fmt_when(float(m.get("ts", 0))),
                          "ts": float(m.get("ts", 0))}
            if not first_run and mid not in ids:
                notify(f"Slack: {who}", short(text, 200), where, url, f"slack-{mid}")
                ids.append(mid)
            elif first_run:
                ids.append(mid)

    seen["ids"] = ids[-500:]
    seen["_initialized"] = True
    state.save()
    return sorted(items.values(), key=lambda x: -x["ts"])[:8]


# --------------------------------------------------------------------------- #
# Kalendarz macOS (EventKit) – działa z Outlookiem dodanym do aplikacji Kalendarz
# --------------------------------------------------------------------------- #
class Calendar:
    def __init__(self, names: List[str]) -> None:
        import EventKit  # pyobjc-framework-EventKit
        self.EK = EventKit
        self.store = EventKit.EKEventStore.alloc().init()
        self.names = set(names or [])
        self.granted = self._request_access()

    def _request_access(self) -> bool:
        done, result = threading.Event(), {"ok": False}

        def cb(granted, err):  # noqa: ANN001
            result["ok"] = bool(granted)
            done.set()

        if hasattr(self.store, "requestFullAccessToEventsWithCompletion_"):  # macOS 14+
            self.store.requestFullAccessToEventsWithCompletion_(cb)
        else:
            self.store.requestAccessToEntityType_completion_(self.EK.EKEntityTypeEvent, cb)
        done.wait(120)
        return result["ok"]

    def upcoming(self, hours: int = 72) -> List[Dict[str, Any]]:
        from Foundation import NSDate
        self.store.refreshSourcesIfNecessary()
        cals = None
        if self.names:
            cals = [c for c in self.store.calendarsForEntityType_(self.EK.EKEntityTypeEvent)
                    if c.title() in self.names] or None
        pred = self.store.predicateForEventsWithStartDate_endDate_calendars_(
            NSDate.dateWithTimeIntervalSinceNow_(-3600),
            NSDate.dateWithTimeIntervalSinceNow_(hours * 3600), cals)
        now = time.time()
        out = []
        for ev in self.store.eventsMatchingPredicate_(pred) or []:
            if ev.isAllDay():
                continue
            end = ev.endDate().timeIntervalSince1970()
            if end < now:
                continue
            declined = any(a.isCurrentUser() and a.participantStatus() == 3   # Declined
                           for a in (ev.attendees() or []))
            if declined:
                continue
            blob = " ".join(str(x) for x in (ev.URL() and ev.URL().absoluteString(),
                                             ev.location(), ev.notes()) if x)
            m = MEETING_LINK_RE.search(blob)
            organizer = ev.organizer()
            out.append({
                "id": str(ev.eventIdentifier()),
                "title": str(ev.title() or "(bez tytułu)"),
                "start": ev.startDate().timeIntervalSince1970(),
                "end": end,
                "link": m.group(0) if m else None,
                "location": str(ev.location() or ""),
                "organizer": str(organizer.name()) if organizer and organizer.name() else "",
            })
        return sorted(out, key=lambda e: e["start"])


class IcsCalendar:
    """Kalendarz z opublikowanego linku ICS (Outlook → Ustawienia → Kalendarz →
    Kalendarze udostępnione → Opublikuj kalendarz). Nie wymaga uprawnień macOS."""

    def __init__(self, url: str) -> None:
        self.url = url.strip().replace("webcal://", "https://", 1)

    def upcoming(self, hours: int = 72) -> List[Dict[str, Any]]:
        import icalendar
        import recurring_ical_events
        r = requests.get(self.url, timeout=30, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
            "Accept": "text/calendar, */*"})
        if r.status_code >= 400:
            raise RuntimeError(f"link ICS zwraca błąd {r.status_code} – sprawdź link "
                               "(musi kończyć się na .ics) albo poczekaj kilka minut po publikacji")
        cal = icalendar.Calendar.from_ical(r.content)
        now = datetime.now().astimezone()
        start = datetime.fromtimestamp(now.timestamp() - 3600).astimezone()
        end = datetime.fromtimestamp(now.timestamp() + hours * 3600).astimezone()
        out = []
        for ev in recurring_ical_events.of(cal).between(start, end):
            ds, de = ev.get("DTSTART"), ev.get("DTEND")
            if ds is None or not isinstance(ds.dt, datetime):
                continue  # wydarzenia całodniowe
            s = ds.dt if ds.dt.tzinfo else ds.dt.astimezone()
            e = (de.dt if de is not None else s)
            e = e if getattr(e, "tzinfo", None) else e.astimezone()
            if e.timestamp() < now.timestamp():
                continue
            if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                continue
            title = str(ev.get("SUMMARY", "(bez tytułu)"))
            if title.lower().startswith(("canceled:", "cancelled:", "anulowano:", "odwołane:")):
                continue
            blob = " ".join(str(ev.get(k, "")) for k in
                            ("X-MICROSOFT-SKYPETEAMSMEETINGURL", "URL", "LOCATION", "DESCRIPTION"))
            m = MEETING_LINK_RE.search(blob)
            org = ev.get("ORGANIZER")
            org_name = str(org.params.get("CN", "")) if org is not None and hasattr(org, "params") else ""
            out.append({
                "id": str(ev.get("UID", title)),
                "title": title,
                "start": s.timestamp(),
                "end": e.timestamp(),
                "link": m.group(0) if m else None,
                "location": str(ev.get("LOCATION", "")),
                "organizer": org_name,
            })
        return sorted(out, key=lambda x: x["start"])


def check_meetings(cfg: Dict[str, Any], events: List[Dict[str, Any]], state: State) -> None:
    seen = state.section("meetings")
    dismissed = state.section("dismissed")
    now = time.time()
    changed = False
    for ev in events:
        if f"meet-{ev['id']}|{int(ev['start'])}" in dismissed:
            continue  # oznaczone jako "Zrobione" – bez przypomnień
        left = ev["start"] - now
        for mins in sorted(cfg["meeting_reminder_minutes"]):
            k = f"{ev['id']}|{int(ev['start'])}|{mins}"
            if 0 <= left <= mins * 60 + 5 and k not in seen:
                # zaznacz też większe progi, żeby nie było dubli po starcie aplikacji
                for m2 in cfg["meeting_reminder_minutes"]:
                    if m2 >= mins:
                        seen[f"{ev['id']}|{int(ev['start'])}|{m2}"] = now
                when = "teraz" if left < 60 else f"za {round(left / 60)} min"
                notify(f"📅 Meeting {when}", ev["title"],
                       datetime.fromtimestamp(ev["start"]).strftime("%H:%M")
                       + (" · kliknij, aby dołączyć" if ev["link"] else ""),
                       ev["link"], f"meet-{ev['id']}")
                changed = True
                break
    # sprzątanie starych wpisów
    for k in [k for k, v in seen.items() if now - v > 2 * 86400]:
        del seen[k]
    if changed:
        state.save()


def make_jira(cfg: Dict[str, Any]) -> Any:
    """Zwraca klienta Jira albo tekst błędu."""
    tok = get_secret("jira")
    if not cfg.get("email"):
        return "brak maila w konfiguracji – uruchom ponownie install.sh"
    if not cfg.get("jira_site"):
        return "brak adresu Jiry (jira_site) w konfiguracji"
    if not tok:
        return "brak tokenu – uruchom: pingbar set jira"
    return Jira(cfg["jira_site"], cfg["email"], tok)


def make_bitbucket(cfg: Dict[str, Any]) -> Any:
    """Zwraca klienta Bitbucket albo tekst błędu."""
    tok = get_secret("bitbucket")
    if not cfg.get("email"):
        return "brak maila w konfiguracji – uruchom ponownie install.sh"
    if not cfg.get("bitbucket_workspace") or not cfg.get("bitbucket_repos"):
        return "brak workspace/repozytoriów (bitbucket_workspace, bitbucket_repos) w konfiguracji"
    if not tok:
        return "brak tokenu – uruchom: pingbar set bitbucket"
    return Bitbucket(cfg["email"], tok, cfg["bitbucket_workspace"])


# --------------------------------------------------------------------------- #
# Aplikacja w pasku menu
# --------------------------------------------------------------------------- #
class NotifierApp(rumps.App):
    def __init__(self) -> None:
        super().__init__(APP_NAME, title="🔔", quit_button=None)
        self.cfg = load_config()
        self.state = State()
        self.lock = threading.Lock()
        self.data: Dict[str, Any] = {"jira": [], "review": [], "mine": [], "slack": [],
                                     "meetings": [], "errors": {}, "updated": None}
        self.version = 0
        self.rendered_version = -1
        self.wake = threading.Event()
        self._build_menu()
        self.timer = rumps.Timer(self._tick, 3)
        self.timer.start()
        threading.Thread(target=self._atlassian_loop, daemon=True).start()
        if self.cfg["calendar_enabled"]:
            threading.Thread(target=self._calendar_loop, daemon=True).start()

    # ---- wątki w tle -------------------------------------------------------
    def _set(self, **kw: Any) -> None:
        with self.lock:
            self.data.update(kw)
            self.version += 1

    def _err(self, src: str, e: Optional[Exception]) -> None:
        with self.lock:
            if e is None:
                self.data["errors"].pop(src, None)
            else:
                log.exception("%s: %s", src, e)
                self.data["errors"][src] = short(str(e), 80)
            self.version += 1

    def _atlassian_loop(self) -> None:
        cfg = self.cfg
        jira = bb = slack = None
        if cfg["jira_enabled"]:
            jira = make_jira(cfg)
            if isinstance(jira, str):
                self._err("Jira", RuntimeError(jira))
                jira = None
        if cfg["bitbucket_enabled"]:
            bb = make_bitbucket(cfg)
            if isinstance(bb, str):
                self._err("Bitbucket", RuntimeError(bb))
                bb = None
        if cfg["slack_enabled"]:
            tok = get_secret("slack")
            if tok:
                slack = Slack(tok)
            else:
                self._err("Slack", RuntimeError("brak tokenu – uruchom: pingbar set slack"))

        while True:
            if jira:
                try:
                    self._set(jira=poll_jira(cfg, jira, self.state))
                    self._err("Jira", None)
                except Exception as e:  # noqa: BLE001
                    self._err("Jira", e)
            if bb:
                try:
                    r = poll_bitbucket(cfg, bb, self.state)
                    self._set(review=r["review"], mine=r["mine"])
                    self._err("Bitbucket", None)
                except Exception as e:  # noqa: BLE001
                    self._err("Bitbucket", e)
            if slack:
                try:
                    self._set(slack=poll_slack(cfg, slack, self.state))
                    self._err("Slack", None)
                except Exception as e:  # noqa: BLE001
                    self._err("Slack", e)
            self._set(updated=datetime.now().strftime("%H:%M"))
            self.wake.wait(max(30, int(cfg["poll_seconds"])))
            self.wake.clear()

    def _calendar_loop(self) -> None:
        ics_url = get_secret("calendar_ics")
        try:
            if ics_url:
                cal: Any = IcsCalendar(ics_url)
            else:
                cal = Calendar(self.cfg["calendar_names"])
                if not cal.granted:
                    self._err("Kalendarz", RuntimeError(
                        "brak dostępu – dodaj link ICS: pingbar set ics (patrz README)"))
                    return
        except Exception as e:  # noqa: BLE001
            self._err("Kalendarz", e)
            return
        last_fetch, events = 0.0, []
        while True:
            try:
                if time.time() - last_fetch > 120:
                    events = cal.upcoming()
                    last_fetch = time.time()
                    self._set(meetings=events)
                check_meetings(self.cfg, events, self.state)
                self._err("Kalendarz", None)
            except Exception as e:  # noqa: BLE001
                self._err("Kalendarz", e)
            time.sleep(15)

    # ---- "Zrobione" – ukrywanie pozycji --------------------------------------
    def _dismissed(self) -> Dict[str, Any]:
        return self.state.section("dismissed")

    def _visible(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        dis = self._dismissed()
        return [r for r in rows
                if not (r.get("id") in dis and dis[r["id"]].get("ver") == r.get("ver"))]

    def _dismiss(self, row: Dict[str, Any]) -> None:
        dis = self._dismissed()
        dis[row["id"]] = {"ver": row.get("ver"), "at": time.time()}
        for k in [k for k, v in dis.items() if time.time() - v.get("at", 0) > 30 * 86400]:
            del dis[k]
        self.state.save()
        with self.lock:
            self.version += 1
        self._tick(None)

    def _undismiss_all(self, _: Any) -> None:
        self._dismissed().clear()
        self.state.save()
        with self.lock:
            self.version += 1
        self._tick(None)

    # ---- UI (wątek główny) -------------------------------------------------
    def _tick(self, _: Any) -> None:
        with self.lock:
            v = self.version
            d = json.loads(json.dumps(self.data))
        d["meetings_rows"] = self._meeting_rows(d["meetings"])
        for k in ("review", "mine", "jira", "slack"):
            d[k] = self._visible(d[k])
        d["meetings_rows"] = self._visible(d["meetings_rows"])
        self._update_title(d)
        # przebuduj menu przy zmianie danych albo co minutę (żeby daty "Dziś/Jutro" były aktualne)
        minute = int(time.time() // 60)
        if v != self.rendered_version or minute != getattr(self, "_rendered_minute", None):
            self.rendered_version = v
            self._rendered_minute = minute
            self._build_menu(d)

    @staticmethod
    def _meeting_rows(meetings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        now = time.time()
        rows = []
        for m in meetings:
            if m["end"] <= now:
                continue
            live = m["start"] <= now
            end = datetime.fromtimestamp(m["end"]).strftime("%H:%M")
            when = f"TERAZ (do {end})" if live else f"{fmt_when(m['start'])}–{end}"
            sub = " · ".join(x for x in (
                f"organizator: {m['organizer']}" if m.get("organizer") else "",
                short(m.get("location", ""), 60)) if x)
            rows.append({"id": f"meet-{m['id']}|{int(m['start'])}", "ver": "1",
                         "title": f"{when}  {short(m['title'], 45)}" + ("  🔗" if m["link"] else ""),
                         "sub": sub, "url": m["link"], "open_label": "🎥 Dołącz do spotkania"})
        return rows

    def _update_title(self, d: Dict[str, Any]) -> None:
        parts = ["🔔"]
        if d["review"]:
            parts.append(f"PR {len(d['review'])}")
        if self.cfg["menu_bar_show_next_meeting"]:
            now = time.time()
            nxt = next((m for m in d["meetings"] if m["start"] > now - 300 and m["end"] > now), None)
            if nxt and nxt["start"] - now < 2 * 3600:
                left = nxt["start"] - now
                when = "teraz" if left < 60 else (f"{int(left // 60)}m" if left < 3600
                                                  else datetime.fromtimestamp(nxt["start"]).strftime("%H:%M"))
                parts.append(f"· {when} {short(nxt['title'], 18)}")
        if d["errors"]:
            parts.append("⚠️")
        title = " ".join(parts)
        if self.title != title:
            self.title = title

    def _row_item(self, row: Dict[str, Any], used: set) -> rumps.MenuItem:
        title = "   " + row["title"]
        while title in used:            # rumps wymaga unikalnych tytułów
            title += "​"
        used.add(title)
        item = rumps.MenuItem(title)
        if row.get("sub"):
            item.add(rumps.MenuItem(row["sub"]))
        if row.get("url"):
            item.add(rumps.MenuItem(row.get("open_label", "🔗 Otwórz"),
                                    callback=lambda _, u=row["url"]: open_url(u)))
        if row.get("id"):
            item.add(rumps.MenuItem("✓ Zrobione – ukryj",
                                    callback=lambda _, r=row: self._dismiss(r)))
        return item

    def _build_menu(self, d: Optional[Dict[str, Any]] = None) -> None:
        if d is None:
            d = dict(self.data, meetings_rows=[])
        items: List[Any] = []
        used: set = set()

        def section(header: str, rows: List[Dict[str, Any]], empty: str, limit: int = 10) -> None:
            items.append(rumps.MenuItem(f"{header} ({len(rows)})" if rows else header))
            if rows:
                for r in rows[:limit]:
                    items.append(self._row_item(r, used))
                if len(rows) > limit:
                    items.append(rumps.MenuItem(f"   … i {len(rows) - limit} więcej"))
            else:
                items.append(rumps.MenuItem("   " + empty))
            items.append(None)

        if self.cfg["calendar_enabled"]:
            section("📅 Meetingi (3 dni)", d["meetings_rows"], "brak zaplanowanych", 8)
        if self.cfg["bitbucket_enabled"]:
            section("👀 Czeka na Twoje review", d["review"], "nic nie czeka 🎉")
            section("🚀 Moje PR-y", d["mine"], "brak otwartych")
        if self.cfg["jira_enabled"]:
            section("📋 Moje taski (Jira)", d["jira"], "brak")
        if self.cfg["slack_enabled"]:
            section("💬 Slack – wzmianki i DM", d["slack"], "brak nowych wiadomości", 8)

        for src, msg in (d.get("errors") or {}).items():
            items.append(rumps.MenuItem(f"⚠️ {src}: {msg}"))
        if d.get("errors"):
            items.append(None)

        items.append(rumps.MenuItem(
            "Odśwież teraz" + (f"   (ostatnio {d['updated']})" if d.get("updated") else ""),
            callback=lambda _: self.wake.set()))
        n_hidden = len(self._dismissed())
        if n_hidden:
            items.append(rumps.MenuItem(f"Pokaż ukryte ({n_hidden})", callback=self._undismiss_all))
        items.append(rumps.MenuItem("Wyślij testowe powiadomienie",
                                    callback=lambda _: notify(APP_NAME, "Działa! 🎉")))
        items.append(rumps.MenuItem("Otwórz konfigurację",
                                    callback=lambda _: subprocess.run(["open", "-t", str(CONFIG_PATH)])))
        items.append(rumps.MenuItem("Pokaż log",
                                    callback=lambda _: subprocess.run(["open", "-a", "Console", str(LOG_PATH)])))
        items.append(None)
        items.append(rumps.MenuItem("Zakończ", callback=lambda _: rumps.quit_application()))

        self.menu.clear()
        self.menu = items


# --------------------------------------------------------------------------- #
# Komendy: set / doctor
# --------------------------------------------------------------------------- #
SECRETS = {  # nazwa w komendzie → (konto w pęku kluczy, opis)
    "jira": ("jira", "token Jiry"),
    "bitbucket": ("bitbucket", "token Bitbucket"),
    "slack": ("slack", "token Slack (xoxp-…)"),
    "ics": ("calendar_ics", "link ICS kalendarza Outlook"),
}


def set_secret(account: str, value: str) -> None:
    subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE,
                    "-a", account, "-w", value], check=True)


def restart_agent() -> None:
    try:
        subprocess.run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{LAUNCH_LABEL}"],
                       capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001
        pass


def cmd_set(name: str) -> int:
    import getpass
    if name not in SECRETS:
        print(f"Nieznana nazwa '{name}'. Dostępne: {', '.join(SECRETS)}")
        return 2
    account, label = SECRETS[name]
    print(f"Wklej {label} i wciśnij Enter.")
    print("(Wklejany tekst jest niewidoczny – to normalne. Ctrl+C anuluje.)")
    try:
        value = getpass.getpass("> ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nAnulowano.")
        return 1
    if not value:
        print("Pusto – nic nie zapisano.")
        return 1
    warn = []
    if name in ("jira", "bitbucket") and not value.startswith("ATATT"):
        warn.append("token Atlassian zwykle zaczyna się od 'ATATT' – czy to na pewno token?")
    if name == "slack" and not value.startswith("xoxp-"):
        warn.append("token Slack powinien zaczynać się od 'xoxp-'")
    if name == "ics":
        if not value.startswith(("https://", "webcal://", "http://")):
            warn.append("link powinien zaczynać się od https:// – czy skopiowałeś link, a nie coś innego?")
        if not value.lower().endswith(".ics"):
            warn.append("link ICS zwykle kończy się na '.ics' – może to link HTML?")
    if " " in value or "security add-generic-password" in value:
        warn.append("wklejony tekst wygląda na komendę, a nie na token/link")
    if name == "ics" and not value.startswith(("https://", "webcal://", "http://")):
        print("✗ To nie jest link – nic nie zapisano. Skopiuj link ICS z Outlooka i spróbuj ponownie.")
        return 1
    set_secret(account, value)
    if name == "slack" and CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text())
        if not cfg.get("slack_enabled"):
            cfg["slack_enabled"] = True
            CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
            print("✓ Włączono Slacka w konfiguracji")
    print(f"✓ Zapisano w pęku kluczy ({len(value)} znaków, koniec: …{value[-12:] if name == 'ics' else '***'})")
    for w in warn:
        print(f"⚠️  {w}")
    print("Sprawdzam połączenie…")
    rc = cmd_doctor(only=name)
    restart_agent()
    print("Aplikacja uruchomiona ponownie.")
    return rc


def cmd_doctor(only: Optional[str] = None) -> int:
    cfg = load_config()
    ok_all = True

    def line(ok: Optional[bool], name: str, msg: str) -> None:
        nonlocal ok_all
        mark = "✓" if ok else ("–" if ok is None else "✗")
        if ok is False:
            ok_all = False
        print(f"  {mark} {name:<12} {msg}")

    if only is None:
        print(f"Pingbar – diagnostyka  ({CONFIG_PATH})")
        line(bool(cfg.get("email")), "Mail", cfg.get("email") or "brak – uruchom ponownie install.sh")
        tn = _terminal_notifier()
        line(True if tn else None, "Powiadom.",
             "terminal-notifier OK (kliknięcie otwiera link)" if tn
             else "bez terminal-notifier – działa, ale kliknięcie nie otwiera linku (brew install terminal-notifier)")
        try:
            r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LAUNCH_LABEL}"],
                               capture_output=True, text=True, timeout=10)
            running = r.returncode == 0 and "state = running" in r.stdout
        except Exception:  # noqa: BLE001
            running = False
        line(running, "Aplikacja", "działa w tle" if running else "nie działa – uruchom: pingbar restart")

    if only in (None, "jira") and cfg.get("jira_enabled"):
        j = make_jira(cfg)
        if isinstance(j, str):
            line(False, "Jira", j)
        else:
            try:
                j.me()
                n = len(j.search(cfg["jira_jql"]))
                via = "token z zakresami" if "api.atlassian.com" in (j.api or "") else "zwykły token"
                line(True, "Jira", f"OK ({via}), zadań w filtrze: {n}")
            except Exception as e:  # noqa: BLE001
                tok = get_secret("jira") or ""
                hint = " – token ma dokładnie 128 znaków, pewnie jest ucięty" if len(tok) == 128 else ""
                line(False, "Jira", f"{short(str(e), 110)}{hint}")
                print("               → utwórz token z zakresami (patrz README) i: pingbar set jira")

    if only in (None, "bitbucket") and cfg.get("bitbucket_enabled"):
        b = make_bitbucket(cfg)
        if isinstance(b, str):
            line(False, "Bitbucket", b)
        else:
            try:
                b.me()
                counts = []
                for repo in cfg["bitbucket_repos"]:
                    n_open = len(b.prs(repo, 'state="OPEN"'))
                    counts.append(f"{repo}: {n_open} otwartych PR")
                line(True, "Bitbucket", "OK – " + ", ".join(counts))
            except Exception as e:  # noqa: BLE001
                line(False, "Bitbucket", short(str(e), 110))
                print("               → sprawdź zakresy tokenu i nazwy repozytoriów, potem: pingbar set bitbucket")

    if only in (None, "ics") and cfg.get("calendar_enabled"):
        url = get_secret("calendar_ics")
        if url:
            try:
                n = len(IcsCalendar(url).upcoming())
                line(True, "Kalendarz", f"OK (link ICS), meetingów w 3 dni: {n}")
            except Exception as e:  # noqa: BLE001
                line(False, "Kalendarz", short(str(e), 110))
                print("               → skopiuj link ICS jeszcze raz i: pingbar set ics")
        elif only is None:
            line(None, "Kalendarz", "brak linku ICS – używam Kalendarza macOS (zalecany link ICS: pingbar set ics)")

    if only in (None, "slack") and cfg.get("slack_enabled"):
        tok = get_secret("slack")
        if not tok:
            line(False, "Slack", "brak tokenu – pingbar set slack")
        else:
            try:
                Slack(tok).me()
                line(True, "Slack", "OK")
            except Exception as e:  # noqa: BLE001
                line(False, "Slack", short(str(e), 110))
    elif only is None:
        line(None, "Slack", "wyłączony")

    return 0 if ok_all else 1


def run_app() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(LOG_PATH), level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    # ukryj ikonkę w Docku – zostaje tylko pasek menu
    try:
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception:  # noqa: BLE001
        pass
    log.info("Start %s", APP_NAME)
    NotifierApp().run()


def main() -> None:
    import sys
    args = sys.argv[1:]
    if not args:
        run_app()
    elif args[0] == "set" and len(args) == 2:
        sys.exit(cmd_set(args[1]))
    elif args[0] == "doctor":
        sys.exit(cmd_doctor())
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
