"""Last opp ferdig pakka generasjonar til R2 (ADR-0005: ei fil blir aldri skriven over).

Bruk: last_opp.py <pakka mappe> [--gjeldande]
Miljø: R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY og R2_BUCKET.

Før noko blir lasta opp, blir generasjonane rekna ut på nytt frå filene. Alle skriv er vilkårsbundne
(If-None-Match/If-Match), så R2 sjølv avviser overskriving òg om ein annan opplastar går samtidig.

Køyringa kan takast opp att: filer som alt ligg der med same innhald, blir hoppa over.
generasjon.json kjem sist i kvar del, så ein generasjon som har den fila, er komplett. Finst han frå
før, blir han ståande urørt, med kjeldene frå første gong.
--gjeldande set peikaren sjomaske/v1/gjeldande.json, som er det appen les først.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from generasjon import SLUTT, identitet, kontroller

ROT = "sjomaske/v1"
LANG = "public, max-age=31536000, immutable"
KORT = "public, max-age=300"


def md5(data):
    return hashlib.md5(data).hexdigest()


def finst(s3, bucket, prefiks):
    ut = {}
    for side in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefiks):
        for o in side.get("Contents", []):
            ut[o["Key"][len(prefiks):]] = o["ETag"].strip('"')
    return ut


def skriv_vilkaar(s3, bucket, nykel, data, vilkaar, **val):
    """Skriv berre om vilkåret held. False når R2 svarar 412 (nokon har skrive der)."""
    try:
        s3.put_object(Bucket=bucket, Key=nykel, Body=data, **vilkaar, **val)
    except Exception as feil:
        if getattr(feil, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
            raise
        return False
    return True


def les(s3, bucket, nykel):
    return s3.get_object(Bucket=bucket, Key=nykel)["Body"].read()


def kontroller_manifest(s3, bucket, prefiks, manifest):
    """Manifestet i R2 må ha same identitet. Kjelder og byggjar kan vere ulike."""
    try:
        lagra = identitet(json.loads(les(s3, bucket, prefiks + SLUTT)))
    except (ValueError, AttributeError):
        lagra = None
    if lagra != identitet(manifest):
        raise ValueError(f"{prefiks}{SLUTT} i R2 høyrer ikkje til denne generasjonen")


def last_opp_del(s3, bucket, mappe, manifest, prefiks, traadar):
    lokale = {p.relative_to(mappe).as_posix(): p for p in mappe.rglob("*") if p.is_file()}
    summar = {namn: md5(sti.read_bytes()) for namn, sti in lokale.items() if namn != SLUTT}
    fjerne = finst(s3, bucket, prefiks)
    komplett = fjerne.pop(SLUTT, None) is not None
    ulike = [n for n, etag in fjerne.items() if summar.get(n) != etag]
    if ulike:
        raise ValueError(f"{len(ulike)} filer i {prefiks} er ulike dei nye, t.d. {ulike[0]}. Ingenting er endra der.")
    nye = sorted(set(summar) - set(fjerne))
    if komplett and nye:
        raise ValueError(f"{prefiks} er merkt som komplett, men manglar {len(nye)} filer, t.d. {nye[0]}.")
    if komplett:
        kontroller_manifest(s3, bucket, prefiks, manifest)
        print(f"{prefiks}: uendra, ingenting å laste opp")
        return

    def skriv(namn, innhaldstype):
        return skriv_vilkaar(s3, bucket, prefiks + namn, lokale[namn].read_bytes(), {"IfNoneMatch": "*"},
                             CacheControl=LANG, ContentType=innhaldstype)

    def send(namn):
        if not skriv(namn, "application/octet-stream"):
            # Til dømes eit nytt forsøk etter at det første likevel kom fram.
            if finst(s3, bucket, prefiks + namn).get("") != summar[namn]:
                raise ValueError(f"{prefiks}{namn} vart skriven med anna innhald undervegs")

    start = time.monotonic()
    with ThreadPoolExecutor(traadar) as pool:
        jobbar = [pool.submit(send, namn) for namn in nye]
        try:
            for i, jobb in enumerate(as_completed(jobbar), 1):
                jobb.result()
                if i % 10000 == 0:
                    print(f"{i} av {len(nye)} filer, {time.monotonic() - start:.0f} s", flush=True)
        except BaseException:
            # Stopp ved første varige feil, i staden for å prøve alle filene i køen.
            pool.shutdown(cancel_futures=True)
            raise
    # Kontroller at alt er på plass før generasjonen blir merkt som komplett.
    if finst(s3, bucket, prefiks) != summar:
        raise ValueError(f"Filene i {prefiks} stemmer ikkje med pakka. Køyr på nytt.")
    if not skriv(SLUTT, "application/json"):
        kontroller_manifest(s3, bucket, prefiks, manifest)
    print(f"{prefiks}: {len(nye)} nye filer, {len(fjerne)} fanst frå før, {time.monotonic() - start:.0f} s")


def last_opp(s3, bucket, pakke, gjeldande=False, traadar=64):
    maske, klassar = (kontroller(pakke / d) for d in ("maske", "klassar"))
    if klassar["maske"] != maske["generasjon"]:
        raise ValueError("Klasserasteret høyrer til ei anna maske")
    if gjeldande and maske["omrade"] != "0000_Norge":
        raise ValueError("Berre heile landet kan bli gjeldande")
    peikar = f"{ROT}/gjeldande.json"
    # Les peikaren før opplastinga, så ei anna aktivering i mellomtida blir oppdaga.
    foer = finst(s3, bucket, peikar).get("") if gjeldande else None
    last_opp_del(s3, bucket, pakke / "maske", maske, f"{ROT}/g{maske['generasjon']}/", traadar)
    last_opp_del(s3, bucket, pakke / "klassar", klassar, f"{ROT}/klassar/k{klassar['generasjon']}/", traadar)
    if gjeldande:
        data = json.dumps({"generasjon": maske["generasjon"], "klassar": klassar["generasjon"]}).encode()
        vilkaar = {"IfMatch": f'"{foer}"'} if foer else {"IfNoneMatch": "*"}
        if not skriv_vilkaar(s3, bucket, peikar, data, vilkaar, CacheControl=KORT, ContentType="application/json"):
            if les(s3, bucket, peikar) != data:
                raise ValueError("Peikaren vart endra undervegs. Kontroller han, og køyr på nytt.")
        print("Gjeldande generasjon:", maske["generasjon"])


if __name__ == "__main__":
    import boto3
    from botocore.config import Config

    argument = [a for a in sys.argv[1:] if a != "--gjeldande"]
    if len(argument) != 1:
        sys.exit(__doc__)
    manglar = [k for k in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET") if not os.environ.get(k)]
    if manglar:
        sys.exit(f"Manglar {', '.join(manglar)}. Legg dei inn under Settings → Environments → r2-produksjon.")
    klient = boto3.client(
        "s3", endpoint_url=os.environ["R2_ENDPOINT"], region_name="auto",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        config=Config(max_pool_connections=64, retries={"max_attempts": 8, "mode": "adaptive"},
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )
    last_opp(klient, os.environ["R2_BUCKET"], Path(argument[0]), "--gjeldande" in sys.argv)
