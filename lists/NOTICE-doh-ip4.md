# Licence notice: `lists/doh-ip4.txt` is GPL-3.0, not MIT

`lists/doh-ip4.txt` is the only GPL file in this repository. Everything else here is MIT (`LICENSE`), except the
opt-in list folders, which say so in their own `LICENSE-DATA`.

- **Source:** HaGeZi's DNS Blocklists, `ips/doh.txt`, the IPv4 addresses of encrypted-DNS (DoH/DoT/DoQ) resolvers.
  <https://github.com/hagezi/dns-blocklists>. Copyright © HaGeZi (@hagezi). Licensed GNU GPL v3.0.
- **Licence:** GNU General Public License v3.0. The full text is `lists/LICENSE-GPL-3.0.txt`, and it is also at
  <https://www.gnu.org/licenses/gpl-3.0.txt>.
- **Modification notice (GPL-3.0 §5):** this file is a modified copy. It is exported from a live Pi-hole's DNS lock
  set (`doh_ip4`) by `scripts/export-lists.py`, which:
  - normalises and de-duplicates the entries;
  - sorts them;
  - drops anything that is not a global address;
  - adds a comment header.

  The date of each change is the file's `generated-at` stamp and the repository history.
- **Separate work:** the GPL covers this data file only. The scripts that read or export it are separate works under
  MIT that only aggregate with it, so no other file becomes GPL. If you redistribute `doh-ip4.txt` (changed or not),
  keep it under GPL-3.0 with this notice.
- **IPv6:** `doh-ip6.txt` is not derived from HaGeZi; the upstream list has no IPv6 entries. It is this project's own
  list of addresses that resolvers publish themselves, and it is MIT like the rest of the repository.
