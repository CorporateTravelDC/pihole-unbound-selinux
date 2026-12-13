#!/usr/bin/env python3
"""scripts/forbidden_names.py -- names kept out of this repository's code and out of the lists it exports.

This repo ships DNS mechanics, not anyone's deployment. Two kinds of name are controlled:

  VENDOR_TOKENS     gig-platform vendors whose endpoints a deployment may track or block. Their names appear ONLY in
                    the opt-in gig-app lists under lists/gig-apps/ (GIG_SUBTREE), never in code, tests, docs, examples
                    or the default lists. tests/test_repo_hygiene.py fails the build if one appears anywhere else, and
                    scripts/export-lists.py routes such entries into the gig-app observations instead of the defaults.
  DEPLOYMENT_TOKENS names that are fine in the tree (or are upstream list identifiers) but are personal or deployment
                    choices, so scripts/export-lists.py leaves every entry carrying one out of everything it exports,
                    the gig-app lists included.

Only SHA-256 hashes are stored, so this file never names what it forbids. A name is matched label by label and word
by word: a domain, regex or URL is split on anything that is not a letter or digit, and each piece is hashed.

To add a name, append the hash of its lower-case form, never the name:

    printf %s name | sha256sum
"""
from __future__ import annotations

import hashlib
import re

VENDOR_TOKENS = frozenset({
    "74c860f63661b29cd747cf485fb26898163066cb84328f3855f877dbbeef5d56",
    "09a2f4897466c7a542e994bed0ffced8d57e475766c6c3e7d84d2219f567a0d9",
    "b0126946c556dc47a63edd3ba7ab3671ef0a46c22d51775debc63291b510fccc",
    "38e0c90a73bd834832b7b4ecd6c9a3488d3d6bc46e49ab40c29b60767e502814",
    "5ba14c9c0738b2e6450ed1c25f0ad21336f29ee2a4fb83051555a4a6ac6162f1",
    "479d0a486a92e55c156ea1cb76c68c68a92b577fd6b403b7c7484bcecdc3d1f5",
    "86383905a1d19ba626fffbfe13be1b1a1571ac4b11d2fbb627e2dafaaa636085",
})

# the one place vendor names may appear: the opt-in gig-app lists (their own data, generator and outputs)
GIG_SUBTREE = "lists/gig-apps/"

# personal and deployment names: never exported, anywhere (the vendor tokens are routed, not listed here)
DEPLOYMENT_TOKENS = frozenset({
    "ec8202b6f9fb16f9e26b66367afa4e037752f3c09a18cefab426165e06a424b1",
    "c3fdd62324df677f13b2021222f1880c5cea8ebb23f04e5da817cd147533e359",
    "e96d7807e088366f957b6dbbf787a0d73f3d0450b0e3e97f469b33af9d64003a",
    "442b5e4d90206b38dd6d433a946f87e418210caa2ee68d96fe7eee3ffbf9ccd6",
    "4f6506f85c3ff943d89297158a097cac1af3b67c610e22ee434330f34a76f9bb",
    "4262fa53ab49413b1a03f2bb46e2ba39c9434e53e8b8dbed87cecf4452dba3d4",
    "6af170244534fe99285eb1b2155a08355b101bd34d181c69cd0f94979e8a4653",
})

_WORD = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> set[str]:
    """Every letter/digit run in TEXT, lower-cased (a regex's `\\.` and a URL's punctuation split it the same way)."""
    return set(_WORD.findall(text.lower()))


def hits(text: str, forbidden: frozenset[str] | None = None) -> set[str]:
    """The tokens of TEXT whose hash is in FORBIDDEN (default VENDOR_TOKENS), returned so a caller can point at the
    line, not print a list."""
    forbidden = VENDOR_TOKENS if forbidden is None else forbidden
    return {t for t in tokens(text) if hashlib.sha256(t.encode()).hexdigest() in forbidden}
