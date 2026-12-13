# Sources and credits

Only facts (domain names, and which platform a list attributes them to) are taken from these, each cited on its
entry. No list is copied wholesale. Licenses are recorded as the source states them.

| Source | Used for | License |
|---|---|---|
| HaGeZi DNS Blocklists, issue #11687 "api.lyft.bitdrift.io" (closed and released 2026-10-04): https://github.com/hagezi/dns-blocklists/issues/11687, maintainer @hagezi; requested by a list user | `api.lyft.bitdrift.io` (Lyft, telemetry; requester reported several days blocked with no disruption) | GPL-3.0 (the list) |
| hroyer/pihole-lists, `lists/blocklist.txt` (work in progress), https://github.com/hroyer/pihole-lists, by @hroyer | `iguazu.doordash.com`, `o17585.ingest.sentry.io` (under a "# DoorDash" heading) | none stated |
| Pradeep et al., "Gig Work at What Cost? Exploring Privacy Risks of Gig Work Platform Participation in the U.S.", PoPETs 2025: https://petsymposium.org/popets/2025/popets-2025-0027.pdf | context only: 15 of 16 platforms shared worker data with third parties (Uber, Lyft, DoorDash, Instacart, Grubhub and Shipt among those studied). The paper gives organisation-level counts, not per-platform domains, so no entry is taken from it. | CC BY 4.0 |

## Where contributors can look (not used by the maintainers' tooling)

- **Exodus Privacy reports** for the driver and courier apps list the third-party SDKs found in each app version.
  Their site asks automated tools not to scrape it, so use it by hand and cite the report.
- **Your own resolver's query log** while driving, which is the strongest evidence. See `CONTRIBUTING.md`.
