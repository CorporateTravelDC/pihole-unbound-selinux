# pihole-unbound-selinux-internal

> The private source of a public mirror. It carries stand-ins only (`100.64.0.x` tailnet addresses, example.com
> names, documentation address ranges); your own values go in untracked config files on your own resolver.

Pi-hole v6 + Unbound recursive resolver + SELinux enforcing -- Fedora 43+. MIT licensed (`LICENSE`), except `lists/doh-ip4.txt` (GPL-3.0, from HaGeZi; see `lists/NOTICE-doh-ip4.md`).

## One Resolver Everywhere

**What is exposed.** Every phone, laptop and server asks some resolver where to connect, and that resolver sees every
name. By default it is whoever runs the network you are on: the hotel, the airport, the mobile carrier. An app can
also ignore the network's choice and ask its own resolver over encrypted DNS. So a device's DNS history ends up in
several places, and none of them is yours.

**Why nobody notices.** It all works. Pages load and apps run, and there is no warning when a lookup goes somewhere
else. The first sign is usually a filtered name that resolves on one network and not another, or an app that keeps
working after you blocked it.

**What this repository does.** It makes one resolver the only resolver, for every device, on every network:

1. **Mesh VPN.** Each device joins a private mesh network (Tailscale). Wherever it is, its DNS goes to the same box.
2. **Pi-hole.** The box answers every lookup first, applying the block and allow lists (`config/pihole/`).
3. **Unbound.** Anything Pi-hole does not answer is resolved recursively by Unbound on the same box. No upstream
   provider sees the queries.
4. **Local root.** Unbound keeps its own copy of the root zone (RFC 8806, `config/dns-root/`). Even the first step of
   a lookup stays on the box.
5. **DNS lock.** A firewall table (`config/dns-lock/`) stops everything else. Plain DNS (53), DNS over TLS (853), DoQ
   (8853) and DNS over HTTPS to known resolver addresses (443), over IPv4 and IPv6, are refused unless they come
   through Pi-hole and Unbound. It runs in two steps:
   - **Audit first.** Every bypass is logged with the user ID that tried it, and nothing is blocked.
   - **Then enforce**, once only the resolver itself shows up in the log.

   The one exception is the uplink health probes. They may reach three public addresses on 443 under their own group,
   and nothing else.
6. **Watches.** The leak watch (`config/dns-leak-watch/`) checks that each device's traffic matches its lookups, and
   holds a device that leaks (`docs/LEAK_WATCH_RELEASE.md`). The latency guard keeps the resolver fast under load
   (`config/dns-latency/`). The endpoint watch tells you when an app starts using new names
   (`config/dns-endpoint-watch/`).

The full story, for readers rather than installers:
[One Resolver Everywhere](https://executivestandard.csexecutiveservices.com/p/one-resolver-everywherehtml), in
*The Executive Standard*.

**Reference implementation.** Our lists (`lists/`: deny, allow, blocklist subscriptions, and the encrypted-DNS
resolver addresses over IPv4 and IPv6) and the gig-app lists (`lists/gig-apps/`) are the reference implementation.
They are what runs on our own production resolver, and what *The Executive Standard* writes about. A plain install
imports none of them. You build your own on the same mechanics, or import ours (`lists/IMPORT.md`).

Tested on:

| Arch | Hardware |
|---|---|
| `aarch64` | Raspberry Pi 5 (BCM2712) -- primary target |
| `aarch64` | Raspberry Pi 4, ARM cloud instances |
| `x86_64` | Standard PC / server / VM |

---

## Hardening script variants

This repo ships two hardening scripts. Choose the one that matches your
network setup. They are not interchangeable.

### `scripts/harden.sh` -- Wired (Ethernet) hosts

Use this when the Pi or server connects via Ethernet.

- Assumes a stable, always-present network interface
- Does not include NetworkManager WiFi profile fixes
- Does not include NM connectivity check workaround
- Boot-to-DNS is fast and deterministic

### `scripts/harden-wifi.sh` -- WiFi hosts (or wired with WiFi fallback)

Use this when the Pi or server connects via WiFi, either exclusively or
as a fallback when wired is unavailable.

- Includes everything in `harden.sh`
- Adds NM WiFi profile routing fixes (`ipv4.ignore-auto-routes=no`)
- Disables NM connectivity check (prevents false browser offline state)
- Adds `unbound-anchor-refresh.service` for DNSSEC stability post-boot
- Disables Wayland in GDM (fixes blank Electron window on aarch64)
- Enables `NetworkManager-wait-online` for deterministic boot ordering

**WiFi tradeoffs vs wired:**
- Boot-to-DNS takes ~30s longer (WiFi auth + DHCP + DNSSEC anchor refresh)
- NM is retained as network manager -- do not replace with systemd-networkd
  on enterprise/802.1X WiFi (e.g. Xfinity community hotspot)
- Do NOT run `nmcli networking off/on` or `systemctl restart NetworkManager`
  while SSH is active -- drops session and races Unbound

---

## What this stack is

A tested, reproducible configuration for:

- **Pi-hole v6** as a local DNS sinkhole (ad-block + LAN DNS)
- **Unbound** as a self-hosted recursive upstream resolver (no third-party
  DNS, DNSSEC-validated)
- **SELinux enforcing** mode across the full stack on Fedora 43+
- **Hardened host** baseline (SSH, sysctl, firewalld, systemd-resolved replaced)

No cloud resolver dependencies. All DNS resolution is local.
`systemd-resolved` is replaced entirely; Pi-hole owns port 53;
Unbound listens on `127.0.0.1:5335`.

---

## SELinux installation sequence -- critical

### Required: pihole-selinux

Before installing Pi-hole, install the community SELinux policy module:

```
https://github.com/georou/pihole-selinux
```

### Kernel boot parameters for install

Add one of these to the kernel command line temporarily at GRUB:

```
selinux=0        # fully disabled for that boot -- cleanest for installs
enforcing=0      # permissive -- AVC denials logged but not blocked
```

### Full install sequence

```
1.  Boot with enforcing=0 (or selinux=0)
2.  Install dependencies:
      sudo dnf install -y unbound policycoreutils-python-utils \
        checkpolicy firewalld fail2ban
3.  Install georou/pihole-selinux .pp module
4.  Install Pi-hole via curl installer
5.  Install Unbound
6.  Deploy configs from this repo (see docs/INSTALL.md)
7.  sudo bash selinux/apply-selinux-policy.sh
8.  sudo bash selinux/label-dns-port.sh
9.  For wired:  sudo bash scripts/harden.sh
    For WiFi:   sudo bash scripts/harden-wifi.sh
10. sudo touch /.autorelabel && sudo reboot
```

---

## Repository layout

```
pihole/
  pihole.toml                    Pi-hole v6 config (TOML)
unbound/
  unbound.conf                   Unbound recursive resolver config
selinux/
  apply-selinux-policy.sh                Policy compiler + labeler (idempotent)
  label-dns-port.sh                      semanage dns_port_t for port 5335
  corporatetraveldc-logind-userns.te     systemd-logind userns allow
  corporatetraveldc-tailscaled.te        Tailscale AVC allows
  corporatetraveldc-virtqemud.te         virt-qemud home dir access
  corporatetraveldc-pihole-local.te      pihole_t local allows + httpd_t -> pihole_port_t (nginx :80)
  corporatetraveldc-tailscale-ssh-login.te  Tailscale SSH login session allows
```
Pi-hole's own webserver port (8091) and every other nginx `proxy_pass`
target are labeled by `ctdi-dispatch-internal/selinux/label-nginx-backend-ports.sh`,
not by this repo -- that repo owns the vhost list, so it's the single source
of truth for which backend ports nginx is allowed to reach. Run it too
before re-enabling enforcing.
```
scripts/
  harden.sh                      Wired host hardening baseline
  harden-wifi.sh                 WiFi host hardening (superset of harden.sh)
systemd/
  unbound.service.d-10-tailscale.conf   Unbound boot ordering drop-in
  unbound-anchor-refresh.service        DNSSEC anchor post-boot refresh
networkmanager/
  no-connectivity-check.conf     Disable NM connectivity probe
  fix-wifi-profiles.sh           Fix routing on all WiFi NM profiles
gdm/
  custom.conf                    GDM config (Wayland disabled)
docs/
  INSTALL.md                     Step-by-step install guide + known issues
  DNS_LEAK_WATCH.md, DNS_LATENCY.md   the watches
  LEAK_WATCH_RELEASE.md          how a held device is released
  ALERTS.md                      ntfy alerts (templates in examples/ntfy/)
config/
  dns-lock/                      the DNS lock (nft table, MagicDNS forward template, encrypted-DNS address lists)
  dns-root/                      Unbound's local root zone (RFC 8806)
  dns-leak-watch/                per-device leak watch and holds
  dns-latency/                   resolver latency guard
  dns-endpoint-watch/            one device, one app's names (config-driven; example config only)
  exit-node/                     exit-node firewall for mesh peers
  pihole/profiles/               aggressive encrypted-DNS profile, merged blocklists, app allow profile
  lists-export/                  the weekly lists export (units, config and relay template examples)
  unbound-cache-warmup.domains.example   names to warm after boot
lists/                           the reference lists (opt-in; README.md, IMPORT.md) and lists/gig-apps/
scripts/
  export-lists.py, lists-export-job.py, import-lists.sh   export, weekly job, import
  dns-endpoint-watch.py          the endpoint watch
  scrub-public-tree.py           this repo's public-mirror scrubber (TREE_SHA, --verify-only TREE, --verify-dir DIR)
  check-sync.py                  the copied files still match SYNCED.json
  forbidden_names.py             hashed vendor and deployment names (kept out of code and default lists)
  run-tests.sh                   the tests, gently (nice 19, idle I/O)
tests/                           pytest; `bash scripts/run-tests.sh`
SYNCED.json                      which files are copied from the source repository, at which revision
```

Most of `config/`, the watches' docs and their tests are copied from the repository this stack was built in, by
that repository's `scripts/dns-repo-sync.py`, with deployment values replaced by stand-ins. `SYNCED.json` lists them;
change them at the source, not here (`scripts/check-sync.py` fails on drift).

---

## Stand-ins

| Stand-in | Replace with |
|---|---|
| `100.64.0.1` | your resolver's Tailscale address |
| `100.64.0.11` (and `.5`, `.12`, `.13`) | your other tailnet devices' addresses |
| `tailscale0` | your Tailscale interface name |
| `corporatetraveldc-dispatch` | your host name |
| `corporatetraveldc` | your service/admin user |

---

## Related

- [georou/pihole-selinux](https://github.com/georou/pihole-selinux) -- required SELinux policy for Pi-hole
- [CorporateTravelDC/ctdi-dispatch](https://github.com/CorporateTravelDC/ctdi-dispatch) -- dispatch stack built on this DNS foundation
