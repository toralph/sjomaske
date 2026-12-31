"""Generasjonsidentiteten, felles for pakking og opplasting. Berre standardbiblioteket."""

import hashlib
import json
import re

FORMAT = 1
EPSG = 25833
SLUTT = "generasjon.json"
OMRADE = re.compile(r"0000_Norge|\d{2}_\w+")
# Opplysningar i manifestet som ikkje er med i identiteten.
OPPLYSNINGAR = ("byggjar", "kjelder", "kreditering")


def sjekksum(sti):
    with open(sti, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def innhaldssum(mappe, fast):
    """Sjekksummen av `fast` og alle filene i mappa, utanom manifestet."""
    filer = {p.relative_to(mappe).as_posix(): sjekksum(p) for p in mappe.rglob("*") if p.is_file() and p.name != SLUTT}
    return hashlib.sha256(json.dumps([fast, filer], sort_keys=True).encode()).hexdigest()


def identitet(manifest):
    return {k: v for k, v in manifest.items() if k not in OPPLYSNINGAR}


def kontroller(mappe):
    """Les manifestet, og stadfest at filene framleis er dei generasjonen vart rekna av."""
    manifest = json.loads((mappe / SLUTT).read_text(encoding="utf-8"))
    fast = {k: v for k, v in identitet(manifest).items() if k not in ("generasjon", "sha256")}
    if fast.get("format") != FORMAT or fast.get("epsg") != EPSG or not OMRADE.fullmatch(str(fast.get("omrade"))):
        raise ValueError(f"Ugyldig format eller område i {mappe / SLUTT}")
    if innhaldssum(mappe, fast) != manifest.get("sha256"):
        raise ValueError(f"Generasjonen i {mappe} samsvarar ikkje med innhaldet")
    if manifest.get("generasjon") != manifest["sha256"][:16]:
        raise ValueError(f"Ugyldig generasjons-ID i {mappe / SLUTT}")
    return manifest
