# DNS leak watch: holds and releases

The leak watch (`config/dns-leak-watch/`, `docs/DNS_LEAK_WATCH.md`) can hold a device. A held device's traffic is
dropped, except to this resolver and the Tailscale login hosts, so it cannot keep leaking while nobody is looking.
This page is the release logic in one place. It is copied unchanged from the repository it was written for.

## When a device is held

- **Quarantine** (`QUARANTINE=alert-then-quarantine`): the device still fails the connection check
  `QUARANTINE_GRACE_MIN` minutes after the first alert.
- **Captive-portal hold** (`ALWAYS_ON_HOSTS`): an always-on device came back after `OFF_TUNNEL_ALERT_MIN`+ minutes
  off the tunnel. A hotel or airport portal is the usual cause.

This host, `PROXY_CLIENTS` and every `QUARANTINE_EXEMPT` host are never held. Exempt hosts still get the push.

## How a hold ends

1. **A signed release**, when `RELEASE_APPROVAL_CMD` is set. It is a program run as `RELEASE_APPROVAL_USER`, never
   root, that answers whether a human approved this device's release. The watch files the request at once and
   lifts every hold on the device on its next run after the approval.
2. **Automatically**, when the device passes the connection check and has been back at least
   `CAPTIVE_MIN_HOLD_MIN` minutes (captive-portal holds), or passes again (quarantine).
3. **By hand**: `sudo bash config/dns-leak-watch/apply.sh release HOST` (or `--all`).

After a release, `RELEASE_GRACE_MIN` keeps a fresh off-tunnel episode from re-holding the device at once.

## Without an approval program

The approval programs this logic was written against (a captive-release gate and a device-release gate, backed by a
human-signed approval system) are not part of this repository. With `RELEASE_APPROVAL_CMD` empty:

- holds still happen;
- they end automatically (2) or by hand (3);
- nothing waits for a signature.

To add your own, write a program (set `RELEASE_APPROVAL_CMD` to its absolute path, `RELEASE_APPROVAL_USER` to the
unprivileged user it runs as) that answers two calls. The watch runs it with `runuser`, never through a shell:

- `request --host HOST --reason TEXT --filed-by-watch`: file a release request and print its id;
- `check --host HOST --since EPOCH [--machine KEY]`: print exactly `ok <id>` on the first line, exit 0, only when a
  human approved a release for HOST after EPOCH. Anything else counts as "not approved".

The program must verify the approval itself (a signature, not a flag file anyone could write).

## Pushes

`NTFY_P5_TOPICS` get the priority-5 "held" push. With `HOLD_NOTICE_TOPIC` set, a captive-portal hold is announced
quietly on that topic instead (priority `HOLD_NOTICE_PRIORITY`, default 1). See `docs/ALERTS.md`.
