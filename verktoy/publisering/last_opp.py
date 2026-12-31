"""Last opp ein ferdig pakka generasjon til R2 (ADR-0005: ei fil blir aldri skriven over).

Bruk: last_opp.py <pakka mappe> [--gjeldande]
Miljø: R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY og R2_BUCKET.

Køyringa kan takast opp att: filer som alt ligg der med same innhald, blir hoppa over.
generasjon.json kjem sist, så ein generasjon som har den fila, er komplett.
--gjeldande set peikaren sjomaske/v1/gjeldande.json, som er det appen les først.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROT = "sjomaske/v1"
LANG = "public, max-age=31536000, immutable"
KORT = "public, max-age=300"
SLUTT = "generasjon.json"


def md5(sti):
    return hashlib.md5(sti.read_bytes()).hexdigest()


def finst(s3, bucket, prefiks):
    ut = {}
    for side in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefiks):
        for o in side.get("Contents", []):
            ut[o["Key"][len(prefiks):]] = o["ETag"].strip('"')
    return ut


def last_opp(s3, bucket, mappe, gjeldande=False, traadar=64):
    info = json.loads((mappe / SLUTT).read_text(encoding="utf-8"))
    if gjeldande and info["omrade"] != "0000_Norge":
        raise ValueError("Berre heile landet kan bli gjeldande")
    prefiks = f"{ROT}/g{info['generasjon']}/"
    lokale = {p.relative_to(mappe).as_posix(): p for p in mappe.rglob("*") if p.is_file()}
    summar = {namn: md5(sti) for namn, sti in lokale.items()}
    fjerne = finst(s3, bucket, prefiks)
    ulike = [n for n, etag in fjerne.items() if summar.get(n) != etag]
    if ulike:
        raise ValueError(f"{len(ulike)} filer i {prefiks} er ulike dei nye, t.d. {ulike[0]}. Ingenting er endra.")

    def send(namn):
        json_fil = namn.endswith(".json")
        s3.put_object(
            Bucket=bucket, Key=prefiks + namn, Body=lokale[namn].read_bytes(), CacheControl=LANG,
            ContentType="application/json" if json_fil else "application/octet-stream",
        )

    nye = sorted(set(lokale) - set(fjerne) - {SLUTT})
    start = time.monotonic()
    with ThreadPoolExecutor(traadar) as pool:
        for i, _ in enumerate(pool.map(send, nye), 1):
            if i % 10000 == 0:
                print(f"{i} av {len(nye)} filer, {time.monotonic() - start:.0f} s", flush=True)
    if SLUTT not in fjerne:
        # Kontroller at alt er på plass før generasjonen blir merkt som komplett.
        no = finst(s3, bucket, prefiks)
        if {n: s for n, s in summar.items() if n != SLUTT} != no:
            raise ValueError("Filene i R2 stemmer ikkje med pakka. Køyr på nytt.")
        send(SLUTT)
    print(f"{prefiks}: {len(nye)} nye filer, {len(fjerne)} fanst frå før, {time.monotonic() - start:.0f} s")
    if gjeldande:
        s3.put_object(
            Bucket=bucket, Key=f"{ROT}/gjeldande.json", CacheControl=KORT, ContentType="application/json",
            Body=json.dumps({"generasjon": info["generasjon"]}).encode(),
        )
        print("Gjeldande generasjon:", info["generasjon"])


if __name__ == "__main__":
    import boto3
    from botocore.config import Config

    argument = [a for a in sys.argv[1:] if a != "--gjeldande"]
    if len(argument) != 1:
        sys.exit(__doc__)
    manglar = [k for k in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET") if not os.environ.get(k)]
    if manglar:
        sys.exit(f"Manglar {', '.join(manglar)}. Legg dei inn under Settings → Secrets and variables → Actions.")
    klient = boto3.client(
        "s3", endpoint_url=os.environ["R2_ENDPOINT"], region_name="auto",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        config=Config(max_pool_connections=64, retries={"max_attempts": 8, "mode": "adaptive"},
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )
    last_opp(klient, os.environ["R2_BUCKET"], Path(argument[0]), "--gjeldande" in sys.argv)
