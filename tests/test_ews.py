import asyncio

import pytest

from connector import parse, soap
from connector.ews import Exchange, EwsError
from fake_ews import FakeExchange, MESSAGE


def run(coro):
    return asyncio.run(coro)


# ── Builders ──────────────────────────────────────────────────────────────────

def test_ids_cannot_break_out_of_attributes():
    xml = soap.get_message('abc"/><t:ItemId Id="evil')
    assert 'Id="abc&quot;/&gt;&lt;t:ItemId Id=&quot;evil"' in xml
    assert xml.count("<t:ItemId") == 1


def test_search_text_is_escaped():
    xml = soap.find_messages("inbox", query="from:a <b> & c")
    assert "<m:QueryString>from:a &lt;b&gt; &amp; c</m:QueryString>" in xml


def test_unread_uses_restriction_without_query_only():
    assert "message:IsRead" in soap.find_messages("inbox", unread_only=True).split("<m:Restriction>")[1]
    assert "<m:Restriction>" not in soap.find_messages("inbox", unread_only=True, query="x")


def test_find_messages_paging_sort_and_folder():
    xml = soap.find_messages("F-VENDORS", limit=10, offset=20)
    assert 'MaxEntriesReturned="10" Offset="20"' in xml
    assert '<t:FolderId Id="F-VENDORS"/>' in xml
    assert 'Order="Descending"' in xml
    # Schema order: view, restriction, sort, parent folders, query string
    assert xml.index("IndexedPageItemView") < xml.index("SortOrder") < xml.index("ParentFolderIds")


# ── Parsers ───────────────────────────────────────────────────────────────────

def test_message_body_is_truncated_and_times_local():
    msg = parse.parse_message(MESSAGE, "America/Boise", max_body_chars=20)
    assert msg["body_truncated"] is True and len(msg["body"]) == 20
    assert msg["received"] == "2026-12-12T08:30:00-07:00"
    assert msg["attachments"] == [{"name": "invoice.pdf", "content_type": "application/pdf", "size": 48211}]
    assert msg["cc"][0]["email"] == "billing@example.com"


def test_error_response_raises():
    with pytest.raises(EwsError, match="ErrorItemNotFound"):
        parse.parse_message(FakeExchange()(soap.get_message("MISSING")), "UTC", 100)


def test_not_xml_raises_cleanly():
    with pytest.raises(EwsError, match="not XML"):
        parse.parse_root("<html>proxy error")


# ── Exchange operations ──────────────────────────────────────────────────────

def test_folders_skip_non_mail(settings):
    folders = run(Exchange(settings, FakeExchange()).list_folders())
    assert [f["name"] for f in folders] == ["Inbox", "Vendors"]


def test_folder_resolution(settings):
    ex = Exchange(settings, FakeExchange())
    assert run(ex.resolve_folder("Sent")) == "sentitems"
    assert run(ex.resolve_folder("vendors")) == "F-VENDORS"
    assert run(ex.resolve_folder("F-INBOX")) == "F-INBOX"
    with pytest.raises(EwsError, match="No mail folder"):
        run(ex.resolve_folder("Nope"))


def test_list_messages(settings):
    result = run(Exchange(settings, FakeExchange()).list_messages("inbox", 2, 0, False, None))
    assert [m["id"] for m in result["messages"]] == ["MSG-1", "MSG-2"]
    assert result["more_available"] is True
    assert result["messages"][0]["from"]["email"] == "alex@vendor.example"


def test_search_unread_filters_locally(settings):
    result = run(Exchange(settings, FakeExchange()).list_messages("inbox", 25, 0, True, "invoice"))
    assert [m["id"] for m in result["messages"]] == ["MSG-1"]


def test_event_range_uses_user_time_zone(settings):
    fake = FakeExchange()
    events = run(Exchange(settings, fake).list_events("2026-12-14", None, 50))
    # Midnight in Boise (UTC-7) to the next midnight
    assert 'StartDate="2026-12-14T07:00:00Z" EndDate="2026-12-15T07:00:00Z"' in fake.requests[-1]
    assert events[0]["start"] == "2026-12-14T09:00:00-07:00"
    assert events[0]["organizer"]["name"] == "Pat Example"


def test_event_range_inclusive_end_date(settings):
    fake = FakeExchange()
    run(Exchange(settings, fake).list_events("2026-12-14", "2026-12-18", 50))
    assert 'EndDate="2026-12-19T07:00:00Z"' in fake.requests[-1]


def test_event_range_rejects_bad_input(settings):
    ex = Exchange(settings, FakeExchange())
    with pytest.raises(EwsError, match="after the start"):
        run(ex.list_events("2026-12-14", "2026-12-01", 50))
    with pytest.raises(EwsError, match="not a date"):
        run(ex.list_events("next tuesday", None, 50))


def test_get_event_has_attendees(settings):
    event = run(Exchange(settings, FakeExchange()).get_event("EV-1"))
    assert event["required_attendees"] == [{"name": "Sam", "email": "sam@example.com", "response": "Tentative"}]
    assert event["body"] == "Daily sync."


def test_find_people(settings):
    people = run(Exchange(settings, FakeExchange()).find_people("pat"))
    assert people[0]["source"] == "directory"
    assert people[0]["title"] == "Engineer"
    assert people[0]["phones"] == {"BusinessPhone": "555-0100"}
    assert people[0]["other_emails"] == ["p.example@example.com"]
    assert people[1] == {"name": "Pat Personal", "email": "pat@home.example", "source": "contacts"}


def test_find_people_no_results(settings):
    assert run(Exchange(settings, FakeExchange()).find_people("nobody")) == []


def test_network_errors_are_wrapped(settings):
    def broken(_body):
        raise ConnectionError("secret details")

    with pytest.raises(EwsError, match="Could not reach Exchange \\(ConnectionError\\)"):
        run(Exchange(settings, broken).check_access())


def test_ews_endpoint_from_owa_url(settings):
    assert settings.ews_endpoint == "https://mail.example.com/EWS/Exchange.asmx"
