# Exchange mail connector for Claude

A remote MCP server that lets Claude read your work **mail, calendar and the company
directory** on a self-hosted Exchange server (Exchange 2013, 2016 or 2019 with EWS turned on).
You add it to Claude as a custom connector.

This project builds on [eas-poc](https://github.com/axionjoey/eas-poc), a proof of concept
for reaching Exchange contacts and calendar. It reuses that project's EWS approach (SOAP over
HTTPS with NTLM sign-in) and adds:

- **Mail**: list folders, list and search messages, read a message with its recipients and attachment names.
- **Calendar and directory** tools shaped for an assistant (date ranges in your time zone, attendees, people lookup).
- **An MCP server** over Streamable HTTP, with its own OAuth sign-in so only you can use it.
- **Docker packaging** with automatic HTTPS.

Everything is **read-only**. Nothing is sent, moved, deleted or marked as read.

## Tools

| Tool | What it does |
|------|--------------|
| `list_mail_folders` | Mail folders with total and unread counts |
| `list_messages` | Newest messages in a folder (inbox, sent, a folder name), with paging and an unread filter |
| `search_mail` | Exchange search in one folder, e.g. `from:alex subject:invoice` |
| `read_message` | One message: from, to, cc, times, attachment names, plain-text body |
| `list_events` | Calendar between two dates, recurring meetings expanded |
| `get_event` | One event with attendees, their responses and the invite text |
| `find_people` | Company directory and your contacts: email, title, department, phones |

## How it works

```
Claude ──HTTPS──▶ Caddy (your domain, Let's Encrypt) ──▶ connector :8000 ──EWS/NTLM──▶ Exchange
```

- Claude's servers call the connector, so it must have a **public HTTPS address**. The machine it
  runs on must also be able to reach your Exchange server's `/EWS/Exchange.asmx`.
- Your Exchange username and password live only in the server's `.env` file. They are never
  sent to Claude and never shown in a tool result.
- **Sign-in:** when you add the connector, Claude opens a page on your server that asks for
  `CONNECTOR_PASSWORD`. After that, Claude holds an OAuth access token (1 hour) and a refresh
  token (30 days, rotated on every use). Tokens are stored only as hashes.
- Only Claude's own callback addresses can register as a client, so the sign-in page can't be
  used to hand a token to another site. Five wrong passwords end that sign-in attempt; ten in
  15 minutes pause sign-in for 15 minutes. Registrations nobody signs in with are deleted after a day.

Talk to whoever runs your Exchange server before you expose this. It is a public door to a
mailbox, protected by the connector password.

## Setup

You need a Linux machine with Docker, ports 80 and 443 open to the internet, and a DNS name
(for example `mail-connector.yourcompany.com`) pointing at it.

1. **Get the code and make your settings file.**
   ```bash
   git clone <this repo> exchange-mail-connector && cd exchange-mail-connector
   cp .env.example .env
   ```
   Fill in `.env`: your OWA address, username, password, time zone, the public address and a
   long connector password (`openssl rand -base64 24` makes a good one). Keep `.env` private.
   Put passwords in single quotes: Docker Compose changes an unquoted `$`.

2. **Check that the server can sign in to Exchange.**
   ```bash
   docker compose run --rm connector python -m connector check
   ```
   You should see `Exchange sign-in works`. If you see HTTP 401, check the username format
   (`DOMAIN\user` or your email) and `EXCHANGE_AUTH`.

3. **Start it.**
   ```bash
   docker compose up -d --build
   ```
   Caddy gets the HTTPS certificate on first start. Check `https://<your domain>/health`
   shows `{"status":"ok"}`.

4. **Add it to Claude.**
   - **Claude (web or desktop):** Settings, Connectors, Add custom connector.
   - **Claude Duet:** Settings, then Plugins (or Connections), then Add custom connector.

   Give it a name like "Work mail" and the address `https://<your domain>/mcp`. Leave the
   advanced OAuth fields empty. Claude opens your sign-in page: enter the connector password
   and choose Allow.

### Already have HTTPS (reverse proxy, load balancer, tunnel)?

Skip Caddy and run only the connector, then send your proxy's traffic to port 8000:
```bash
docker compose -f docker-compose.proxy.yml up -d --build
```
It listens on `127.0.0.1:8000`; set `CONNECTOR_PORT` in `.env` to change that. `PUBLIC_URL` must be the address Claude uses, and your proxy must pass the original `Host` header.
Add `-f docker-compose.proxy.yml` to the other `docker compose` commands on this page too.

Anyone can call `/register`, `/authorize` and `/login`, so rate limit them and cap the request size in your
proxy if you can.

### Managing the passwords from another program

If you have an admin page of your own, it can set the passwords instead of someone editing `.env`. With
`docker-compose.proxy.yml`, put `SETTINGS_FILE=/settings/settings.json` in `.env` and have your program write
`settings/settings.json` next to the Compose file:
```json
{"EXCHANGE_USERNAME": "EXAMPLE\\username", "EXCHANGE_PASSWORD": "...", "CONNECTOR_PASSWORD": "..."}
```
`EXCHANGE_URL`, `EXCHANGE_AUTH`, `VERIFY_SSL` and `TIMEZONE` work there too, and the file wins over `.env`. The
connector picks up changes within a few seconds. Until the file is complete, or if you delete it, `/health` says
`not_configured` and everything else is closed. Write it to a temporary name and rename it, and make it readable
only by user id 10001, which the connector runs as.

## Day to day

- **Disconnect everyone:** `docker compose run --rm connector python -m connector revoke`
- **Changed your Exchange password:** update `.env`, then `docker compose up -d`.
- **Changing `CONNECTOR_PASSWORD` or the mailbox** signs everyone out the next time the connector starts.
- **Logs:** `docker compose logs -f connector`. Mail content is never logged.

## Troubleshooting

| Problem | What to check |
|---------|---------------|
| Claude says it can't connect | `/health` over HTTPS from outside your network; DNS; ports 80/443 |
| Sign-in page says the link expired | It lasts 10 minutes. Start the connection again in Claude |
| Every tool returns `Exchange rejected the sign-in` | Username format, password, `EXCHANGE_AUTH` |
| `Could not reach Exchange (SSLError)` | Self-signed certificate: set `VERIFY_SSL=false` |
| `search_mail` finds nothing | Exchange search indexing must be healthy on the server |
| Times are off | Set `TIMEZONE` to an IANA name like `America/Boise` |

## Limits

- Read-only. Sending mail or changing events is not included.
- Attachment contents are not downloaded, only their names and sizes.
- Message and invite text is returned as plain text, cut at `MAX_BODY_CHARS`.
- One mailbox per server: the account in `.env`.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
pytest
```
The tests use canned Exchange responses (`tests/fake_ews.py`) and run the whole OAuth sign-in
and MCP calls in-process. No Exchange server is needed.

## License

MIT, see [LICENSE](LICENSE).

## Credits

Built on [eas-poc](https://github.com/axionjoey/eas-poc) by Joey Cary. The EWS request and
response code in `connector/soap.py` and `connector/parse.py` started from that project's
`app/ews/` modules.
