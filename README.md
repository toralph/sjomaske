# sjomaske

Byggjer sjømaska til [Kulturavtrykk](https://kulturavtrykk.no) frå opne data frå Kartverket.
Byggjaren er flytta hit frå appkoden. Tilvisingar som `#892` og `ADR-0048` gjeld det repoet, som ikkje er ope.

- `verktoy/maaling/sjomaske/landsmaal.cpp` byggjer.
- `bygg.py` er uavhengig kontroll (`test_landsmaal.py`).
- [Målingar og metode](verktoy/maaling/sjomaske/landsmaal.md)

## Byggje og publisere

Arbeidsflyten **Bygg sjømaska** (Actions) hentar ferske data, byggjer, testar og pakkar.
Utan **Last opp** publiserer han ingenting. Med opplasting legg han ein ny, uforanderleg generasjon i
R2-bøtta `kulturavtrykk-sjomaske`. Med **Set som gjeldande** byter appen til han.

```
sjomaske/v1/gjeldande.json               kva generasjon appen skal bruke
sjomaske/v1/g{generasjon}/               maska, det einaste appen les
  generasjon.json                        rutenett, kjelder og kreditering (lasta opp sist)
  1m.indeks, 25m.indeks                  2 bit per flis: 0 utan sjø, 1 heilt sjø, 2 har fil
  1m/{x}_{y}.bin, 25m/{x}_{y}.bin        1 bit per celle, radvis frå nord
sjomaske/v1/klassar/k{generasjon}/       alle klassane, for kontroll og analyse
  generasjon.json                        kjelder og tilhøyrande maskegenerasjon
  {X}_{Y}.tar                            klassefliser, samla per 100 × 100 km
  indeks.txt.gz                          full indeks frå byggjaren
```

Generasjonen følgjer innhaldet: nye kjeldefiler som gir same maske, gir same generasjon og inga ny opplasting.
Fliser og indeksar er pakka med gzip som filinnhald, utan `Content-Encoding`. Koordinatane er EPSG:25833,
og `{x}_{y}` er sørvesthjørnet delt på flisstorleiken. `slaa_opp` i `pakk.py` viser korleis indeksen blir lesen.

Nøklane `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` og `R2_SECRET_ACCESS_KEY` (avgrensa til den eine bøtta) ligg som
hemmelegheiter i miljøet `r2-produksjon` (Settings → Environments), avgrensa til greina `main`. Ikkje legg dei
som repo-hemmelegheiter: då kan ein arbeidsflyt på kva grein som helst lese dei.

Vernet mot overskriving: generasjonane blir rekna ut på nytt før opplasting, og R2 får `If-None-Match`/`If-Match`
på alle skriv. Nettet i indeksen dekkjer berre fliser med sjø.

## Data og kreditering

© Kartverket, [Sjøkart – Dybdedata og N50 Kartdata](https://www.geonorge.no), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Dataa er bearbeidde (rasteriserte og komprimerte). Maska er ikkje eit navigasjonsprodukt.
