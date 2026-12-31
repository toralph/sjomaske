# Byggjetid og lagring for sjømaska (#666 og #892)

Målinga brukar leveringsformatet i [ADR-0048](../../../docs/adr/0048-format-og-lagring-for-sjomaska.md).
Ho gir eit kapasitetsmål. **Ikkje publiser desse flisene som pilotmaske.**
Klassifiseringa er lik `bygg.py` i dei seks frosne Horten-utsnitta. I heile
Horten-pakka (187 millionar celler) er 115 celler ulike, sjå «Kjende avvik».
Rogaland er kontrollert med tilfeldige ruter, sjå «Kontroll på Rogaland».
DTM-kontroll av heile landet, kopling til ein DTM-generasjon, R2-opplasting og klientendringar er utanfor målinga.

## Kva tel vi?

- Kvar 1 km-flis har 1000 × 1000 celler på 1 m. Ei 4 km-flis har
  160 × 160 celler på 25 m. Ei grov celle er sjø akkurat når alle dei 625
  underliggjande cellene er stadfesta sjø. Radene går frå nord mot sør.
  Bit 7 i første byte er den nordvestlegaste cella.
- Begge nivå bruker 1 bit per celle. Ei flis som er heilt sjø eller
  heilt utan sjø får berre ein indeksverdi. Eit separat 8 bit-raster på
  1 m tek vare på alle ni klassane. Også her står einsarta fliser berre i
  indeksen med klassen sin. Fliser utan kjeldedata er implisitt utan dekning.
- Kvar blanda flis blir pakka separat med gzip utan tidsstempel
  (libdeflate nivå 6). Filtalet er talet på desse nyttelastene.
  Indeksen er målt som ukomprimert tekst. Kvar linje har nivå
  (`m` for 1 m, `g` for 25 m, `k` for klassar), flisnummer aust og nord
  frå origo (0, 0), og anten ein konstant verdi eller `f` og talet på byte.
- Veggklokka går frå opning av lokale FileGDB-kjelder til lukking av
  indeksen. Modusen `fgdb` komprimerer alle filene i minnet og skriv berre
  indeksen til disk. `fgdb-filer` skriv òg kvar gzip-fil til disk. Tid per
  nivå omfattar pakking og komprimering, for 25 m også aggregering. Resten
  er felles arbeid, mellom anna lesing, sortering og rasterisering. Nedlasting,
  utpakking, sjekksumkontroll og etterkontroll er utanfor.

## Resultat

Rogaland vart målt på nytt 29. desember 2026, etter rettingane i #979 og #991 og
med nyare N50. To køyringar med skriving av alle filene gav identiske filer og
indeks. Totaltidene var 28,22 og 26,50 s på Intel Xeon 2,30 GHz. Første køyring er
brukt i tabellen. Den første målinga, med den gamle regelen, gav 3 240 filer på 1 m.
Nedgangen kjem truleg mest av at lange felleskantar no blir fjerna (#991).

| Område | Nivå | Filer | Byte | Tid (s) |
| --- | --- | ---: | ---: | ---: |
| Rogaland | 1 m, 1 bit | 2 875 | 5 914 825 | 3,93 |
| Rogaland | 25 m, 1 bit | 450 | 119 719 | 0,62 |
| Rogaland | 1 m, 8 bit | 10 278 | 46 116 041 | 15,83 |
| Rogaland | Felles arbeid og indeks | 1 | 506 277 | 7,84 |

Tala for landet under er frå den gamle regelen og ei anna maskin.

Landsmålinga tok **756,90 s**. Dei to bitnivåa kravde **214 977 815 byte
i 203 964 filer**. Med klasseraster og tekstindeks vart det **1 633 242 589
byte i 593 687 filer**. MB og GB er desimale. Tider er avrunda kvar for seg.
Under delar av landskøyringa gjekk kontrollar og testar på same maskin.

| Område | Nivå | Filer | Komprimerte byte (indeks i klartekst) | Tid (s) |
| --- | --- | ---: | ---: | ---: |
| Noreg | 1 m, 1 bit | 164 916 | 209 376 122 | 125,94 |
| Noreg | 25 m, 1 bit | 39 048 | 5 601 693 | 37,86 |
| Noreg | 1 m, 8 bit | 389 722 | 1 348 042 081 | 391,34 |
| Noreg | Felles arbeid og indeks | 1 | 70 222 693 | 201,76 |

Samanlikna med overslaget i ADR-0048 er 1 m-bitmaska 16 % større og
har 18 % fleire filer. På 25 m er det 12 % fleire byte og 63 % fleire
filer. Klasserasteret er 2,25 gonger overslaget på 600 MB. Her er også
innsjøar i innlandet og heile dekninga i havet med, og komprimeringsbibliotek
og nivå kan påverke samanlikninga. Dette er éi landskøyring.

På 1 m vart 1 934 465 reine sjøfliser og 389 899 utan sjø representerte
med indeksverdi. På 25 m var tala 95 945 og 25 429. Summane av byte og
filer vart etterrekna frå 5 138 982 indekspostar. Indeksen har SHA-256
`48bb2a0f4d6db2992b015bd8de990fec7660f1dc51be1df983632b1ddfd02847`
og tek 13 954 323 byte med `gzip -6 -nc indeks.txt` i staden for klartekst.
Av kjeldeobjekta hadde 13 ingen geometri (4 djupneareal, 3 landareal,
4 tørrfall og 2 skjer). Desse er utelatne. N50-filteret gav 1 023 470 objekt.

Rogaland hadde 5 582 reine sjøfliser og 8 459 utan sjø på 1 m.
På 25 m var tala 230 og 470. Alle dei 34 982 indekspostane vart
kontrollerte mot filene. Dekoda bitar på 1 m stemde med sjøklassen.
På 25 m stemde kvar bit med OG av 625 bitar frå 1 m. Indeksen har SHA-256
`dd2f9e535ed1d4c249fff59d78a3b3497ee306abfd7cf52c3593680db5017d54`.

## Kontroll av klassifiseringa

`landsmaal.cpp` les dybdeareal, land, tørrfall, ikkje sjømålt område,
skjer og innsjøar (inkludert regulerte). Verktøyet rundar
koordinatane til 0,1 mm, som er presisjonen til FileGDB, og fjernar så motsette
felleskantar mellom polygon i same klasse. Deretter bruker det omløpstal langs
kvar rad og markerer grenseceller separat. Skjer får 5 m margin i sjø dersom
punktet ikkje er strengt inne i land eller tørrfall. Tilnærminga føreset
samsvarande polygonkantar. Kantar som ikkje samsvarar, blir ståande som
uavklart kyst. Ein kant som berre følgjer cellegrensa eller rører eit hjørne,
gjer ikkje cella til grensecelle (ADR-0050). Intervallet blir rekna med eksakte
heiltalsbrøkar, så òg svært små overlapp tel.

Kantregelen kom inn 27. desember 2026, etter målingane over. På heile
Horten-pakka endra han 443 av 187 millionar celler, 4 av dei til sjø. Tal og
indeks-sjekksum for landet er frå den gamle regelen, så ei ny
køyring gir litt andre byte og ein annan indeks.

`bygg.py` rundar på same måte før union (ADR-0050). Begge utelèt ringar som blir ei
linje eller eit punkt etter avrundinga. `kontroll_landsmaal.py`
samanliknar alle ni klassane på dei seks frosne Horten-utsnitta i
[grunnlag.json](grunnlag.json), EPSG:25832, og feilar ved avvik. Resultatet er
**0 ulike celler i alle seks**. `landsmaal.cpp` les heile kommunen og `bygg.py`
berre polygona i utsnittet, så svaret avheng heller ikkje av utvalet.

`test_landsmaal.py <program> [rundar]` samanliknar òg verktøya på tilfeldige polygon
med hjørne på eit grovt rutenett, så mange kantar ligg på cellegrenser. 200 rundar
(4,5 millionar celler) gav 0 ulike celler. Med den gamle kantregelen var det 20 907
av 1 125 000. Arbeidsflyten «Sjekk sjømaskepiloten» køyrer 50 rundar og
`kontroll_landsmaal.py`.

Ei breiare prøve 27. desember 2026 samanlikna 40 tilfeldige kystruter på 500 × 500 m
i Horten (10 millionar celler). `landsmaal.cpp` gav ingen ekstra sjøceller.
95 celler var strengare: uavklart kyst der `bygg.py` gav sjø.

**Kjende avvik**

- I heile Horten-pakka (187 millionar celler) er 115 celler uavklart kyst i
  `landsmaal.cpp` og sjø i `bygg.py`. Alle følgjer to felleskantar
  mellom djupneareal der kantane i dei to polygona ikkje samsvarar. 95 celler skuldast
  GML-støy ved eit halvt steg, som runda endepunktet til 0,1 mm ulikt. Langs den andre
  kanten (20 celler) har polygona ulike knekkpunkt. Landsmetoden er her den strengaste.

**Retta avvik (#991)**

Tala gjeld heile Horten-pakka, kontrollert 29. desember 2026 med GDAL 3.8.4.

- `bygg.py` gav land i heile 5 m-celler som ei innsjøstrand kryssa inne i landarealet.
  No blir ei celle forfina til 1 m når ein klasse med høgare prioritet overlappar henne.
  I 322 ruter på 25 × 25 m langs innsjøstrender var 17 798 av 201 250 celler ulike av
  denne grunnen.
- `landsmaal.cpp` fjerna ikkje felleskantar som gjekk meir enn 1 km sør eller om lag
  12 km nord for kilometerstripa. 5 081 celler langs slike kantar vart uavklart kyst:
  4 047 var land og 1 034 sjø. Måletala for landet over er frå før rettinga.

### Dei 503 cellene i den første målinga

Før avrundinga kom inn i `bygg.py`, gav landsmetoden 503 fleire sjøceller enn
piloten (26 ved Vealøs og 477 i skjergarden). Cellene var ekte sjø:

- Alle låg på grensa mellom to djupneareal, minst 17 m frå kartlagt land og
  12 m frå tørrfall.
- Glipene mellom areala var høgst om lag 10 nm breie. GML-koordinatane har opptil
  ti desimalar, og glipene er støy i dei siste.
- Union av djupnepolygona reagerte ulikt på støyen etter kor mange polygon som
  var med: 416 avvik med heile kommunen og 0 med same utval som piloten.
- Ingen av cellene har ei målt høgd ulik 0. I dei frosne 1 m-høgdene er 175
  nøyaktig 0 og 42 hol; 286 ligg utanfor 1 m-utsnitta. I 10 m-høgdene er alle 0.

Avrunding til 1 mm gav 4 celler ulikt landsmetoden.

## Kontroll på Rogaland

Køyrt 29. desember 2026 med GDAL 3.8.4 (#892). `kontroll_fylke.py` trekkjer ruter på
500 × 500 m per kysttype med fast frø og samanliknar alle ni klassane med `bygg.py`.
Begge les same FileGDB. Ei rute kan høyre til fleire typar.

| Type | Ruter å velje mellom | Prøvde | Ulike celler | Ekstra sjø i `landsmaal.cpp` |
| --- | ---: | ---: | ---: | ---: |
| Bratt fjord (minst 200 m høgdeskilnad) | 263 | 60 | 116 | 0 |
| Skjergard (minst tre skjer) | 444 | 60 | 2 | 0 |
| Smalt sund | 294 | 60 | 1 257 | 0 |
| Innsjø | 13 997 | 60 | 0 | 0 |
| Kant av dekninga | 883 | 60 | 0 | 0 |
| Ikkje sjømålt | 14 | 14 | 78 | 0 |
| Tilfeldig kyst | 5 651 | 60 | 167 | 0 |

Samla: 372 ruter, 93 millionar celler og 1 620 ulike (0,0017 %). **Ingen celle var sjø i
`landsmaal.cpp` og noko anna i `bygg.py`.** 1 453 var uavklart kyst der `bygg.py` gav sjø, og
167 uavklart kyst der han gav land. Alle ligg i seks ruter. Vi såg på kantane i kvar
av dei, og årsaka er feil i kjelda der naboflater ikkje har samsvarande kantar:

- Felles hjørne skil 0,1 mm mellom dei to flatene. Presisjonen i FileGDB hindrar altså
  ikkje dette, og avrundinga fjernar det ikkje.
- Den eine flata har eit knekkpunkt den andre manglar.
- To djupneareal overlappar kvarandre (1 257 celler i eitt sund).

Skriptet returnerer feilstatus når det finn ulike celler, så denne køyringa gjer det òg.

Fem flater (fire djupneareal og eitt tørrfall) har ringar som rører seg sjølve. `bygg.py`
avviser slike. Kontrollen rettar dei med `MakeValid`, som ikkje endra arealet.
`landsmaal.cpp` les dei utan retting.

I heile fylket (`maal_liner.py`) er 97 887 celler uavklart kyst meir enn 10 m frå alt anna enn sjø, altså
truleg slike liner. Det er 0,0014 % av 7,17 milliardar sjøceller. Dei gjer at 3 531
celler på 25 m (0,03 %) ikkje blir sjø. Vi let dei stå, sidan feilen går i trygg retning.

### Mot målte høgder

`maal_dtm.py` trekte 150 kystfliser på 1 × 1 km og henta `NHM_DTM_25833` på 1 m
(29. desember 2026). Av 82,5 millionar celler i stadfesta sjø hadde 247 023 (0,30 %) ei
anna høgd enn hol eller 0. Med Horten og Vågan var det 0,06–0,07 %, men der var utvalet
eit anna (ADR-0048), så tala kan ikkje samanliknast direkte.

- 98 % ligg i flekker som startar høgst 3 m frå land, tørrfall eller ein annan klasse.
  Avstandane tek med naboflisene. Høgdene er berre henta for dei trekte flisene, så dei
  153 av 4 787 flekkene som rører flisgrensa, er delte der.
- 1,5 % ligg i flate flekker (minst 50 celler, standardavvik under 10 cm).
- 81 229 celler er over 1 m, og 5 707 over 5 m.
- Den største flekken som startar meir enn 10 m frå land (935 celler, opptil 4,6 m, startar 25 m ut) ligg der
  Dybdedata har objekt av typen «utstikker». Kaiar og pirar er ikkje landareal i kjelda.

Dette støttar regelen om å fylle berre hol og maskere berre |h| < 1 mm: ei maske som
overstyrte målte høgder, ville ha fjerna kaiar og strandsone. Sjøklassen kan heller ikkje
brukast åleine til å hoppe over høgdeoppslag. Høgdene er ikkje kontrollerte mot flyfoto.

```sh
# Etter `landsmaal fgdb-filer` til mappa kontroll (sjå under). dtm50.tif er valfri og finn bratte fjordar.
python3 "$src/kontroll_fylke.py" Basisdata_11_Rogaland_25833_Dybdedata_FGDB.gdb \
  Basisdata_11_Rogaland_25833_N50Kartdata_FGDB.gdb kontroll 60 dtm50.tif
python3 "$src/maal_dtm.py" kontroll dtm-lager 150  # krev python3-scipy
python3 "$src/maal_liner.py" kontroll               # krev python3-scipy
```

## Gjenta målinga

Landet vart målt på Linux x86-64, AMD EPYC 9V45, to tilgjengelege CPU-ar, 8 GiB RAM.
Sjølve verktøyet køyrer på éin tråd. Bruk C++17, GDAL 3.10.3 med GEOS
3.13.1, libdeflate 1.23, Python 3.13 og NumPy 2.2.4. På Debian trengst
g++, libgdal-dev, libdeflate-dev, python3-gdal og python3-numpy.
Start i rota av repoet.

```sh
set -eu
src="$PWD/verktoy/maaling/sjomaske"
jobb=$(mktemp -d)
g++ -std=c++17 -O3 -Wall -Wextra $(gdal-config --cflags) "$src/landsmaal.cpp" \
  $(gdal-config --libs) -ldeflate -o "$jobb/landsmaal"
python3 "$src/test_landsmaal.py" "$jobb/landsmaal"

tag=sjomaske-pilot-kjelder-2026-12-18
git fetch origin "refs/tags/$tag"
git show "FETCH_HEAD:$tag.tar.gz" > "$jobb/horten.tar.gz"
cd "$jobb"
echo "062c07bb333b7018c6a5122178a24ac083e2ec5116d9811ad63d55ff56eed6c6  horten.tar.gz" | sha256sum -c -
tar xzf horten.tar.gz
python3 "$src/bygg.py" . --sjekk
python3 "$src/kontroll_landsmaal.py" . "$jobb/landsmaal"
```

Kjelder for EPSG:25833 er © Kartverket,
[Sjøkart – Dybdedata](https://nedlasting.geonorge.no/geonorge/ATOM-feeds/Dybdedata_AtomFeedFGDB.xml)
og [N50 Kartdata](https://nedlasting.geonorge.no/geonorge/ATOM-feeds/N50Kartdata_AtomFeedFGDB.xml),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), rasteriserte og komprimerte her.
Dybdedata for Rogaland og Noreg er frå høvesvis 30. november og 14. desember
2026 (tidsstempel på tabellane). N50 for landet er frå 18. desember og for Rogaland frå
25. desember 2026.
Lenkjene hos Geonorge er rullerande. `landsmaal.sha256` festar dei brukte
datatabellane og radindeksane. Ved avvik må ein finne det arkiverte uttrekket
eller rapportere ei ny måling med ny versjon. Sjekksummane gjeld ikkje
heile zip-filer. Berre nødvendige tabellar vart henta frå landsarkiva.

Med plass til å pakke ut heile arkiva kan ein køyre vidare slik i same skal.

```sh
for omrade in 11_Rogaland 0000_Norge; do
  for lag in Dybdedata N50Kartdata; do
    fil=Basisdata_${omrade}_25833_${lag}_FGDB.zip
    curl -fSL "https://nedlasting.geonorge.no/geonorge/Basisdata/$lag/FGDB/$fil" -o "$fil"
    unzip -q "$fil"
  done
  grep "  Basisdata_${omrade}_" "$src/landsmaal.sha256" | sha256sum -c -
  mkdir "$omrade"
  (cd "$omrade" && ../landsmaal fgdb ../Basisdata_${omrade}_25833_Dybdedata_FGDB.gdb \
    ../Basisdata_${omrade}_25833_N50Kartdata_FGDB.gdb)
  wc -c "$omrade/indeks.txt"
  sha256sum "$omrade/indeks.txt"
done

mkdir kontroll
(cd kontroll && ../landsmaal fgdb-filer ../Basisdata_11_Rogaland_25833_Dybdedata_FGDB.gdb \
  ../Basisdata_11_Rogaland_25833_N50Kartdata_FGDB.gdb)
cmp kontroll/indeks.txt 11_Rogaland/indeks.txt
python3 "$src/kontroll_landsmaal.py" --indeks kontroll
```
