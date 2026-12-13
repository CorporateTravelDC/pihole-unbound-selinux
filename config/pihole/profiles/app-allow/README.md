# App allow profile

Allow one app through Pi-hole with the rules in `<app>.allow`, instead of blocking it. A Pi-hole allow always beats a
block, so the rules work whichever adlist carries the app's names.

- `example.allow` shows the file format with reserved example names. Copy it to `<app>.allow` and fill in your app's
  names, taken from Pi-hole's Query Log while you use the app.
- `sudo bash apply.sh add APP` puts the rules in (each carries the comment `ctdc-app-allow:APP`) and runs the checks.
  `remove APP` takes them out. `check APP` re-runs the checks. `status` lists every rule this profile put in.
  `rules APP` prints the validated rules and needs no root.
- The file is parsed and validated line by line, never sourced. A regex must contain the app's name, so one file
  cannot open unrelated names.

This repository ships no real app's file. Which apps to allow is your choice; leave the list in your own copy.
If you also use the merged blocklist profile, leave out any upstream list whose app you allow here
(`config/pihole/profiles/merged-blocklists/merge.conf.example`).
