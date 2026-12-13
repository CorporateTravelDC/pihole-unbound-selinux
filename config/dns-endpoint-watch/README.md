# DNS endpoint watch

`scripts/dns-endpoint-watch.py` watches one device's lookups for one app's names, from Pi-hole's own query log. It
answers three questions without any packet capture:

- **Is everything I meant to block still blocked?** Every name in `tracked_endpoints` must be on Pi-hole's exact
  denylist. If one goes missing (an upgrade, a restore, a hand edit) you get one alert.
- **Did the app start talking somewhere new?** Apps re-resolve a few fixed names when they reconnect. Those are your
  `marker_domains`. A new name that turns up in that burst is the app's, with good odds. A new name at any other time
  is logged, not alerted.
- **Is a name being answered through an unexpected network?** Each answered name in a burst has its CNAME chain
  checked. A chain that ends outside the app's own domain and your `known_good_cname_targets` is flagged.

The repository ships the mechanics only. It names no real app, and every list in a real config starts empty.

## Filling the config

Copy `watch.example.json` to `/etc/dns-endpoint-watch/watch.json`, then replace every value:

1. `client_ip`: the device's address as Pi-hole sees it (Pi-hole's Query Log, Client column).
2. `watched_suffix`: the app's registrable domain. `family_label` is the wording used in alerts.
3. `marker_domains`: watch the Query Log while the app starts or reconnects. The two or three names it always
   resolves first are your markers.
4. `known_good_cname_targets`: run `dig +short NAME` for the app's names. The CDN or cloud suffixes their chains end
   in go here.
5. `tracked_endpoints` and `known_blocked`: the names you block on purpose. Add them to Pi-hole's denylist too
   (`pihole deny NAME`).
6. `known_safe_direct`: names you expect the app to resolve directly, which you never want flagged.
7. `operator_allowed`: names you took off the denylist on purpose. They are logged, never demanded back.

Run `scripts/dns-endpoint-watch.py check-config` to validate it. The first run only learns what the device already
resolves; alerts start from the second run.

## Running it

```
sudo install -D -m 0755 scripts/dns-endpoint-watch.py /usr/local/libexec/dns-endpoint-watch/dns-endpoint-watch.py
sudo install -m 0644 systemd/dns-endpoint-watch.service systemd/dns-endpoint-watch.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now dns-endpoint-watch.timer
```

`systemd/dns-endpoint-watch.service` and `.timer` run it every 2 minutes. The service runs as a dynamic user in the
`pihole` group, opens Pi-hole's databases read-only and keeps its state in `/var/lib/dns-endpoint-watch`. Alerts go
to ntfy when the config's `ntfy` block is filled (`docs/ALERTS.md`); otherwise they go to the journal.
