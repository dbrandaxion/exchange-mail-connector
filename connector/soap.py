"""Build EWS SOAP request envelopes.

Adapted and extended from the eas-poc project's app/ews/soap_builder.py.
Every value that comes from a caller is escaped, both in element text and in
attributes, so ids or search text cannot change the request's structure.
"""
from __future__ import annotations

from xml.sax.saxutils import escape

SERVER_VERSION = "Exchange2010_SP2"

_ENVELOPE_OPEN = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<soap:Envelope'
    ' xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"'
    ' xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types"'
    ' xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages">'
    "<soap:Header>"
    f'<t:RequestServerVersion Version="{SERVER_VERSION}"/>'
    "</soap:Header>"
    "<soap:Body>"
)
_ENVELOPE_CLOSE = "</soap:Body></soap:Envelope>"

DISTINGUISHED_FOLDERS = {
    "inbox", "sentitems", "deleteditems", "drafts", "junkemail", "outbox",
    "msgfolderroot", "archivemsgfolderroot",
}


def wrap(body: str) -> str:
    return _ENVELOPE_OPEN + body + _ENVELOPE_CLOSE


def text(value: object) -> str:
    """Escape for element text."""
    return escape(str(value))


def attr(value: object) -> str:
    """Escape for a double-quoted attribute value."""
    return escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _fields(*uris: str) -> str:
    return "".join(f'<t:FieldURI FieldURI="{u}"/>' for u in uris)


def folder_ref(folder_id: str) -> str:
    if folder_id in DISTINGUISHED_FOLDERS:
        return f'<t:DistinguishedFolderId Id="{attr(folder_id)}"/>'
    return f'<t:FolderId Id="{attr(folder_id)}"/>'


# ── Mail ──────────────────────────────────────────────────────────────────────

def find_mail_folders() -> str:
    return wrap(
        '<m:FindFolder Traversal="Deep">'
        "<m:FolderShape><t:BaseShape>Default</t:BaseShape>"
        "<t:AdditionalProperties>"
        + _fields("folder:FolderClass", "folder:ParentFolderId")
        + "</t:AdditionalProperties></m:FolderShape>"
        '<m:IndexedPageFolderView MaxEntriesReturned="1000" Offset="0" BasePoint="Beginning"/>'
        "<m:ParentFolderIds>"
        '<t:DistinguishedFolderId Id="msgfolderroot"/>'
        "</m:ParentFolderIds>"
        "</m:FindFolder>"
    )


_UNREAD_RESTRICTION = (
    "<m:Restriction><t:IsEqualTo>"
    '<t:FieldURI FieldURI="message:IsRead"/>'
    '<t:FieldURIOrConstant><t:Constant Value="false"/></t:FieldURIOrConstant>'
    "</t:IsEqualTo></m:Restriction>"
)


def find_messages(
    folder_id: str = "inbox",
    limit: int = 25,
    offset: int = 0,
    unread_only: bool = False,
    query: str | None = None,
) -> str:
    """List or search messages in one folder, newest first.

    `query` is an Exchange search string (AQS), e.g. `from:alex invoice`.
    EWS does not allow a Restriction together with a QueryString, so when both
    are asked for, unread filtering is left to the caller.
    """
    restriction = _UNREAD_RESTRICTION if unread_only and not query else ""
    query_xml = f"<m:QueryString>{text(query)}</m:QueryString>" if query else ""
    return wrap(
        '<m:FindItem Traversal="Shallow">'
        "<m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>"
        "<t:AdditionalProperties>"
        + _fields(
            "item:Subject", "message:From", "item:DateTimeReceived",
            "message:IsRead", "item:HasAttachments", "item:Importance",
        )
        + "</t:AdditionalProperties></m:ItemShape>"
        f'<m:IndexedPageItemView MaxEntriesReturned="{int(limit)}" Offset="{int(offset)}" BasePoint="Beginning"/>'
        + restriction
        + "<m:SortOrder><t:FieldOrder Order=\"Descending\">"
        '<t:FieldURI FieldURI="item:DateTimeReceived"/>'
        "</t:FieldOrder></m:SortOrder>"
        "<m:ParentFolderIds>" + folder_ref(folder_id) + "</m:ParentFolderIds>"
        + query_xml
        + "</m:FindItem>"
    )


def get_message(item_id: str) -> str:
    return wrap(
        "<m:GetItem>"
        "<m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>"
        "<t:BodyType>Text</t:BodyType>"
        "<t:AdditionalProperties>"
        + _fields(
            "item:Subject", "message:From", "message:ToRecipients", "message:CcRecipients",
            "item:DateTimeReceived", "item:DateTimeSent", "message:IsRead",
            "item:HasAttachments", "item:Attachments", "item:Importance", "item:Body",
        )
        + "</t:AdditionalProperties></m:ItemShape>"
        f'<m:ItemIds><t:ItemId Id="{attr(item_id)}"/></m:ItemIds>'
        "</m:GetItem>"
    )


# ── Calendar ──────────────────────────────────────────────────────────────────

def calendar_view(start_utc: str, end_utc: str, limit: int = 200) -> str:
    """Expanded calendar view (recurring meetings come back as single occurrences)."""
    return wrap(
        '<m:FindItem Traversal="Shallow">'
        "<m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>"
        "<t:AdditionalProperties>"
        + _fields(
            "item:Subject", "calendar:Start", "calendar:End", "calendar:Location",
            "calendar:Organizer", "calendar:IsAllDayEvent", "calendar:IsCancelled",
            "calendar:MyResponseType", "calendar:IsRecurring",
        )
        + "</t:AdditionalProperties></m:ItemShape>"
        f'<m:CalendarView MaxEntriesReturned="{int(limit)}"'
        f' StartDate="{attr(start_utc)}" EndDate="{attr(end_utc)}"/>'
        "<m:ParentFolderIds>"
        '<t:DistinguishedFolderId Id="calendar"/>'
        "</m:ParentFolderIds>"
        "</m:FindItem>"
    )


def get_calendar_item(item_id: str) -> str:
    return wrap(
        "<m:GetItem>"
        "<m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>"
        "<t:BodyType>Text</t:BodyType>"
        "<t:AdditionalProperties>"
        + _fields(
            "item:Subject", "calendar:Start", "calendar:End", "calendar:Location",
            "calendar:Organizer", "calendar:RequiredAttendees", "calendar:OptionalAttendees",
            "calendar:IsAllDayEvent", "calendar:IsCancelled", "calendar:MyResponseType",
            "calendar:IsRecurring", "item:Body",
        )
        + "</t:AdditionalProperties></m:ItemShape>"
        f'<m:ItemIds><t:ItemId Id="{attr(item_id)}"/></m:ItemIds>'
        "</m:GetItem>"
    )


# ── Contacts / directory ─────────────────────────────────────────────────────

def resolve_names(query: str) -> str:
    """Search the company directory (GAL) and the mailbox's own contacts."""
    return wrap(
        '<m:ResolveNames ReturnFullContactData="true" SearchScope="ActiveDirectoryContacts">'
        f"<m:UnresolvedEntry>{text(query)}</m:UnresolvedEntry>"
        "</m:ResolveNames>"
    )


def check_access() -> str:
    """Cheapest call that proves the sign-in works: look up the Inbox's id."""
    return wrap(
        "<m:GetFolder>"
        "<m:FolderShape><t:BaseShape>IdOnly</t:BaseShape></m:FolderShape>"
        '<m:FolderIds><t:DistinguishedFolderId Id="inbox"/></m:FolderIds>'
        "</m:GetFolder>"
    )
