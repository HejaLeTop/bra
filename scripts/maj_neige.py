"""Neige attendue par massif : prévisions de Météo-France (4 jours) et du centre européen (7 jours), lues sur Open-Meteo.

    python3 scripts/maj_neige.py

Écrit site/neige.json. En cas d'échec, l'ancien fichier reste : la page affiche l'heure de lecture et l'ignore après 30 heures.
Pour chaque massif, moyenne de 4 points, aux altitudes de 1 800 et 2 500 m. La fourchette va du modèle le plus bas au plus haut.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

FICHIER = Path(__file__).resolve().parent.parent / "site" / "neige.json"
ALTITUDES = (1800, 2500)
MODELES = ("meteofrance_seamless", "ecmwf_ifs")
VARIABLES = ("precipitation", "temperature_2m", "wind_gusts_10m")
# [latitude, longitude] de 4 points par massif, répartis sur du terrain entre 1 500 et 2 900 m
POINTS = {
    "1": [[46.094, 6.792], [46.373, 6.756], [46.187, 6.61], [45.969, 6.683]],
    "2": [[45.889, 6.478], [45.735, 6.353], [45.914, 6.259], [46.016, 6.446]],
    "3": [[45.907, 6.88], [45.829, 6.615], [46.045, 6.913], [45.789, 6.781]],
    "4": [[45.661, 6.231], [45.635, 6.032], [45.74, 6.203], [45.609, 6.174]],
    "5": [[45.662, 6.599], [45.797, 6.626], [45.548, 6.545], [45.662, 6.761]],
    "6": [[45.547, 6.881], [45.758, 6.746], [45.335, 6.971], [45.456, 7.061]],
    "7": [[45.386, 5.871], [45.334, 5.715], [45.464, 5.923], [45.308, 5.845]],
    "8": [[45.259, 6.067], [45.103, 5.875], [45.415, 6.195], [45.166, 6.003]],
    "9": [[45.276, 6.427], [45.589, 6.368], [45.415, 6.221], [45.137, 6.604]],
    "10": [[45.4, 6.633], [45.587, 6.38], [45.32, 6.887], [45.374, 6.38]],
    "11": [[45.269, 6.902], [45.135, 6.649], [45.403, 7.154], [45.247, 7.082]],
    "12": [[45.121, 6.247], [45.137, 6.465], [45.2, 6.061], [45.058, 6.092]],
    "14": [[44.892, 5.521], [45.146, 5.641], [44.746, 5.462], [45.001, 5.581]],
    "15": [[44.95, 6.123], [44.907, 5.722], [45.077, 5.923], [45.013, 6.374]],
    "13": [[45.021, 6.577], [44.92, 6.75], [45.139, 6.491], [44.903, 6.599]],
    "16": [[44.826, 6.453], [44.644, 6.434], [45.008, 6.434], [44.904, 6.586]],
    "17": [[44.783, 6.822], [44.687, 7.054], [44.816, 6.591], [44.687, 6.657]],
    "18": [[44.664, 5.901], [44.792, 5.83], [44.642, 6.042], [44.707, 5.795]],
    "19": [[44.714, 6.298], [44.754, 6.076], [44.591, 6.243], [44.836, 6.298]],
    "20": [[44.581, 6.581], [44.581, 6.302], [44.639, 6.82], [44.465, 6.462]],
    "21": [[44.452, 6.705], [44.635, 6.928], [44.383, 6.393], [44.429, 6.928]],
    "22": [[44.179, 6.792], [44.298, 6.474], [44.061, 7.064], [44.132, 6.474]],
    "23": [[44.124, 7.308], [44.337, 6.834], [44.005, 7.663], [44.219, 7.071]],
}


def lire(lieux, modele):
    question = urllib.parse.urlencode({
        "latitude": ",".join(str(p[0]) for _, _, p in lieux), "longitude": ",".join(str(p[1]) for _, _, p in lieux),
        "elevation": ",".join(str(alt) for _, alt, _ in lieux), "hourly": ",".join(VARIABLES), "models": modele,
        "timezone": "Europe/Paris", "forecast_days": 8}, safe=",/")
    for essai in range(4):
        try:
            with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + question, timeout=60) as r:
                rep = json.load(r)
            if isinstance(rep, list) and len(rep) == len(lieux):
                return [x["hourly"] for x in rep]
        except urllib.error.HTTPError as e:
            raison = e.read().decode(errors="replace")[:200]
            print(modele, e.code, raison)
            if "Daily" in raison:
                return None  # quota du jour atteint : inutile d'insister
        except (OSError, ValueError) as e:
            print(modele, e)
        time.sleep(30 * (essai + 1))
    return None


def partager(s):
    """Neige (cm) et pluie (mm) à partir des précipitations et de la température à l'altitude choisie.

    La neige calculée par Open-Meteo est trop faible en montagne : le 30/12/2026, 3 et 6,5 cm en moyenne selon le modèle,
    contre 14 cm dans les BRA. Avec cette règle : 12 et 11 cm. Tout en neige sous 0,5 °C, tout en pluie au-dessus de 2 °C,
    et 1 cm de neige par mm d'eau (règle courante, la neige froide et légère peut faire davantage).
    """
    neige, pluie = [], []
    for eau, t in zip(s["precipitation"], s["temperature_2m"]):
        part = None if eau is None or t is None else max(0, min(1, (2 - t) / 1.5))
        neige.append(None if part is None else eau * part)
        pluie.append(None if part is None else eau * (1 - part))
    return {"snowfall": neige, "rain": pluie, "wind_gusts_10m": s["wind_gusts_10m"]}


def moyenne(series, heures):
    """Moyenne des points, pour chaque heure ; None dès qu'une valeur manque."""
    return [None if any(s[i] is None for s in series) else sum(s[i] for s in series) / len(series) for i in heures]


def somme(valeurs):
    """Total de la période, ou None s'il manque plus d'une heure sur dix."""
    v = [x for x in valeurs if x is not None]
    return sum(v) if valeurs and len(v) >= .9 * len(valeurs) else None


def bornes(totaux):
    """[bas, haut, nombre de modèles] à partir des totaux de chaque modèle."""
    v = [t for t in totaux if t is not None]
    return [round(min(v), 1), round(max(v), 1), len(v)] if v else None


def resumer(modeles, temps, debut):
    """modeles : {nom: {variable: [série par point]}} pour un massif et une altitude."""
    ici = next((i for i, t in enumerate(temps) if t >= debut), 0)
    # Météo-France s'arrête parfois un peu avant 4 jours pleins : les deux modèles sont comparés sur la même période
    fin = min(max((i for i, v in enumerate(moyenne(m["snowfall"], range(len(temps)))) if v is not None), default=0) for m in modeles.values()) + 1
    neige = {}
    for h in (24, 48, 96):
        bout = min(ici + h, fin) if fin - ici >= 72 else ici + h
        neige[str(h)] = bornes([somme(moyenne(m["snowfall"], range(ici, min(bout, len(temps))))) for m in modeles.values()])
    jours = []
    for n, jour in enumerate(sorted({t[:10] for t in temps if t >= debut})[:7]):
        heures = [i for i, t in enumerate(temps) if t[:10] == jour and i >= ici]
        s = [somme(moyenne(m["snowfall"], heures)) for m in modeles.values()]
        p = [somme(moyenne(m["rain"], heures)) for m in modeles.values()]
        if n < 4:
            r = [max(x for x in v if x is not None) for m in modeles.values() for v in m["wind_gusts_10m"]
                 for v in [[v[i] for i in heures]] if any(x is not None for x in v)]
            jours.append({"j": jour, "n": bornes(s), "p": round(max([x for x in p if x is not None] or [0]), 1),
                          "r": round(sorted(r)[len(r) // 2]) if r else None})
        else:
            s, p = [x for x in s if x is not None], [x for x in p if x is not None]
            if s:  # au-delà de 4 jours : une tendance, sans chiffre
                jours.append({"j": jour, "t": "neige" if min(s) >= 3 else "sec" if max(s) < 1 and max(p or [0]) < 1 else "incertain"})
    return {"n": neige, "j": jours}


def main():
    lieux = [(code, alt, p) for code, points in POINTS.items() for alt in ALTITUDES for p in points]
    donnees, temps = {}, None
    for modele in MODELES:
        series = []
        for i in range(0, len(lieux), 92):
            r = lire(lieux[i:i + 92], modele)
            if not r:
                print("::warning::Prévisions de neige non lues, l'ancien fichier est gardé")
                return 0
            series += r
            time.sleep(5)
        temps = temps or series[0]["time"]
        if any(s["time"] != temps for s in series):
            raise SystemExit("Heures différentes entre les modèles")
        for (code, alt, _), s in zip(lieux, series):
            m = donnees.setdefault((code, alt), {}).setdefault(modele, {"snowfall": [], "rain": [], "wind_gusts_10m": []})
            for v, serie in partager(s).items():
                m[v].append(serie)
    maintenant = datetime.now(ZoneInfo("Europe/Paris"))
    debut = (maintenant + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00")
    sortie = {}
    for (code, alt), modeles in donnees.items():
        r = resumer(modeles, temps, debut)
        if not r["n"]["96"] or not r["n"]["24"]:
            raise SystemExit(f"Prévision vide pour le massif {code}")
        sortie.setdefault(code, {})[str(alt)] = r
    FICHIER.write_text(json.dumps({"lu": maintenant.isoformat(timespec="minutes"), "massifs": sortie}, separators=(",", ":")))
    print(len(sortie), "massifs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
