// Måling for #666 og #892. Bearbeider Kartverket Dybdedata og N50 (CC BY 4.0).
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <deque>
#include <fstream>
#include <iostream>
#include <libdeflate.h>
#include <map>
#include <memory>
#include <ogrsf_frmts.h>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>
using namespace std;
using I = int64_t;
using U = uint64_t;
using Byte = uint8_t;
using Data = vector<Byte>;
enum Klasse { Ut, Sjo, Innsjo, Land, Torr, Skjer, Kyst, IkkjeMaalt, Naer };
// M er meter per finflis, Q er einingar per meter. Flytt x-origo
// 1000 km vestover for positiv heiltalsdivisjon, også på Vestlandet.
// O er deleleg med 4000, så begge flisenetta er uendra.
constexpr int M = 1000, Q = 10000, B = M * Q, O = 1000000;
double now() {
  return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();
}
void require(bool ok, string msg) {
  if (!ok)
    throw runtime_error(msg);
}
struct Edge {
  I x, y, X, Y;
  int c;
};
struct Rock {
  double x, y;
  bool marine = true;
};
using E = pair<U, U>;
struct Strip {
  map<int, deque<E>> raw;
  vector<Edge> extra;
  vector<Rock> rocks;
};
map<int, Strip> strips;
map<int, vector<Rock>> rocks;

// Pakk endepunkt med 0,1 mm presisjon relativt til kilometerstripa.
// Retningsbiten let oss fjerne motsette kantar mellom djupnepolygon.
void add(I x, I y, I X, I Y, int c) {
  for (int s = min(y, Y) / B; s <= max(y, Y) / B; s++) {
    auto &t = strips[s];
    I a = y - I(s) * B + B, b = Y - I(s) * B + B;
    if (min(a, b) < 0 || max(a, b) >= (1 << 27))
      t.extra.push_back({x, y, X, Y, c});
    else {
      require(x >= 0 && X >= 0 && max(x, X) < (1LL << 36), "Utanfor rutenettet");
      U u = (U(x) << 27) + a, v = (U(X) << 27) + b;
      t.raw[c].emplace_back(min(u, v), max(u, v) | (U(u > v) << 63));
    }
  }
}
// Ein ring der alle punkta ligg på éi linje etter avrundinga, har ikkje areal.
bool collapsed(const vector<pair<I, I>> &p) {
  size_t k = 1;
  while (k < p.size() && p[k] == p[0])
    k++;
  if (k >= p.size())
    return true;
  __int128 dx = p[k].first - p[0].first, dy = p[k].second - p[0].second;
  for (auto [x, y] : p)
    if (dx * (y - p[0].second) != dy * (x - p[0].first))
      return false;
  return true;
}
void polygon(OGRGeometry *g, int c) {
  auto type = wkbFlatten(g->getGeometryType());
  if (type == wkbMultiPolygon) {
    for (auto p : *g->toMultiPolygon())
      polygon(p, c);
    return;
  }
  require(type == wkbPolygon, "Venta polygon");
  if (c == Land || c == Torr) {
    OGREnvelope e;
    g->getEnvelope(&e);
    OGRPreparedGeometryH prepared = nullptr;
    for (auto it = rocks.lower_bound(int(e.MinY / M)); it != rocks.end() && it->first <= e.MaxY / M;
         it++)
      for (auto &r : it->second)
        if (r.marine && e.MinX <= r.x && r.x <= e.MaxX && e.MinY <= r.y && r.y <= e.MaxY) {
          if (!prepared)
            prepared = OGRCreatePreparedGeometry(OGRGeometry::ToHandle(g));
          require(prepared, "Krev GDAL med GEOS");
          OGRPoint p(r.x, r.y);
          if (OGRPreparedGeometryContains(prepared, OGRGeometry::ToHandle(&p)))
            r.marine = false;
        }
    if (prepared)
      OGRDestroyPreparedGeometry(prepared);
  }
  bool outer = true;
  for (auto r : *g->toPolygon()) {
    vector<pair<I, I>> p;
    for (int j = 0; j < r->getNumPoints(); j++) {
      pair<I, I> q{llround(r->getX(j) * Q) + I(O) * Q, llround(r->getY(j) * Q)};
      if (p.empty() || p.back() != q)
        p.push_back(q);
    }
    // Same regel som fell_saman i bygg.py: utan ytre ring fell heile flata bort.
    if (collapsed(p)) {
      if (outer)
        return;
      continue;
    }
    outer = false;
    for (size_t j = 1; j < p.size(); j++)
      add(p[j - 1].first, p[j - 1].second, p[j].first, p[j].second, c);
  }
}
void readall(char *path, char *n50, bool pilot) {
  GDALAllRegister();
  for (int src = 0; src < 2; src++) {
    auto ds = GDALDataset::Open(src ? n50 : path, GDAL_OF_VECTOR);
    require(ds, "Kan ikkje opne kjelda");
    using Job = pair<int, string>;
    vector<Job> jobs = {{Skjer, "skjer"},
                        {Land, "landareal"},
                        {Torr, "torrfall"},
                        {Sjo, "dybdeareal"},
                        {IkkjeMaalt, "ikkekartlagtsjomaltomr"}};
    if (pilot)
      jobs = {{Skjer, "Skjær"},
              {Land, "Landareal"},
              {Torr, "Tørrfall"},
              {Sjo, "Dybdeareal"},
              {IkkjeMaalt, "IkkeKartlagtSjømåltOmr"}};
    if (src) {
      jobs = {{Innsjo, "N50_Arealdekke_omrade"}};
      if (pilot)
        jobs = {{Innsjo, "Innsjø"}, {Innsjo, "InnsjøRegulert"}};
    }
    for (auto [c, name] : jobs) {
      auto l = ds->GetLayerByName(name.c_str());
      if (!l && pilot && (name == "InnsjøRegulert" || c == IkkjeMaalt))
        continue;
      require(l, "Manglar " + name);
      auto ref = l->GetSpatialRef();
      require(ref && ref->GetAuthorityCode(nullptr) &&
                  atoi(ref->GetAuthorityCode(nullptr)) == (pilot ? 25832 : 25833),
              "Feil EPSG");
      if (src && !pilot)
        require(l->SetAttributeFilter("objtype IN ('Innsjø','InnsjøRegulert')") == OGRERR_NONE,
                "N50-filter");
      I count = 0, empty = 0;
      CPLErrorReset();
      for (auto &f : *l) {
        OGRGeometry *g = f->GetGeometryRef();
        if (!g || g->IsEmpty()) {
          empty++;
          continue;
        }
        count++;
        if (c == Skjer) {
          auto p = g->toPoint();
          rocks[int(p->getY() / M)].push_back({p->getX(), p->getY()});
        } else
          polygon(g, c);
      }
      require(CPLGetLastErrorType() < CE_Failure && count > 0, "Lesefeil " + name);
      cout << name << " " << count << " tomme " << empty << endl;
    }
    GDALClose(ds);
  }
  for (auto &[s, points] : rocks)
    for (auto r : points)
      for (int j = int((r.y - 6) / M); j <= int((r.y + 6) / M); j++)
        strips[j].rocks.push_back(r);
}
// Kantar som når utanfor det pakka formatet (meir enn 1 km sør eller om lag 12 km
// nord for stripa), ligg i extra. Felleskantar må bort der òg, elles blir cellene
// langs dei uavklart kyst (#991).
void reduceLongEdges(Strip &t) {
  map<tuple<int, I, I, I, I>, int> sums;
  for (auto [x, y, X, Y, c] : t.extra) {
    if (pair(x, y) < pair(X, Y))
      sums[{c, x, y, X, Y}]++;
    else
      sums[{c, X, Y, x, y}]--;
  }
  t.extra.clear();
  for (auto &[key, sum] : sums) {
    auto [c, x, y, X, Y] = key;
    for (int j = 0; j < abs(sum); j++)
      t.extra.push_back(sum > 0 ? Edge{x, y, X, Y, c} : Edge{X, Y, x, y, c});
  }
}
// Sorter på start og slutt uavhengig av retninga. MultiPolygon i
// FileGDB har orienterte ringar. Delte kantar får motsett forteikn.
void reduceEdges(Strip &t, int s) {
  reduceLongEdges(t);
  for (auto &[c, d] : t.raw) {
    vector<E> v(d.begin(), d.end());
    d.clear();
    sort(v.begin(), v.end(), [](E a, E b) {
      return a.first != b.first ? a.first < b.first : (a.second << 1) < (b.second << 1);
    });
    for (size_t i = 0; i < v.size();) {
      auto [u, w] = v[i];
      int sum = 0;
      do {
        sum += v[i++].second >> 63 ? -1 : 1;
      } while (i < v.size() && v[i].first == u && (v[i].second << 1) == (w << 1));
      w &= ~(1ULL << 63);
      if (sum < 0)
        swap(u, w);
      auto y = [&](U h) { return I(h % (1 << 27)) + I(s) * B - B; };
      for (int j = 0; j < abs(sum); j++)
        t.extra.push_back({I(u >> 27), y(u), I(w >> 27), y(w), c});
    }
  }
}
struct Event {
  int x, k, d;
  bool operator<(const Event &b) const {
    return x < b.x;
  }
};
using Rows = array<vector<Event>, M>;
// Kryssingar gir innsida ved hjelp av omløpstal. Eigne intervall
// markerer celler der linjestykket går gjennom det indre. Ein kant som berre
// følgjer cellegrensa eller rører eit hjørne, deler ikkje cella (ADR-0050).
void edges(Rows &rows, const Strip &t, int s) {
  for (auto [x, y, X, Y, c] : t.extra) {
    int dir = 1;
    if (y > Y) {
      swap(x, X);
      swap(y, Y);
      dir = -1;
    }
    if (y == Y && y % Q == 0)
      continue;
    // Siste rad er open i nord: ein kant som sluttar på y = j * Q, er ikkje i rad j.
    I last = y == Y ? y / Q : (Y - 1) / Q;
    for (int j = max<I>(s * M, y / Q); j <= min<I>((s + 1) * M - 1, last); j++) {
      auto &v = rows[j - s * M];
      I lo = I(j) * Q, mid = lo + Q / 2;
      auto at = [&](I p) { return (x + double(X - x) * (p - y) / (Y - y)) / Q; };
      // Eksakte brøkar: i double kan eit overlapp på 1e-11 m bli rein kontakt,
      // og cella feilaktig sjø (#979). x er alt forskoven og aldri negativ.
      using Wide = __int128;
      Wide dy = y == Y ? 1 : Y - y, den = dy * Q;
      auto num = [&](I p) -> Wide { return Wide(x) * dy + Wide(X - x) * (p - y); };
      Wide a = y == Y ? x : num(max(y, lo)), b = y == Y ? X : num(min(Y, lo + Q));
      int from = min(a, b) / den, to = (max(a, b) + den - 1) / den;
      if (from < to) {
        v.push_back({from, c + 9, 1});
        v.push_back({to, c + 9, -1});
      }
      if (y <= mid && mid < Y)
        v.push_back({int(ceil(at(mid) - 0.5)), c, dir});
    }
  }
  for (auto r : t.rocks) {
    double x = r.x + O, y = r.y;
    for (int j = max(s * M, int(ceil(y - 5)) - 1); j <= min((s + 1) * M - 1, int(y + 5)); j++) {
      auto &v = rows[j - s * M];
      if (j == int(y)) {
        v.push_back({int(x), Skjer, 1});
        v.push_back({int(x) + 1, Skjer, -1});
      }
      if (!r.marine)
        continue;
      double dy = max({0., y - j - 1, j - y});
      double dx = sqrt(max(0., 25 - dy * dy));
      v.push_back({int(ceil(x - dx)) - 1, Naer, 1});
      v.push_back({int(x + dx) + 1, Naer, -1});
    }
  }
}
// Plass 0–8 er omløpstal og skjerpunkt. 9–17 tel grenseintervall
// for dei same klassane. Ei grensecelle kan aldri stadfeste sjø.
Byte classify(const array<int, 18> &f) {
  if (f[Skjer])
    return Skjer;
  bool other = false;
  for (int k : {Innsjo, Torr, IkkjeMaalt, Land}) {
    if (f[k] && !f[k + 9])
      return k;
    if (f[k] || f[k + 9])
      other = true;
  }
  if (other || f[Sjo + 9])
    return Kyst;
  return f[Sjo] ? (f[Naer] ? Naer : Sjo) : Ut;
}
// Berre ikkje-tomme intervall. Heile havfliser krev éin post,
// og vi slepp å utvide dei til éin million klassebyte.
struct Span {
  int start, end;
  Byte value;
};
struct Tile {
  vector<Span> spans;
  int count = 0;
  int value = -1;
  void append(int start, int end, Byte c) {
    if (!count)
      value = c;
    if (value != c)
      value = -1;
    count += end - start;
    if (!spans.empty() && spans.back().end == start && spans.back().value == c)
      spans.back().end = end;
    else
      spans.push_back({start, end, c});
  }
};
map<int, Tile> scan(Rows &rows) {
  map<int, Tile> tiles;
  for (int j = 0; j < M; j++) {
    auto &v = rows[M - 1 - j];
    sort(v.begin(), v.end());
    array<int, 18> f{};
    int last = 0;
    for (size_t i = 0; i < v.size();) {
      int x = v[i].x;
      Byte val = classify(f);
      if (val)
        for (int a = last; a < x;) {
          int id = a / M, b = min(x, (id + 1) * M);
          tiles[id].append(j * M + a % M, j * M + b - id * M, val);
          a = b;
        }
      do {
        f[v[i].k] += v[i].d;
        i++;
      } while (i < v.size() && v[i].x == x);
      last = x;
    }
    for (int a : f)
      require(!a, "Open ring");
  }
  return tiles;
}
struct Stats {
  I full = 0, zero = 0, files = 0, bytes = 0;
  double seconds = 0;
  void print(string name) {
    cout << name << " filer " << files << " byte " << bytes << " einsarta " << full << " utan "
         << zero << " s " << seconds << endl;
  }
};
Stats fine, classes, coarse;
libdeflate_compressor *compressor;
Data buf(1100000);
bool writeTiles;
ofstream indexFile;
// Komprimer kvar fil for seg. Kontrollkøyringar kan òg lagre
// nyttelasta på disk. Indeksen registrerer eksakt storleik.
void save(Stats &r, const Data &data, int x, int y, char kind) {
  auto n = libdeflate_gzip_compress(compressor, data.data(), data.size(), buf.data(), buf.size());
  require(n > 0, "gzip");
  r.files++;
  r.bytes += n;
  indexFile << kind << " " << x << " " << y << " f " << n << "\n";
  if (writeTiles) {
    ofstream file(string(1, kind) + to_string(x) + "_" + to_string(y) + ".gz", ios::binary);
    file.write((char *)buf.data(), n);
    file.close();
    require(file.good(), "Skrivefeil");
  }
}
void uniform(Stats &r, int x, int y, char kind, int val) {
  if (val)
    r.full++;
  else
    r.zero++;
  indexFile << kind << " " << x << " " << y << " " << val << "\n";
}
void pack(Stats &r, const Data &data, int x, int y, char kind) {
  Data bits(data.size() / 8);
  int sea = 0;
  for (size_t i = 0; i < data.size(); i += 8) {
    int a = 0;
    for (int k = 0; k < 8; k++) {
      int b = data[i + k] == Sjo;
      sea += b;
      a = 2 * a + b;
    }
    bits[i / 8] = a;
  }
  if (!sea || sea == int(data.size()))
    uniform(r, x, y, kind, sea > 0);
  else
    save(r, bits, x, y, kind);
}
// Ein 4 km-blokk får 4 × 4 finfliser. Manglande delruter står
// som null. Sortering frå sør mot nord krev snudd radindeks.
map<pair<int, int>, Data> groups;
void emit(int x, int y, const Tile &t) {
  auto &g = groups[{x / 4, y / 4}];
  if (g.empty())
    g.resize(160 * 160);
  int start = (3 - y % 4) * 40 * 160 + (x % 4) * 40;
  int id = x - O / M;
  if (t.count == M * M && t.value >= 0) {
    uniform(classes, id, y, 'k', t.value);
    uniform(fine, id, y, 'm', t.value == Sjo);
    if (t.value == Sjo)
      for (int j = 0; j < 40; j++)
        memset(&g[start + j * 160], Sjo, 40);
    return;
  }
  Data data(M * M);
  for (auto span : t.spans)
    memset(data.data() + span.start, span.value, span.end - span.start);
  double p = now();
  save(classes, data, id, y, 'k');
  classes.seconds += now() - p;
  p = now();
  pack(fine, data, id, y, 'm');
  fine.seconds += now() - p;
  p = now();
  for (int j = 0; j < 40; j++)
    for (int k = 0; k < 40; k++) {
      bool sea = true;
      for (int a = 0; a < 25 && sea; a++) {
        auto row = data.data() + (25 * j + a) * M + 25 * k;
        for (int i = 0; i < 25; i++)
          if (row[i] != Sjo) {
            sea = false;
            break;
          }
      }
      g[start + j * 160 + k] = sea;
    }
  coarse.seconds += now() - p;
}
void flushGroups() {
  double p = now();
  for (auto &[key, g] : groups)
    pack(coarse, g, key.first - O / 4000, key.second, 'g');
  groups.clear();
  coarse.seconds += now() - p;
}
int main(int argc, char **argv) try {
  require(argc == 4, "Bruk: landsmaal horten|fgdb|fgdb-filer djupnedata n50");
  bool pilot = string(argv[1]) == "horten";
  writeTiles = pilot || string(argv[1]) == "fgdb-filer";
  require(writeTiles || string(argv[1]) == "fgdb", "Ukjend modus");
  require(!ifstream("indeks.txt").good(), "Bruk ei tom resultatmappe");
  indexFile.open("indeks.txt");
  require(indexFile.good(), "Kan ikkje skrive indeks");
  compressor = libdeflate_alloc_compressor(6);
  require(compressor, "Komprimering");
  double start = now();
  readall(argv[2], argv[3], pilot);
  cout << "Lesing " << now() - start << endl;
  int prev = -1;
  for (auto &[s, t] : strips) {
    if (s / 4 != prev)
      flushGroups();
    prev = s / 4;
    reduceEdges(t, s);
    Rows rows;
    edges(rows, t, s);
    for (auto &[x, tile] : scan(rows))
      emit(x, s, tile);
    t = Strip();
    if (s % 100 == 0)
      cerr << s << " " << fine.files << " " << now() - start << endl;
  }
  flushGroups();
  indexFile.close();
  require(indexFile.good(), "Indeksfeil");
  libdeflate_free_compressor(compressor);
  cout << "Totalt " << now() - start << endl;
  fine.print("1m");
  coarse.print("25m");
  classes.print("8bit");
} catch (const exception &e) {
  cerr << e.what() << endl;
  return 1;
}
