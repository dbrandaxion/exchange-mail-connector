"""Parse EWS SOAP responses into plain dicts.

Adapted and extended from the eas-poc project's app/ews/soap_parser.py.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

T = "http://schemas.microsoft.com/exchange/services/2006/types"
M = "http://schemas.microsoft.com/exchange/services/2006/messages"
S = "http://schemas.xmlsoap.org/soap/envelope/"


class EwsError(Exception):
    """Exchange answered, but with an error."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


def _t(local: str) -> str:
    return f"{{{T}}}{local}"


def _m(local: str) -> str:
    return f"{{{M}}}{local}"


def _text(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    return (el.text or "").strip() or None


def _bool(el: ET.Element | None) -> bool | None:
    value = _text(el)
    return None if value is None else value.lower() == "true"


def parse_root(xml: str) -> ET.Element:
    """Parse a response and raise EwsError on a SOAP fault or an Error response."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise EwsError(f"Exchange returned something that is not XML ({exc})") from exc
    fault = root.find(f".//{{{S}}}Fault")
    if fault is not None:
        raise EwsError("EWS SOAP fault: " + (_text(fault.find("faultstring")) or "unknown"))
    for msg in root.iter():
        if msg.get("ResponseClass") == "Error":
            code = _text(msg.find(_m("ResponseCode"))) or ""
            desc = _text(msg.find(_m("MessageText"))) or ""
            raise EwsError(f"EWS error {code}: {desc}".strip(), code=code)
    return root


# ── Time ──────────────────────────────────────────────────────────────────────

def to_local(value: str | None, tz: str) -> str | None:
    """EWS sends UTC ('2026-12-12T16:00:00Z'); return ISO 8601 in the given zone."""
    if not value:
        return value
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(tz)).isoformat()


# ── Shared pieces ─────────────────────────────────────────────────────────────

def _mailbox(el: ET.Element | None) -> dict[str, str | None] | None:
    if el is None:
        return None
    box = el if el.tag == _t("Mailbox") else el.find(_t("Mailbox"))
    if box is None:
        return None
    return {"name": _text(box.find(_t("Name"))), "email": _text(box.find(_t("EmailAddress")))}


def _children(el: ET.Element | None) -> list[ET.Element]:
    return [] if el is None else list(el)


def _mailbox_list(el: ET.Element | None) -> list[dict[str, str | None]]:
    if el is None:
        return []
    return [m for m in (_mailbox(b) for b in el.findall(_t("Mailbox"))) if m]


def _attendees(el: ET.Element | None) -> list[dict[str, Any]]:
    if el is None:
        return []
    out = []
    for att in el.findall(_t("Attendee")):
        box = _mailbox(att)
        if box:
            box["response"] = _text(att.find(_t("ResponseType")))
            out.append(box)
    return out


# ── Mail ──────────────────────────────────────────────────────────────────────

def parse_folders(xml: str) -> list[dict[str, Any]]:
    root = parse_root(xml)
    folders = []
    for folder in root.iter(_t("Folder")):
        fid = folder.find(_t("FolderId"))
        if fid is None:
            continue
        folder_class = _text(folder.find(_t("FolderClass")))
        if folder_class and (not folder_class.startswith("IPF.Note")
                             or folder_class == "IPF.Note.OutlookHomepage"):  # RSS feed folders
            continue
        folders.append({
            "id": fid.get("Id", ""),
            "name": _text(folder.find(_t("DisplayName"))) or "",
            "total": int(_text(folder.find(_t("TotalCount"))) or 0),
            "unread": int(_text(folder.find(_t("UnreadCount"))) or 0),
        })
    return folders


def _message_summary(msg: ET.Element, tz: str) -> dict[str, Any] | None:
    iid = msg.find(_t("ItemId"))
    if iid is None:
        return None
    return {
        "id": iid.get("Id", ""),
        "subject": _text(msg.find(_t("Subject"))),
        "from": _mailbox(msg.find(_t("From"))),
        "received": to_local(_text(msg.find(_t("DateTimeReceived"))), tz),
        "is_read": _bool(msg.find(_t("IsRead"))),
        "has_attachments": _bool(msg.find(_t("HasAttachments"))),
        "importance": _text(msg.find(_t("Importance"))),
    }


def parse_find_messages(xml: str, tz: str) -> dict[str, Any]:
    root = parse_root(xml)
    messages = []
    for msg in root.iter(_t("Message")):
        parsed = _message_summary(msg, tz)
        if parsed:
            messages.append(parsed)
    root_folder = root.find(f".//{_m('RootFolder')}")
    total = None
    last = None
    if root_folder is not None:
        if root_folder.get("TotalItemsInView") is not None:
            total = int(root_folder.get("TotalItemsInView"))
        if root_folder.get("IncludesLastItemInRange") is not None:
            last = root_folder.get("IncludesLastItemInRange").lower() == "true"
    return {"messages": messages, "total_in_folder_view": total, "more_available": None if last is None else not last}


def parse_message(xml: str, tz: str, max_body_chars: int) -> dict[str, Any]:
    root = parse_root(xml)
    for msg in root.iter(_t("Message")):
        parsed = _message_summary(msg, tz)
        if not parsed:
            continue
        body = _text(msg.find(_t("Body"))) or ""
        truncated = len(body) > max_body_chars
        parsed.update({
            "to": _mailbox_list(msg.find(_t("ToRecipients"))),
            "cc": _mailbox_list(msg.find(_t("CcRecipients"))),
            "sent": to_local(_text(msg.find(_t("DateTimeSent"))), tz),
            "attachments": [
                {
                    "name": _text(a.find(_t("Name"))),
                    "content_type": _text(a.find(_t("ContentType"))),
                    "size": int(_text(a.find(_t("Size"))) or 0) or None,
                }
                for a in _children(msg.find(_t("Attachments")))
            ],
            "body": body[:max_body_chars],
            "body_truncated": truncated,
        })
        return parsed
    raise EwsError("Exchange returned no message for that id")


# ── Calendar ──────────────────────────────────────────────────────────────────

def _event(item: ET.Element, tz: str) -> dict[str, Any] | None:
    iid = item.find(_t("ItemId"))
    if iid is None:
        return None
    organizer = item.find(_t("Organizer"))
    return {
        "id": iid.get("Id", ""),
        "subject": _text(item.find(_t("Subject"))),
        "start": to_local(_text(item.find(_t("Start"))), tz),
        "end": to_local(_text(item.find(_t("End"))), tz),
        "all_day": bool(_bool(item.find(_t("IsAllDayEvent")))),
        "location": _text(item.find(_t("Location"))),
        "organizer": _mailbox(organizer),
        "my_response": _text(item.find(_t("MyResponseType"))),
        "cancelled": bool(_bool(item.find(_t("IsCancelled")))),
        "recurring": bool(_bool(item.find(_t("IsRecurring")))),
    }


def parse_calendar_view(xml: str, tz: str) -> list[dict[str, Any]]:
    root = parse_root(xml)
    return [e for e in (_event(i, tz) for i in root.iter(_t("CalendarItem"))) if e]


def parse_calendar_item(xml: str, tz: str, max_body_chars: int) -> dict[str, Any]:
    root = parse_root(xml)
    for item in root.iter(_t("CalendarItem")):
        event = _event(item, tz)
        if not event:
            continue
        body = _text(item.find(_t("Body"))) or ""
        event.update({
            "required_attendees": _attendees(item.find(_t("RequiredAttendees"))),
            "optional_attendees": _attendees(item.find(_t("OptionalAttendees"))),
            "body": body[:max_body_chars],
            "body_truncated": len(body) > max_body_chars,
        })
        return event
    raise EwsError("Exchange returned no calendar item for that id")


# ── Contacts / directory ─────────────────────────────────────────────────────

def _entries(el: ET.Element | None) -> dict[str, str]:
    if el is None:
        return {}
    return {e.get("Key", ""): _text(e) for e in el.findall(_t("Entry")) if _text(e)}


def parse_resolve_names(xml: str) -> list[dict[str, Any]]:
    try:
        root = parse_root(xml)
    except EwsError as exc:
        if exc.code == "ErrorNameResolutionNoResults":
            return []
        raise
    people = []
    for res in root.iter(_t("Resolution")):
        box = _mailbox(res) or {"name": None, "email": None}
        contact = res.find(_t("Contact"))
        person: dict[str, Any] = {"name": box["name"], "email": box["email"]}
        source = _text(contact.find(_t("ContactSource"))) if contact is not None else None
        person["source"] = "directory" if source == "ActiveDirectory" else "contacts"
        if contact is not None:
            phones = _entries(contact.find(_t("PhoneNumbers")))
            emails = _entries(contact.find(_t("EmailAddresses")))
            person.update({
                "name": _text(contact.find(_t("DisplayName"))) or person["name"],
                "company": _text(contact.find(_t("CompanyName"))),
                "title": _text(contact.find(_t("JobTitle"))),
                "department": _text(contact.find(_t("Department"))),
                "office": _text(contact.find(_t("OfficeLocation"))),
                "phones": phones or None,
                "other_emails": sorted({v.removeprefix("SMTP:").removeprefix("smtp:")
                                        for v in emails.values()} - {person["email"]}) or None,
            })
        people.append({k: v for k, v in person.items() if v not in (None, "", [])})
    return people
