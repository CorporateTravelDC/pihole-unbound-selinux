# Alerts

The watches in this repository can push an alert to [ntfy](https://ntfy.sh), a self-hostable push service.
Nothing else is built in: no SMS, mail or webhook code. Any service that accepts an HTTP POST can sit behind an
ntfy-compatible endpoint, or read the journal, where every alert is also logged.

| watch | config | settings |
|---|---|---|
| DNS leak watch | `/etc/ctdc-dnsleak/dnsleak.conf` (`config/dns-leak-watch/dnsleak.conf.example`) | `NTFY_URL`, `NTFY_TOPIC`, `NTFY_TOKEN_FILE`, `NTFY_P5_TOPICS`, `HOLD_NOTICE_TOPIC` |
| DNS endpoint watch | `/etc/dns-endpoint-watch/watch.json` | `"ntfy": {"url", "topic", "token_file"}` |
| Weekly lists export | `/etc/pihole-lists-export/export.conf` | `NTFY_URL`, `NTFY_TOPIC`, `NTFY_TOKEN_FILE`, `NTFY_PRIORITY` |

- **The token** sits in its own file, readable by the watch's user only, and is sent as `Authorization: Bearer`.
  It never goes in a config value, a command line or a log.
- **Priorities** follow ntfy's 1 to 5. The watches use 5 for "act now" (a leak, a denylist gap, non-standard routing)
  and 3 or 4 for information.
- **Empty settings** mean no push. The watch still logs to the journal.

## Templates

`examples/ntfy/` has a server config, an access-control script and a client subscription, all with example names.
Copy them, then replace `ntfy.example.com`, the topics and the user names with your own.
