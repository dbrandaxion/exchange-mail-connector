"""Talk to Exchange Web Services, and the read-only operations the tools use.

The HTTP layer follows eas-poc's app/ews/client.py: NTLM (or Basic) auth with
requests + requests-ntlm, run in a worker thread so the async server stays free.
The transport is injectable so tests can run without an Exchange server.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import parse, soap
from .config import Settings
from .parse import EwsError

log = logging.getLogger("connector.ews")

Transport = Callable[[str], str]

FOLDER_ALIASES = {
    "inbox": "inbox",
    "sent": "sentitems", "sent items": "sentitems", "sentitems": "sentitems",
    "deleted": "deleteditems", "deleted items": "deleteditems", "trash": "deleteditems",
    "deleteditems": "deleteditems",
    "drafts": "drafts",
    "junk": "junkemail", "junk email": "junkemail", "spam": "junkemail", "junkemail": "junkemail",
    "outbox": "outbox",
}


def requests_transport(settings: Settings) -> Transport:
    """Blocking HTTP transport. Imported lazily so tests don't need requests-ntlm.

    NTLM signs in a TCP connection, not a request, and requests-ntlm returns the
    connection to the session's pool between its steps. Two requests sharing a
    session can swap connections there, and Exchange then rejects both with a 401.
    So a session only ever serves one request at a time; idle ones are reused.
    """
    import requests

    def new_session() -> requests.Session:
        session = requests.Session()
        if settings.exchange_auth == "basic":
            session.auth = (settings.exchange_username, settings.exchange_password)
        else:
            from requests_ntlm import HttpNtlmAuth

            session.auth = HttpNtlmAuth(settings.exchange_username, settings.exchange_password)
        session.headers.update({"Content-Type": "text/xml; charset=utf-8", "Accept": "text/xml"})
        return session

    idle: list[requests.Session] = []  # append and pop are atomic
    url = settings.ews_endpoint

    def send(body: str) -> str:
        try:
            session = idle.pop()
        except IndexError:
            session = new_session()
        try:
            resp = session.post(url, data=body.encode("utf-8"), verify=settings.verify_ssl, timeout=30)
        except BaseException:
            session.close()
            raise
        if resp.status_code == 401:
            session.close()
            raise EwsError("Exchange rejected the sign-in (HTTP 401). If other requests work, try this "
                           "one again. If every request fails, the Exchange user name or password "
                           "saved in the connector is wrong or has changed.")
        idle.append(session)
        if resp.status_code >= 400 and "Fault" not in resp.text:
            raise EwsError(f"Exchange returned HTTP {resp.status_code}")
        return resp.text

    return send


class Exchange:
    def __init__(self, settings: Settings, transport: Transport | None = None):
        self.settings = settings
        self._transport = transport or requests_transport(settings)
        self._folder_cache: list[dict[str, Any]] | None = None

    @property
    def tz(self) -> str:
        return self.settings.timezone

    async def _call(self, body: str) -> str:
        try:
            return await asyncio.to_thread(self._transport, body)
        except EwsError:
            raise
        except Exception as exc:  # network, TLS, timeouts
            log.warning("EWS request failed: %s", type(exc).__name__)
            raise EwsError(f"Could not reach Exchange ({type(exc).__name__})") from exc

    # ── Setup check ─────────────────────────────────────────────────────────
    async def check_access(self) -> None:
        parse.parse_root(await self._call(soap.check_access()))

    # ── Mail ────────────────────────────────────────────────────────────────
    async def list_folders(self, refresh: bool = False) -> list[dict[str, Any]]:
        if self._folder_cache is None or refresh:
            self._folder_cache = parse.parse_folders(await self._call(soap.find_mail_folders()))
        return self._folder_cache

    async def resolve_folder(self, folder: str | None) -> str:
        """Accept a well-known name ('inbox', 'sent'), a folder's display name, or its id."""
        name = (folder or "inbox").strip()
        alias = FOLDER_ALIASES.get(name.lower())
        if alias:
            return alias
        for refresh in (False, True):
            folders = await self.list_folders(refresh=refresh)
            for f in folders:
                if f["id"] == name:
                    return name
            matches = [f for f in folders if f["name"].lower() == name.lower()]
            if len(matches) == 1:
                return matches[0]["id"]
            if len(matches) > 1:
                raise EwsError(f"More than one folder is called '{name}'. Use its id from list_mail_folders.")
        raise EwsError(f"No mail folder called '{name}'. Use list_mail_folders to see them.")

    async def list_messages(self, folder: str | None, limit: int, offset: int,
                            unread_only: bool, query: str | None) -> dict[str, Any]:
        folder_id = await self.resolve_folder(folder)
        xml = await self._call(soap.find_messages(folder_id, limit, offset, unread_only, query))
        result = parse.parse_find_messages(xml, self.tz)
        if unread_only and query:
            result["messages"] = [m for m in result["messages"] if m.get("is_read") is False]
        return result

    async def read_message(self, message_id: str) -> dict[str, Any]:
        xml = await self._call(soap.get_message(message_id))
        return parse.parse_message(xml, self.tz, self.settings.max_body_chars)

    # ── Calendar ────────────────────────────────────────────────────────────
    def _to_utc(self, value: str, end_of_day: bool) -> datetime:
        """Dates or datetimes; values without a zone are read in the user's time zone."""
        zone = ZoneInfo(self.tz)
        value = value.strip()
        try:
            if len(value) == 10:
                d = date.fromisoformat(value)
                dt = datetime.combine(d + timedelta(days=1) if end_of_day else d, time.min, zone)
            else:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=zone)
        except ValueError as exc:
            raise EwsError(f"'{value}' is not a date (YYYY-MM-DD) or ISO date-time") from exc
        return dt.astimezone(timezone.utc)

    async def list_events(self, start: str, end: str | None, limit: int) -> list[dict[str, Any]]:
        start_utc = self._to_utc(start, end_of_day=False)
        end_utc = self._to_utc(end, end_of_day=True) if end else start_utc + timedelta(days=1)
        if end_utc <= start_utc:
            raise EwsError("The end must be after the start")
        if end_utc - start_utc > timedelta(days=366):
            raise EwsError("Ask for at most one year of calendar at a time")
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        xml = await self._call(soap.calendar_view(start_utc.strftime(fmt), end_utc.strftime(fmt), limit))
        return parse.parse_calendar_view(xml, self.tz)

    async def get_event(self, event_id: str) -> dict[str, Any]:
        xml = await self._call(soap.get_calendar_item(event_id))
        return parse.parse_calendar_item(xml, self.tz, self.settings.max_body_chars)

    # ── People ──────────────────────────────────────────────────────────────
    async def find_people(self, query: str) -> list[dict[str, Any]]:
        return parse.parse_resolve_names(await self._call(soap.resolve_names(query)))
