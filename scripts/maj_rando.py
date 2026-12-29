"""Itinéraires de ski de randonnée des Alpes françaises, lus une fois par mois sur Camptocamp.org (licence CC BY-SA 3.0).

    python3 scripts/maj_rando.py          relit tout (environ 10 minutes)

Écrit site/rando.json (la liste) et site/rando/<id>.json (un tracé par fichier : [lon, lat, altitude]).
Seuls les itinéraires avec un tracé, hors brouillons et situés dans un des 23 massifs du BRA sont gardés.
"""
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
API = "https://api.camptocamp.org/routes"
ALTI = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
# Passage des coordonnées de carte.json aux degrés (les mêmes nombres que GEO dans index.html)
GEO = {"an": (.00499323, 5.2228197, -.00349621, 46.4253734), "as": (.00542165, 5.5864695, -.00386321, 45.1793754)}
SENS = {"N": "N", "NE": "NE", "E": "E", "SE": "SE", "S": "S", "SW": "SO", "W": "O", "NW": "NO"}
R = 6378137


def lire(url, corps=None):
    for essai in range(5):
        try:
            tete = {"User-Agent": "bra-rando", "Content-Type": "application/json"}
            with urllib.request.urlopen(urllib.request.Request(url, corps, tete), timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                return None
        except (OSError, ValueError):
            pass
        time.sleep(3 * (essai + 1))
    raise SystemExit(f"Pas de réponse de {url[:80]}")


def degres(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def metres(a, b):
    return math.hypot((b[0] - a[0]) * math.cos(math.radians(a[1])), b[1] - a[1]) * 111195


def contours():
    carte = json.loads((SITE / "carte.json").read_text())
    liste = []
    for chaine, (a, b, k, q) in GEO.items():
        for code, m in carte[chaine]["massifs"].items():
            for morceau in re.split("[Mm]", m["d"])[1:]:
                n = [float(v) for v in re.findall(r"-?\d+\.?\d*", morceau)]
                liste.append((int(code), [(x * a + b, y * k + q) for x, y in zip(n[::2], n[1::2])]))
    return liste


def dedans(p, poly):
    ok = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            ok = not ok
    return ok


def ecart(p, a, b):
    """Distance en mètres du point p au segment ab."""
    c = math.cos(math.radians(p[1])) * 111195
    ax, ay, bx, by = (a[0] - p[0]) * c, (a[1] - p[1]) * 111195, (b[0] - p[0]) * c, (b[1] - p[1]) * 111195
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(ax + t * dx, ay + t * dy)


def massif(points, polys):
    """Le massif qui contient le plus de points ; à défaut, le plus proche à moins de 1,5 km (contours simplifiés)."""
    compte = {}
    for p in points[::max(1, len(points) // 40)]:
        for code, poly in polys:
            if dedans(p, poly):
                compte[code] = compte.get(code, 0) + 1
                break
    if compte:
        return max(compte, key=compte.get)
    p = points[len(points) // 2]
    d, code = min((min(ecart(p, a, b) for a, b in zip(poly, poly[1:] + poly[:1])), code) for code, poly in polys)
    return code if d < 1500 else None


def alleger(ligne, seuil=7):
    """Douglas-Peucker : retire les points qui ne changent pas le tracé de plus de 7 m."""
    garde, pile = {0, len(ligne) - 1}, [(0, len(ligne) - 1)]
    while pile:
        i, j = pile.pop()
        if j - i < 2:
            continue
        d, k = max((ecart(ligne[n], ligne[i], ligne[j]), n) for n in range(i + 1, j))
        if d > seuil:
            garde.add(k)
            pile += [(i, k), (k, j)]
    if len(garde) > 1200:  # enregistrement GPS très long ou très bruité
        return alleger([ligne[i] for i in sorted(garde)], seuil * 1.6)
    return [ligne[i] for i in sorted(garde)]


def altitudes(points):
    """Altitudes du modèle de terrain de l'IGN : celles des tracés sont souvent absentes ou fausses."""
    def lot(i):
        l = points[i:i + 1000]
        r = lire(ALTI, json.dumps({"lon": "|".join(f"{p[0]:.5f}" for p in l), "lat": "|".join(f"{p[1]:.5f}" for p in l),
                                   "resource": "ign_rge_alti_wld", "delimiter": "|", "zonly": "true"}).encode())
        if not r or len(r["elevations"]) != len(l):
            raise SystemExit("Altitudes de l'IGN indisponibles")
        return r["elevations"]
    with ThreadPoolExecutor(3) as equipe:
        return [z for morceau in equipe.map(lot, range(0, len(points), 1000)) for z in morceau]


def tracer(route):
    """Les morceaux du tracé en degrés, ou None."""
    d = lire(f"{API}/{route['document_id']}?cook=fr")
    g = d and (d.get("geometry") or {}).get("geom_detail")
    if not g:
        return None
    g = json.loads(g)
    lignes = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"] if g["type"] == "MultiLineString" else []
    lignes = [alleger([degres(p[0], p[1]) for p in l]) for l in lignes if len(l) > 1]
    lignes = [l for l in lignes if sum(metres(a, b) for a, b in zip(l, l[1:])) > 50]
    # Morceaux qui se suivent : on les recolle pour garder un seul profil
    suite = []
    for l in lignes:
        if suite and metres(suite[-1][-1], l[0]) < 60:
            suite[-1] += l[1:]
        else:
            suite.append(l)
    return suite or None


def niveau(ski, expo):
    if not ski:
        return 0
    if ski >= "3.2" or expo in ("E3", "E4"):
        return 3
    return 1 if ski <= "2.1" else 2


def main():
    routes, vus = [], 0
    while True:
        page = lire(f"{API}?act=skitouring&a=14274&limit=100&offset={vus}&pl=fr")
        routes += page["documents"]
        vus += 100
        if vus >= page["total"]:
            break
    noms_alpes = lambda r: [a["locales"][0]["title"] for a in r["areas"] or [] if a["area_type"] == "range"]
    routes = [r for r in {r["document_id"]: r for r in routes}.values()
              if (r.get("geometry") or {}).get("has_geom_detail") and r.get("quality") != "draft" and noms_alpes(r)]
    polys = contours()
    boite = (min(p[0] for _, l in polys for p in l) - .05, max(p[0] for _, l in polys for p in l) + .05,
             min(p[1] for _, l in polys for p in l) - .05, max(p[1] for _, l in polys for p in l) + .05)

    def proche(r):
        lon, lat = degres(*json.loads(r["geometry"]["geom"])["coordinates"][:2])
        return boite[0] < lon < boite[1] and boite[2] < lat < boite[3]
    routes = [r for r in routes if proche(r)]
    print(len(routes), "itinéraires à lire", flush=True)
    with ThreadPoolExecutor(4) as equipe:
        traces = list(equipe.map(tracer, routes))
    liste, points = [], []
    for r, lignes in zip(routes, traces):
        code = lignes and massif([p for l in lignes for p in l], polys)
        if code:
            liste.append((r, lignes, code))
            points += [p for l in lignes for p in l]
    print(len(liste), "gardés,", len(points), "points", flush=True)
    z = iter(altitudes(points))
    sortie, fichiers = [], {}
    for r, lignes, code in liste:
        lignes = [[[round(p[0], 5), round(p[1], 5), round(next(z))] for p in l] for l in lignes]
        if any(p[2] < -100 for l in lignes for p in l):
            continue  # hors du modèle de terrain
        l = r["locales"][0]
        titre = " : ".join(t.strip() for t in (l.get("title_prefix"), l["title"]) if t and t.strip())
        ski, expo = r.get("ski_rating"), r.get("ski_exposition")
        tous = [p for x in lignes for p in x]
        # Départ : l'extrémité la plus basse, car certains tracés sont dessinés à la descente
        a, b = lignes[0][0], lignes[-1][-1]
        if b[2] < a[2] - 100 and len(lignes) == 1:
            lignes[0].reverse()
        if not r.get("elevation_max") or max(p[2] for p in tous) - min(p[2] for p in tous) < 100:
            continue  # tracé trop court ou fiche trop incomplète pour être utile
        sortie.append({"id": r["document_id"], "nom": titre, "m": code, "n": niveau(ski, expo), "ski": ski, "expo": expo,
                       "d": r.get("height_diff_up"), "bas": r.get("elevation_min"), "haut": r["elevation_max"],
                       "o": [SENS[o] for o in r.get("orientations") or []], "j": r.get("durations") or [],
                       "p": [round(tous[0][0], 3), round(tous[0][1], 3)]})
        fichiers[r["document_id"]] = lignes
    ancien = SITE / "rando.json"
    avant = len(json.loads(ancien.read_text())["routes"]) if ancien.exists() else 0
    if len(sortie) < max(500, avant * .8):
        raise SystemExit(f"Seulement {len(sortie)} itinéraires contre {avant} : lecture douteuse, rien n'est changé.")
    dossier = SITE / "rando"
    dossier.mkdir(exist_ok=True)
    for f in dossier.glob("*.json"):
        if int(f.stem) not in fichiers:
            f.unlink()
    for i, lignes in fichiers.items():
        (dossier / f"{i}.json").write_text(json.dumps(lignes, separators=(",", ":")))
    sortie.sort(key=lambda r: r["id"])
    ancien.write_text(json.dumps({"lu": date.today().isoformat(), "routes": sortie}, ensure_ascii=False, separators=(",", ":")))
    print(len(sortie), "itinéraires enregistrés")


if __name__ == "__main__":
    sys.exit(main())
