"""Canned EWS responses, shaped like Exchange 2016/2019 replies."""
from __future__ import annotations

T = "http://schemas.microsoft.com/exchange/services/2006/types"
M = "http://schemas.microsoft.com/exchange/services/2006/messages"
S = "http://schemas.xmlsoap.org/soap/envelope/"


def envelope(body: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="{S}">'
            f'<s:Body xmlns:m="{M}" xmlns:t="{T}">{body}</s:Body></s:Envelope>')


FOLDERS = envelope(
    "<m:FindFolderResponse><m:ResponseMessages>"
    '<m:FindFolderResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode>'
    '<m:RootFolder TotalItemsInView="3" IncludesLastItemInRange="true"><t:Folders>'
    '<t:Folder><t:FolderId Id="F-INBOX"/><t:DisplayName>Inbox</t:DisplayName><t:FolderClass>IPF.Note</t:FolderClass>'
    "<t:TotalCount>120</t:TotalCount><t:UnreadCount>4</t:UnreadCount></t:Folder>"
    '<t:Folder><t:FolderId Id="F-VENDORS"/><t:DisplayName>Vendors</t:DisplayName><t:FolderClass>IPF.Note</t:FolderClass>'
    "<t:TotalCount>9</t:TotalCount><t:UnreadCount>0</t:UnreadCount></t:Folder>"
    '<t:Folder><t:FolderId Id="F-RSS"/><t:DisplayName>RSS Feeds</t:DisplayName><t:FolderClass>IPF.Note.OutlookHomepage</t:FolderClass>'
    "<t:TotalCount>0</t:TotalCount><t:UnreadCount>0</t:UnreadCount></t:Folder>"
    '<t:CalendarFolder><t:FolderId Id="F-CAL"/><t:DisplayName>Calendar</t:DisplayName></t:CalendarFolder>'
    "</t:Folders></m:RootFolder></m:FindFolderResponseMessage></m:ResponseMessages></m:FindFolderResponse>"
)

MESSAGES = envelope(
    "<m:FindItemResponse><m:ResponseMessages>"
    '<m:FindItemResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode>'
    '<m:RootFolder IndexedPagingOffset="2" TotalItemsInView="120" IncludesLastItemInRange="false"><t:Items>'
    '<t:Message><t:ItemId Id="MSG-1" ChangeKey="CK1"/><t:Subject>Q4 invoice</t:Subject>'
    "<t:HasAttachments>true</t:HasAttachments><t:Importance>High</t:Importance>"
    "<t:DateTimeReceived>2026-12-12T15:30:00Z</t:DateTimeReceived>"
    "<t:From><t:Mailbox><t:Name>Alex Vendor</t:Name><t:EmailAddress>alex@vendor.example</t:EmailAddress></t:Mailbox></t:From>"
    "<t:IsRead>false</t:IsRead></t:Message>"
    '<t:Message><t:ItemId Id="MSG-2" ChangeKey="CK2"/><t:Subject>Lunch?</t:Subject>'
    "<t:HasAttachments>false</t:HasAttachments><t:Importance>Normal</t:Importance>"
    "<t:DateTimeReceived>2026-12-11T19:05:00Z</t:DateTimeReceived>"
    "<t:From><t:Mailbox><t:Name>Sam</t:Name><t:EmailAddress>sam@example.com</t:EmailAddress></t:Mailbox></t:From>"
    "<t:IsRead>true</t:IsRead></t:Message>"
    "</t:Items></m:RootFolder></m:FindItemResponseMessage></m:ResponseMessages></m:FindItemResponse>"
)

MESSAGE = envelope(
    "<m:GetItemResponse><m:ResponseMessages>"
    '<m:GetItemResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode><m:Items>'
    '<t:Message><t:ItemId Id="MSG-1" ChangeKey="CK1"/><t:Subject>Q4 invoice</t:Subject>'
    "<t:Body BodyType=\"Text\">Hi,\n\nThe Q4 invoice is attached. " + ("x" * 50) + "</t:Body>"
    "<t:Attachments><t:FileAttachment><t:AttachmentId Id=\"A1\"/><t:Name>invoice.pdf</t:Name>"
    "<t:ContentType>application/pdf</t:ContentType><t:Size>48211</t:Size></t:FileAttachment></t:Attachments>"
    "<t:DateTimeReceived>2026-12-12T15:30:00Z</t:DateTimeReceived><t:DateTimeSent>2026-12-12T15:29:40Z</t:DateTimeSent>"
    "<t:HasAttachments>true</t:HasAttachments><t:Importance>High</t:Importance>"
    "<t:ToRecipients><t:Mailbox><t:Name>Pat Example</t:Name><t:EmailAddress>pat@example.com</t:EmailAddress></t:Mailbox></t:ToRecipients>"
    "<t:CcRecipients><t:Mailbox><t:Name>Billing</t:Name><t:EmailAddress>billing@example.com</t:EmailAddress></t:Mailbox></t:CcRecipients>"
    "<t:From><t:Mailbox><t:Name>Alex Vendor</t:Name><t:EmailAddress>alex@vendor.example</t:EmailAddress></t:Mailbox></t:From>"
    "<t:IsRead>false</t:IsRead></t:Message>"
    "</m:Items></m:GetItemResponseMessage></m:ResponseMessages></m:GetItemResponse>"
)

CALENDAR = envelope(
    "<m:FindItemResponse><m:ResponseMessages>"
    '<m:FindItemResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode>'
    '<m:RootFolder TotalItemsInView="1" IncludesLastItemInRange="true"><t:Items>'
    '<t:CalendarItem><t:ItemId Id="EV-1" ChangeKey="E1"/><t:Subject>Team standup</t:Subject>'
    "<t:Start>2026-12-14T16:00:00Z</t:Start><t:End>2026-12-14T16:15:00Z</t:End>"
    "<t:IsAllDayEvent>false</t:IsAllDayEvent><t:IsCancelled>false</t:IsCancelled><t:IsRecurring>true</t:IsRecurring>"
    "<t:MyResponseType>Accept</t:MyResponseType><t:Location>Teams</t:Location>"
    "<t:Organizer><t:Mailbox><t:Name>Pat Example</t:Name><t:EmailAddress>pat@example.com</t:EmailAddress></t:Mailbox></t:Organizer>"
    "</t:CalendarItem></t:Items></m:RootFolder></m:FindItemResponseMessage></m:ResponseMessages></m:FindItemResponse>"
)

EVENT = envelope(
    "<m:GetItemResponse><m:ResponseMessages>"
    '<m:GetItemResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode><m:Items>'
    '<t:CalendarItem><t:ItemId Id="EV-1" ChangeKey="E1"/><t:Subject>Team standup</t:Subject>'
    '<t:Body BodyType="Text">Daily sync.</t:Body>'
    "<t:Start>2026-12-14T16:00:00Z</t:Start><t:End>2026-12-14T16:15:00Z</t:End>"
    "<t:IsAllDayEvent>false</t:IsAllDayEvent><t:IsCancelled>false</t:IsCancelled><t:IsRecurring>true</t:IsRecurring>"
    "<t:MyResponseType>Accept</t:MyResponseType><t:Location>Teams</t:Location>"
    "<t:Organizer><t:Mailbox><t:Name>Pat Example</t:Name><t:EmailAddress>pat@example.com</t:EmailAddress></t:Mailbox></t:Organizer>"
    "<t:RequiredAttendees><t:Attendee><t:Mailbox><t:Name>Sam</t:Name><t:EmailAddress>sam@example.com</t:EmailAddress></t:Mailbox>"
    "<t:ResponseType>Tentative</t:ResponseType></t:Attendee></t:RequiredAttendees>"
    "</t:CalendarItem></m:Items></m:GetItemResponseMessage></m:ResponseMessages></m:GetItemResponse>"
)

PEOPLE = envelope(
    "<m:ResolveNamesResponse><m:ResponseMessages>"
    '<m:ResolveNamesResponseMessage ResponseClass="Warning">'
    "<m:MessageText>Multiple results were found.</m:MessageText>"
    "<m:ResponseCode>ErrorNameResolutionMultipleResults</m:ResponseCode>"
    '<m:ResolutionSet TotalItemsInView="2" IncludesLastItemInRange="true">'
    "<t:Resolution><t:Mailbox><t:Name>Pat Example</t:Name><t:EmailAddress>pat@example.com</t:EmailAddress>"
    "<t:RoutingType>SMTP</t:RoutingType><t:MailboxType>Mailbox</t:MailboxType></t:Mailbox>"
    "<t:Contact><t:DisplayName>Pat Example</t:DisplayName><t:CompanyName>Example Co</t:CompanyName>"
    "<t:EmailAddresses><t:Entry Key=\"EmailAddress1\">SMTP:pat@example.com</t:Entry>"
    "<t:Entry Key=\"EmailAddress2\">smtp:p.example@example.com</t:Entry></t:EmailAddresses>"
    "<t:PhoneNumbers><t:Entry Key=\"BusinessPhone\">555-0100</t:Entry><t:Entry Key=\"MobilePhone\"/></t:PhoneNumbers>"
    "<t:JobTitle>Engineer</t:JobTitle><t:Department>Support</t:Department>"
    "<t:ContactSource>ActiveDirectory</t:ContactSource></t:Contact></t:Resolution>"
    "<t:Resolution><t:Mailbox><t:Name>Pat Personal</t:Name><t:EmailAddress>pat@home.example</t:EmailAddress>"
    "<t:RoutingType>SMTP</t:RoutingType><t:MailboxType>Contact</t:MailboxType></t:Mailbox></t:Resolution>"
    "</m:ResolutionSet></m:ResolveNamesResponseMessage></m:ResponseMessages></m:ResolveNamesResponse>"
)

NO_PEOPLE = envelope(
    "<m:ResolveNamesResponse><m:ResponseMessages>"
    '<m:ResolveNamesResponseMessage ResponseClass="Error">'
    "<m:MessageText>No results were found.</m:MessageText>"
    "<m:ResponseCode>ErrorNameResolutionNoResults</m:ResponseCode>"
    "</m:ResolveNamesResponseMessage></m:ResponseMessages></m:ResolveNamesResponse>"
)

ITEM_NOT_FOUND = envelope(
    "<m:GetItemResponse><m:ResponseMessages>"
    '<m:GetItemResponseMessage ResponseClass="Error">'
    "<m:MessageText>The specified object was not found in the store.</m:MessageText>"
    "<m:ResponseCode>ErrorItemNotFound</m:ResponseCode>"
    "</m:GetItemResponseMessage></m:ResponseMessages></m:GetItemResponse>"
)


class FakeExchange:
    """A transport that answers by looking at which EWS operation was sent."""

    def __init__(self):
        self.requests: list[str] = []

    def __call__(self, body: str) -> str:
        self.requests.append(body)
        if "<m:FindFolder" in body:
            return FOLDERS
        if "<m:CalendarView" in body:
            return CALENDAR
        if "<m:FindItem" in body:
            return MESSAGES
        if "<m:ResolveNames" in body:
            return NO_PEOPLE if "nobody" in body else PEOPLE
        if "<m:GetItem>" in body:
            if "MISSING" in body:
                return ITEM_NOT_FOUND
            return EVENT if "calendar:Start" in body else MESSAGE
        if "<m:GetFolder>" in body:
            return envelope('<m:GetFolderResponse><m:ResponseMessages><m:GetFolderResponseMessage '
                            'ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode>'
                            "</m:GetFolderResponseMessage></m:ResponseMessages></m:GetFolderResponse>")
        raise AssertionError("unexpected request")
