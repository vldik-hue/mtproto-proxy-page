#!/usr/bin/env python3
from collections import defaultdict
from update_page import PROXYMT_LABEL, enrich_verification, choose

def p(server, source, secret="ddaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", port=443, published=""):
    return {
        "server": server, "port": port, "secret": secret, "source": source,
        "tg": f"tg://proxy?server={server}&port={port}&secret={secret}",
        "published_at": published,
    }

bucket=defaultdict(list)
bucket[PROXYMT_LABEL]=[
    p("fresh-verified.example", PROXYMT_LABEL, published="2026-11-30T18:00:00+00:00"),
    p("fresh-unverified.example", PROXYMT_LABEL, secret="ddbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", published="2026-11-30T17:30:00+00:00"),
]
bucket["Radikal top100 · 3x MTProto"]=[
    p("fresh-verified.example", "Radikal top100 · 3x MTProto"),
    p("stable-a.example", "Radikal top100 · 3x MTProto", secret="ddcccccccccccccccccccccccccccccccc"),
]
bucket["iwizard working · MTProto"]=[
    p("stable-b.example", "iwizard working · MTProto", secret="dddddddddddddddddddddddddddddddddd"),
]

enrich_verification(bucket)

assert bucket[PROXYMT_LABEL][0]["handshake_verified"] is True
assert "Radikal top100 · 3x MTProto" in bucket[PROXYMT_LABEL][0]["verification_sources"]
assert bucket[PROXYMT_LABEL][1]["handshake_verified"] is False

picked=choose(bucket, 10)
servers=[x["server"] for x in picked]
assert servers[0]=="fresh-verified.example", servers
assert "stable-a.example" in servers and "stable-b.example" in servers, servers
assert "fresh-unverified.example" not in servers, "unverified channel post must not enter primary pool"
assert all(x.get("handshake_verified") for x in picked), picked

print("verified source gating OK")
