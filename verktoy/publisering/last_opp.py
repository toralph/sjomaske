"""Last opp ferdig pakka generasjonar til R2 (ADR-0005: ei fil blir aldri skriven over).

Bruk: last_opp.py <pakka mappe> [--gjeldande]
Miljø: R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY og R2_BUCKET.

Køyringa kan takast opp att: filer som alt ligg der med same innhald, blir hoppa over.
generasjon.json kjem sist i kvar del, så ein generasjon som har den fila, er komplett. Finst han frå
før, blir han ståande urørt, med kjeldene frå første gong.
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


def last_opp_del(s3, bucket, mappe, prefiks, traadar):
    lokale = {p.relative_to(mappe).as_posix(): p for p in mappe.rglob("*") if p.is_file()}
    summar = {namn: md5(sti) for namn, sti in lokale.items() if namn != SLUTT}
    fjerne = finst(s3, bucket, prefiks)
    komplett = fjerne.pop(SLUTT, None) is not None
    ulike = [n for n, etag in fjerne.items() if summar.get(n) != etag]
    if ulike:
        raise ValueError(f"{len(ulike)} filer i {prefiks} er ulike dei nye, t.d. {ulike[0]}. Ingenting er endra der.")
    nye = sorted(set(summar) - set(fjerne))
    if komplett and nye:
        raise ValueError(f"{prefiks} er merkt som komplett, men manglar {len(nye)} filer, t.d. {nye[0]}.")
    if komplett:
        print(f"{prefiks}: uendra, ingenting å laste opp")
        return

    def send(namn):
        s3.put_object(
            Bucket=bucket, Key=prefiks + namn, Body=lokale[namn].read_bytes(), CacheControl=LANG,
            ContentType="application/json" if namn == SLUTT else "application/octet-stream",
        )

    start = time.monotonic()
    with ThreadPoolExecutor(traadar) as pool:
        for i, _ in enumerate(pool.map(send, nye), 1):
            if i % 10000 == 0:
                print(f"{i} av {len(nye)} filer, {time.monotonic() - start:.0f} s", flush=True)
    # Kontroller at alt er på plass før generasjonen blir merkt som komplett.
    if finst(s3, bucket, prefiks) != summar:
        raise ValueError(f"Filene i {prefiks} stemmer ikkje med pakka. Køyr på nytt.")
    send(SLUTT)
    print(f"{prefiks}: {len(nye)} nye filer, {len(fjerne)} fanst frå før, {time.monotonic() - start:.0f} s")


def last_opp(s3, bucket, pakke, gjeldande=False, traadar=64):
    maske, klassar = (json.loads((pakke / d / SLUTT).read_text(encoding="utf-8")) for d in ("maske", "klassar"))
    if gjeldande and maske["omrade"] != "0000_Norge":
        raise ValueError("Berre heile landet kan bli gjeldande")
    last_opp_del(s3, bucket, pakke / "maske", f"{ROT}/g{maske['generasjon']}/", traadar)
    last_opp_del(s3, bucket, pakke / "klassar", f"{ROT}/klassar/k{klassar['generasjon']}/", traadar)
    if gjeldande:
        s3.put_object(
            Bucket=bucket, Key=f"{ROT}/gjeldande.json", CacheControl=KORT, ContentType="application/json",
            Body=json.dumps({"generasjon": maske["generasjon"], "klassar": klassar["generasjon"]}).encode(),
        )
        print("Gjeldande generasjon:", maske["generasjon"])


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
