# Blir lesen inn (`. /repo/verktoy/bygg_og_test.sh`) i byggjebiletet, av både test.yml og maal.yml.
# Installerer verktya, byggjer /tmp/landsmaal og køyrer alle testane. Repoet ligg i /repo.
apt-get update -qq
apt-get install -yq --no-install-recommends ca-certificates curl unzip time g++ libdeflate-dev libgdal-dev=3.10.3+dfsg-1 python3-gdal=3.10.3+dfsg-1 python3-numpy=1:2.2.4+ds-1 >/dev/null
src=/repo/verktoy/maaling/sjomaske
pub=/repo/verktoy/publisering
g++ -std=c++17 -O3 $(gdal-config --cflags) $src/landsmaal.cpp $(gdal-config --libs) -ldeflate -o /tmp/landsmaal
/usr/bin/python3 -m unittest discover -s $src -p "test_*.py"
/usr/bin/python3 -m unittest discover -s $pub -p "test_*.py"
/usr/bin/python3 $src/test_landsmaal.py /tmp/landsmaal
