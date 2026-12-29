# proton-mcp

Remote [MCP](https://modelcontextprotocol.io) servers for **Proton Mail** (through Proton Mail Bridge)
and **Proton Drive** (through Proton's official Drive CLI, optional). Any MCP client (Claude, …) can read
your mail and write drafts, and browse and read your Drive. Everything that changes your data is
**off by default**.

## Tools

| | Tools |
|---|---|
| **Mail**, always on | `list_accounts` `list_folders` `search_emails` `read_email` `get_thread` `get_attachment` `create_draft` `update_draft` |
| `ENABLE_ORGANIZE=1` | `label_email` `unlabel_email` `move_email` `mark_email` `create_label` `rename_label` `delete_label` `delete_folder` (empty folders only) |
| `ENABLE_TRASH=1` | `move_to_trash` (never deletes permanently) |
| `ENABLE_SEND=1` | `send_draft` (preview + confirm token, then sends) |
| `ENABLE_ATTACHMENT_LINKS=1` | `get_attachment_link`, `get_upload_link` (single-use file links, see below) |
| `CATEGORIES_URL=…` | `list_categories` `list_inbox_threads`, and `move_to_category` with `ENABLE_CATEGORIZE=1` (see below) |
| `CATEGORIES_URL=…` | `list_mailing_lists` `list_rules` `get_rule`, with `ENABLE_EXPIRATION=1` `set_expiration`, with `ENABLE_UNSUBSCRIBE=1` `unsubscribe_list`, with `ENABLE_RULES=1` `create_rule` `switch_rule` |
| **Drive**, always on | `list_accounts` `list_folder` `get_info` `read_file` |
| `DRIVE_ENABLE_WRITE=1` | `create_folder` `upload_file` `rename` `move` `copy` (never overwrites) |
| `DRIVE_ENABLE_TRASH=1` | `move_to_trash` `restore_from_trash` (no permanent deletion) |
| `DRIVE_ENABLE_FILE_LINKS=1` | `get_download_link`, `get_upload_link` |

Drafts support replies, forwards, attachments and any of your addresses. In clients that support
[MCP Apps](https://modelcontextprotocol.io/docs/extensions/apps) (e.g. claude.ai), a draft shows up as a
card you can edit and send from, after a confirmation step, in the app's language (10 languages). Batch tools take up to
200 emails. Clients ask before each `send_draft`, `move_to_trash`, `delete_label`, `delete_folder`,
`unsubscribe_list`, `create_rule` and `switch_rule`: never set them to "always allow". `set_expiration` ends in
a permanent deletion: allow it only if you accept that without a look.

## Security

- **Auth:** put any proxy or tunnel in front that forwards a signed JWT (e.g. Cloudflare Access).
  The server checks it again on every request: signature, audience, issuer, expiry, email.
- **No published ports.** MCP ↔ Bridge is TLS 1.3, post-quantum key exchange, pinned certificate.
- **Read-only by default:** reading never marks mail as read; with sending off, the MCP can't reach
  Bridge's SMTP.
- **Untrusted content:** mail comes back marked as untrusted input (prompt-injection hygiene).
- **Hardened containers**, images built from Proton's source, multi-arch, with provenance.

## Deploy

Needs Docker Compose (amd64 or arm64), a paid Proton plan and an authenticating proxy that forwards
`https://<your-hostname>` to `http://proton-mail-mcp:8000` on the Docker network `EDGE_NETWORK`.

```sh
mkdir -p proton-mcp/secrets && cd proton-mcp
base=https://raw.githubusercontent.com/tuxity/proton-mcp/main
curl -fsSO $base/docker-compose.yml
curl -fsS $base/.env.example -o .env && chmod 600 .env    # edit it
curl -fsS $base/secrets/accounts.toml.example -o secrets/accounts.toml

docker compose pull
docker compose run --rm bridge init    # login (per account), info, exit
# copy the IMAP credentials shown by `info` into secrets/accounts.toml, then:
sudo chown 10001:10001 secrets/accounts.toml && sudo chmod 400 secrets/accounts.toml
docker compose up -d
```

Drive (optional): set `COMPOSE_PROFILES=drive` and `DRIVE_PUBLIC_HOSTNAME` in `.env` (proxied to
`http://proton-drive-mcp:8000`), run `docker compose run --rm proton-drive-mcp login <account>` per
account, open the printed link on any device to sign in, then `docker compose up -d`.

Then add `https://<your-hostname>/mcp` to your client. Update with
`docker compose pull && docker compose up -d`; new Bridge versions arrive as PRs automatically.

## Good to know

- **Replies stay in their thread only when sent with `send_draft`.** Bridge drops the reply
  headers from drafts ([proton-bridge#526](https://github.com/ProtonMail/proton-bridge/pull/526));
  `send_draft` puts them back, Proton's apps don't.
- **File links** let a remote client (e.g. a cloud sandbox) download an attachment or upload a file
  to attach, without copying bytes through the model. They skip the JWT (the random, single-use,
  10-minute token is the credential): your proxy must let `/files/*` through without login.
- **Telemetry:** Bridge sends none if it's off in your Proton account's privacy settings.
- `get_thread` needs All Mail: run `all-mail-visibility show` in `bridge init`.
- **Drive has no search:** the client navigates by path from `/my-files`. The Drive CLI is pre-1.0,
  and its telemetry follows your Proton account's privacy setting (crash reports may be sent first).
- Filters, auto-forwarding and other account settings aren't reachable through Bridge.
- **Categories** (the inbox tabs), expiration dates, mailing lists and Proton's mail rules aren't in Bridge. Their tools ask an internal service that runs
  [proton-cli](https://github.com/roman-16/proton-cli), which this repo doesn't ship: `mail/categories.py`
  and `mail/proton_cli.py` have the few HTTP calls it must answer. Keep it reachable from the mail MCP only, since it holds a session
  for the whole account.
- 403 although the proxy let you in: `docker compose logs proton-mail-mcp` says why.

## Development

`docker build --target test mail` and `docker build --target test drive` run the tests (fake Bridge
and Drive CLI, synthetic data); CI runs them on every change. `DANGEROUSLY_DISABLE_AUTH=1` is for local testing only.
