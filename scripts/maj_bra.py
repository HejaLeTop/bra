"""Télécharge les BRA de Météo-France, et écrit site/data.json.

La note est calculée dans la page (site/index.html), selon le barème de chaque visiteur.

Usage : python3 scripts/maj_bra.py            mise à jour
        python3 scripts/maj_bra.py --veille   surveille les parutions (utilisé par GitHub)
        python3 scripts/maj_bra.py --liens    contrôle des liens des stations
Sources, par ordre de priorité (la suivante sert si la précédente est en panne) :
  1. API de Météo-France, si la variable d'environnement METEOFRANCE_API_KEY existe ;
  2. bulletins de Météo-France relayés par Camptocamp.org, sans clé ;
  3. archive de data.gouv.fr, sans clé mais publiée trop tard pour la veille au soir.
Aucune bibliothèque à installer.
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SITE = Path(__file__).resolve().parent.parent / "site"
API = "https://public-api.meteofrance.fr/public/DPBRA/v1/massif/BRA?id-massif={}&format={}"
# Camptocamp prépare de nouvelles adresses : on essaie l'actuelle, puis la future (bulletin, PDF)
CAMPTOCAMP = [
    ("https://api.camptocamp.org/avalanche-bulletins/regions/FR-{:02d}/latest?lang=fr",
     "https://api.camptocamp.org/avalanche-bulletins/regions/FR-{:02d}/latest/pdf"),
    ("https://api.camptocamp.org/avalanche/bulletins?region=FR-{:02d}&date=latest&lang=fr",
     "https://api.camptocamp.org/avalanche/bulletins/FR-{:02d}/pdf"),
]
# PDF officiels en libre accès : .../AAAA/MM/JJ/pdf/Nom_du_massif_AAAAMMJJHHMMSS.pdf
ARCHIVE = "https://files.data.gouv.fr/meteofrance/data/BULLETIN/BRA/"
PDF = ARCHIVE + "{}/pdf/{}_{}.pdf"
CHAINES = {
    "an": {1: "Chablais", 2: "Aravis", 3: "Mont-Blanc", 4: "Bauges", 5: "Beaufortain", 6: "Haute-Tarentaise",
           7: "Chartreuse", 8: "Belledonne", 9: "Maurienne", 10: "Vanoise", 11: "Haute-Maurienne",
           12: "Grandes-Rousses", 14: "Vercors", 15: "Oisans"},
    "as": {13: "Thabor", 16: "Pelvoux", 17: "Queyras", 18: "Dévoluy", 19: "Champsaur", 20: "Embrunais-Parpaillon",
           21: "Ubaye", 22: "Haut-Var Haut-Verdon", 23: "Mercantour"},
}
MASSIFS = {code: nom for chaine in CHAINES.values() for code, nom in chaine.items()}
CHAINE = {code: cle for cle, chaine in CHAINES.items() for code in chaine}

# Codes « temps sensible » du BRA : 1 = grand beau, 0 = jour blanc. Code inconnu = ignoré.
CIEL = {0: 1, 1: 1, 2: .7, 3: .4, 4: .3, 6: .8, 7: .8, 32: 0, 38: 0, 51: .2, 53: 0, 58: .1, 59: 0,
        61: .2, 63: 0, 70: .3, 71: .5, 77: .2, 80: .2, 81: .2, 85: .1, 90: 0, 99: 0}
# Libellés déduits des textes : Météo-France publie les codes sans leur nom.
SITUATIONS = {"1": "Neige fraîche", "2": "Neige soufflée", "3": "Couche fragile persistante",
              "4": "Neige humide", "5": "Avalanche de glissement", "6": "Enneigement insuffisant"}
ORIENTATIONS = {"N": "N", "NE": "NE", "E": "E", "SE": "SE", "S": "S", "SW": "SO", "W": "O", "NW": "NO"}


class HorsSaison(Exception):
    """Aucun bulletin publié pour ce massif."""


class CleRefusee(Exception):
    """Clé absente, expirée ou sans abonnement à l'API BRA."""


class SourceEnPanne(Exception):
    """Les premiers massifs échouent tous : inutile d'insister."""


def nombre(el, nom):
    """Attribut numérique, ou None s'il est vide, absent ou égal à -1 (non renseigné)."""
    try:
        v = float(el.get(nom))
    except (TypeError, ValueError, AttributeError):
        return None
    return None if v < 0 or (nom.startswith("FF") and v > 300) else v


def texte(racine, chemin):
    return (racine.findtext(chemin) or "").strip()


def extremum(f, valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return f(valeurs) if valeurs else None


def lire_neige(racine, jour):
    """Neige tombée par fenêtre de 24 h, sous la forme {jour: [mini, maxi]}.

    La fenêtre du jour J va ici de J à 7 h jusqu'au lendemain 7 h. Le BRA écrit une autre date :
    le bloc historique (BSH) date chaque fenêtre par sa fin. Le bloc principal la datait par son
    début jusqu'au printemps 2026, et par sa fin depuis : il va alors un jour plus loin que le
    jour de validité, ce qui permet de reconnaître le format.
    """
    def dates(chemin):
        return [(date.fromisoformat(n.get("DATE")[:10]), n) for n in racine.findall(chemin) if n.get("DATE")]
    historique, principal = dates("BSH/NEIGEFRAICHE/NEIGE24H"), dates("NEIGEFRAICHE/NEIGE24H")
    datee_par_la_fin = any(j > jour for j, _ in principal)
    par_jour = {}
    for bloc, decalage in ((historique, 1), (principal, 1 if datee_par_la_fin else 0)):
        for j, n in bloc:
            v = [x for x in (nombre(n, "SS24Min"), nombre(n, "SS24Max")) if x is not None]
            if v:
                par_jour[j - timedelta(days=decalage)] = [min(v), max(v)]
    return par_jour


def texte_risque(r):
    r1, r2, alt = r.get("RISQUE1") or "", r.get("RISQUE2") or "", r.get("ALTITUDE") or ""

    def un(valeur, evolution):
        return f"{valeur} puis {evolution}" if evolution else valeur
    a, b = un(r1, r.get("EVOLURISQUE1")), un(r2, r.get("EVOLURISQUE2"))
    if not r2:
        return f"{a} à toutes les altitudes" if r1 else "Non renseigné"
    if alt:
        return f"{b} au-dessus de {alt} m, {a} en dessous"
    noms = {"E": "à l'est", "O": "à l'ouest", "N": "au nord", "S": "au sud"}
    return f"{a} {noms.get(r.get('LOC1'), '')}, {b} {noms.get(r.get('LOC2'), '')}".replace(" ,", ",").strip()


def analyser(xml, code):
    racine = xml if isinstance(xml, ET.Element) else ET.fromstring(xml)
    if racine.tag == "message":
        raise HorsSaison((racine.text or "").strip())
    if racine.get("ID") != str(code):
        raise ValueError(f"bulletin du massif {racine.get('ID')} reçu au lieu de {code}")
    jour = date.fromisoformat(racine.get("DATEVALIDITE")[:10])
    veille = (jour - timedelta(days=1)).isoformat()
    r = racine.find("CARTOUCHERISQUE/RISQUE")
    pente = racine.find("CARTOUCHERISQUE/PENTE")
    maxi = nombre(r, "RISQUEMAXI")
    j2 = nombre(r, "RISQUEMAXIJ2")

    prevu = racine.findall("METEO/ECHEANCE")
    journee = [e for e in prevu if (e.get("DATE") or "")[:10] == jour.isoformat()
               and "06" <= e.get("DATE")[11:13] <= "18"]
    passe = [e for e in racine.findall("BSH/METEO/ECHEANCE") if (e.get("DATE") or "")[:10] == veille]
    vent = extremum(max, [nombre(e, "FF1") for e in passe + journee])
    iso = extremum(max, [nombre(e, "ISO0") for e in journee])
    ciel = [CIEL.get(nombre(e, "TEMPSSENSIBLE")) for e in journee if "08" <= e.get("DATE")[11:13] or len(journee) < 3]
    ciel = [c for c in ciel if c is not None]
    neige = lire_neige(racine, jour)
    moyenne = {j: sum(v) / 2 for j, v in neige.items()}
    trois = [moyenne.get(jour - timedelta(days=i)) for i in (1, 2, 3)]
    n72 = None if None in trois else round(sum(trois))
    n24 = None if trois[0] is None else round(trois[0])
    niveaux = [(nombre(n, "ALTI"), nombre(n, "N")) for n in racine.findall("ENNEIGEMENT/NIVEAU")]
    niveaux = [n for n in niveaux if None not in n]
    haut = extremum(max, [nombre(e, "FF2") for e in passe + journee])

    def creneau(heure):
        """[code du ciel, vent] : l'échéance de 12 h décrit le matin, celle de 18 h l'après-midi."""
        e = next((e for e in journee if e.get("DATE")[11:13] == heure), None)
        return None if e is None else [nombre(e, "TEMPSSENSIBLE"), nombre(e, "FF1")]
    base = sorted(niveaux)[len(niveaux) // 2] if niveaux else (None, None)

    sat = racine.find("STABILITE/SitAvalTyp")
    sat = [] if sat is None else [SITUATIONS[s] for s in (sat.get("SAT1"), sat.get("SAT2")) if s in SITUATIONS]
    meteo = racine.find("METEO")
    return {
        "code": code, "nom": MASSIFS[code], "chaine": CHAINE[code], "jour": jour.isoformat(),
        "parution": racine.get("DATEDIFFUSION") or racine.get("DATEBULLETIN") or "",
        "risque": int(maxi) if maxi and 1 <= maxi <= 5 else None,
        "risque_texte": texte_risque(r),
        "risque_j2": int(j2) if j2 and 1 <= j2 <= 5 else None,
        "j2_texte": texte(racine, "CARTOUCHERISQUE/CommentaireRisqueJ2"),
        "eviter": [f for c, f in ORIENTATIONS.items() if (pente.get(c) or "").lower() == "true"] if pente is not None else [],
        "tranches": [r.get("RISQUE1") or "", r.get("RISQUE2") or "", r.get("ALTITUDE") or "", r.get("LOC1") or ""] if r is not None else [],
        "situations": sat,
        "neige24": n24, "neige72": n72,
        "neige": [[j.isoformat(), *neige[j]] for j in sorted(neige) if j <= jour][-8:],
        "neige_alti": nombre(racine.find("NEIGEFRAICHE"), "ALTITUDESS"),
        "vent_jour": extremum(max, [nombre(e, "FF1") for e in journee]),
        "vent_hier": extremum(max, [nombre(e, "FF1") for e in passe]),
        "vent": vent, "vent_veille": bool(passe), "iso": iso, "ciel": round(sum(ciel) / len(ciel), 2) if ciel else None,
        "vent_haut": haut, "vent_haut_alti": nombre(meteo, "ALTITUDEVENT2"),
        "vent_alti": nombre(meteo, "ALTITUDEVENT1"),
        "base": base[1], "base_alti": base[0], "pdf": racine.get("PDF"),
        "pdf_attendu": None if racine.get("PDF") else adresse_pdf(racine),
        "matin": creneau("12"), "aprem": creneau("18"),
        "resume": texte(racine, "CARTOUCHERISQUE/RESUME") or "\n".join(
            t for t in (texte(racine, "CARTOUCHERISQUE/NATUREL"), texte(racine, "CARTOUCHERISQUE/ACCIDENTEL")) if t),
        "stabilite": texte(racine, "STABILITE/TEXTE"), "qualite": texte(racine, "QUALITE/TEXTE"),
        "meteo": texte(racine, "METEO/COMMENTAIRE"),
    }


def adresse_pdf(racine):
    """Adresse du PDF officiel, déduite du nom du massif et de l'heure de diffusion."""
    diffusion, bulletin = racine.get("DATEDIFFUSION") or "", racine.get("DATEBULLETIN") or ""
    heure = "".join(c for c in diffusion[:19] if c.isdigit())
    if len(heure) != 14 or not racine.get("MASSIF"):
        return None
    return PDF.format(bulletin[:10].replace("-", "/"), urllib.parse.quote(racine.get("MASSIF")), heure)


def pdf_en_ligne(url):
    """Vrai si le PDF est déjà publié. Sinon la page affiche le texte du bulletin en attendant."""
    try:
        req = urllib.request.Request(url, headers={"Range": "bytes=0-7", "User-Agent": "classement-bra"})
        with urllib.request.urlopen(req, timeout=15) as rep:
            return rep.read(4) == b"%PDF"
    except (OSError, ValueError):
        return False


def telecharger(code, cle, forme="xml"):
    requete = urllib.request.Request(API.format(code, forme), headers={"apikey": cle, "accept": "*/*"})
    for essai in range(3):
        try:
            with urllib.request.urlopen(requete, timeout=20) as rep:
                return rep.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise CleRefusee(f"Météo-France refuse la clé (erreur {e.code}) : clé expirée ou API BRA non souscrite.") from None
            if e.code == 404:
                raise HorsSaison("aucun bulletin") from None
            erreur = e
        except OSError as e:
            erreur = e
        time.sleep(3 * (essai + 1))
    raise erreur


def copier_pdf(code, cle):
    try:
        time.sleep(1.4)
        contenu = telecharger(code, cle, "pdf")
    except (HorsSaison, CleRefusee, OSError) as e:
        print(f"::warning::PDF de {MASSIFS[code]} indisponible : {e}")
        return False
    if not contenu.startswith(b"%PDF"):
        return False
    (SITE / "pdf").mkdir(exist_ok=True)
    (SITE / "pdf" / f"{code}.pdf").write_bytes(contenu)
    return True


def cle_nom(nom):
    """« Haute-Tarentaise », « HAUTE TARENTAISE » et « Haute%20Tarentaise » donnent la même clé."""
    nom = unicodedata.normalize("NFKD", urllib.parse.unquote(nom)).encode("ascii", "ignore").decode()
    return re.sub("[^a-z]", "", nom.lower()).replace("embrunnais", "embrunais")


def identite():
    """Se présenter clairement auprès des services interrogés."""
    depot = os.environ.get("GITHUB_REPOSITORY")
    return "classement-bra" + (f" (+https://github.com/{depot})" if depot else "")


def ouvrir(url):
    requete = urllib.request.Request(url, headers={"User-Agent": identite()})
    with urllib.request.urlopen(requete, timeout=30) as rep:
        return rep.read()


def index_archive(aujourdhui=None, lire=ouvrir, jours=2):
    """Dernier fichier publié par massif, parmi ceux d'hier et d'aujourd'hui : {code: (heure, adresse)}."""
    aujourdhui = aujourdhui or datetime.now(ZoneInfo("Europe/Paris")).date()
    codes = {cle_nom(nom): code for code, nom in MASSIFS.items()}
    index = {}
    for jour in (aujourdhui - timedelta(days=i) for i in range(jours - 1, -1, -1)):
        dossier = f"{ARCHIVE}{jour:%Y/%m/%d}/xml/"
        try:
            page = lire(dossier).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:  # aucun bulletin publié ce jour-là
                continue
            raise
        for fichier in set(re.findall(r'href="(?:[^"]*/)?([^"/]+\.xml)"', page, re.I)):
            trouve = re.fullmatch(r"(.+?)_?(\d{14})\.xml", fichier, re.I)
            code = codes.get(cle_nom(trouve[1])) if trouve else None
            if code and trouve[2] > index.get(code, ("",))[0]:
                index[code] = (trouve[2], dossier + fichier)
    return index


def caaml_vers_bra(b, code, pdf=None):
    """Remet un bulletin Camptocamp (format CAAML v6) dans la structure XML du BRA d'origine."""
    danger = {"low": "1", "moderate": "2", "considerable": "3", "high": "4", "very_high": "5"}
    situations = {"new_snow": "1", "wind_slab": "2", "persistent_weak_layers": "3", "wet_snow": "4",
                  "gliding_snow": "5", "no_distinct_avalanche_problem": "6"}
    mf = b["customData"]["MeteoFrance"]

    def attributs(**valeurs):
        return {k: str(v) for k, v in valeurs.items() if v is not None}

    def ajouter(parent, balise, contenu=None, **valeurs):
        el = ET.SubElement(parent, balise, attributs(**valeurs))
        el.text = contenu
        return el

    def neige(parent, bloc):
        if bloc:
            el = ajouter(parent, "NEIGEFRAICHE", ALTITUDESS=bloc.get("elevation"))
            for d in bloc.get("days") or []:
                ajouter(el, "NEIGE24H", DATE=d.get("date"), SS24Min=d.get("min"), SS24Max=d.get("max"))

    racine = ET.Element("BULLETINS_NEIGE_AVALANCHE", attributs(
        ID=int(b["regions"][0]["regionID"].split("-")[1]), MASSIF=b["regions"][0].get("name"),
        DATEBULLETIN=b["validTime"]["startTime"], DATEVALIDITE=b["validTime"]["endTime"],
        DATEDIFFUSION=b.get("publicationTime"), PDF=pdf or CAMPTOCAMP[0][1].format(code)))

    cartouche = ajouter(racine, "CARTOUCHERISQUE")
    tendance = (b.get("tendency") or [{}])[0]
    risque = {"RISQUEMAXI": danger.get(mf.get("maxDangerRating")),
              "RISQUEMAXIJ2": danger.get(((tendance.get("customData") or {}).get("MeteoFrance") or {}).get("maxDangerRating")),
              "ALTITUDE": mf.get("elevationThreshold")}
    niveaux = b.get("dangerRatings") or []
    debut = [n for n in niveaux if n.get("validTimePeriod") != "later"]
    fin = [n for n in niveaux if n.get("validTimePeriod") == "later"]
    for i, n in enumerate(debut[:2], 1):
        limite = n.get("elevation") or {}
        risque[f"RISQUE{i}"] = danger.get(n.get("mainValue"))
        risque[f"LOC{i}"] = limite.get("upperBound") or limite.get("lowerBound")
        if len(fin) == len(debut) and fin[i - 1].get("mainValue") != n.get("mainValue"):
            risque[f"EVOLURISQUE{i}"] = danger.get(fin[i - 1].get("mainValue"))
    ajouter(cartouche, "RISQUE", **risque)
    ajouter(cartouche, "PENTE", **{o: "true" for o in (mf.get("avalancheProneLocation") or {}).get("aspects") or []})
    ajouter(cartouche, "NATUREL", mf.get("naturalAvalanches") and "Départs spontanés : " + mf["naturalAvalanches"])
    ajouter(cartouche, "ACCIDENTEL", mf.get("triggeredAvalanches") and "Déclenchements skieurs : " + mf["triggeredAvalanches"])
    ajouter(cartouche, "CommentaireRisqueJ2", tendance.get("comment"))

    stabilite = ajouter(racine, "STABILITE")
    activite = b.get("avalancheActivity") or {}
    ajouter(stabilite, "TEXTE", "\n".join(t for t in (activite.get("highlights"), activite.get("comment")) if t))
    codes = [situations.get(p.get("problemType")) for p in b.get("avalancheProblems") or []] + [None, None]
    ajouter(stabilite, "SitAvalTyp", SAT1=codes[0], SAT2=codes[1])
    ajouter(ajouter(racine, "QUALITE"), "TEXTE", (b.get("snowpackStructure") or {}).get("comment"))

    temps = mf.get("weather") or {}
    altitudes = (temps.get("windElevations") or []) + [None, None]
    meteo = ajouter(racine, "METEO", ALTITUDEVENT1=altitudes[0], ALTITUDEVENT2=altitudes[1])
    ajouter(meteo, "COMMENTAIRE", (b.get("weatherForecast") or {}).get("comment"))
    for p in temps.get("forecasts") or []:
        vents = (p.get("wind") or []) + [{}, {}]
        ajouter(meteo, "ECHEANCE", DATE=p.get("time"), FF1=vents[0].get("speed"), FF2=vents[1].get("speed"),
                ISO0=p.get("freezingLevel"), TEMPSSENSIBLE=p.get("weatherCode"))
    enneigement = ajouter(racine, "ENNEIGEMENT")
    for n in (mf.get("snowCover") or {}).get("levels") or []:
        ajouter(enneigement, "NIVEAU", ALTI=n.get("elevation"), N=n.get("north"), S=n.get("south"))
    neige(racine, mf.get("newSnow"))
    neige(ajouter(racine, "BSH"), (mf.get("history") or {}).get("newSnow"))
    return racine


def lecteur_camptocamp(anciens, maintenant=None):
    paris = maintenant or datetime.now(ZoneInfo("Europe/Paris"))
    aujourdhui = paris.date().isoformat()
    adresses = list(CAMPTOCAMP)

    def lire(code):
        ancien = anciens.get(code)
        if ancien and (ancien["jour"] > aujourdhui or ancien["jour"] == aujourdhui and 9 <= paris.hour < 15):
            return None  # rien de nouveau à attendre : on ne sollicite pas leur serveur
        time.sleep(1)
        for i, (adresse, pdf) in enumerate(list(adresses)):
            try:
                bulletins = json.loads(ouvrir(adresse.format(code)))["bulletins"]
            except urllib.error.HTTPError as e:
                if e.code in (400, 404, 410) and i < len(adresses) - 1:
                    continue
                raise
            if i:
                adresses.reverse()  # la nouvelle adresse répond : on commence par elle ensuite
            if not bulletins:
                raise HorsSaison("aucun bulletin en cours")
            return caaml_vers_bra(bulletins[0], code, pdf.format(code))
    return lire


def lecteur_archive(anciens):
    index = index_archive()
    print(f"Archive data.gouv.fr : {len(index)} massifs trouvés sur {len(MASSIFS)}.")
    if not index:
        raise ValueError("aucun bulletin trouvé pour hier ni aujourd'hui")

    def lire(code):
        if code not in index:
            raise HorsSaison("aucun fichier hier ni aujourd'hui")
        heure, adresse = index[code]
        ancien = anciens.get(code)
        if ancien and "".join(c for c in ancien["parution"][:19] if c.isdigit()) == heure:
            return None  # déjà connu, inutile de le télécharger de nouveau
        time.sleep(.5)
        return ouvrir(adresse)
    return lire


def mettre_a_jour(anciens, lire, verifier_pdf=pdf_en_ligne):
    """Relit chaque massif ; garde l'ancien bulletin si le nouveau est indisponible."""
    resultat, erreurs, reussis = {}, [], 0
    for code, nom in MASSIFS.items():
        ancien = anciens.get(code)
        try:
            xml = lire(code)
            neuf = dict(ancien) if xml is None else analyser(xml, code)
            if ancien and neuf["jour"] < ancien["jour"]:
                neuf = ancien
            attendu = neuf.get("pdf_attendu")
            if ancien and attendu and ancien.get("pdf") == attendu:
                neuf["pdf"] = attendu
            elif attendu and not neuf["pdf"] and verifier_pdf(attendu):
                neuf["pdf"] = attendu
            resultat[code] = neuf
            reussis += 1
        except CleRefusee:
            raise
        except HorsSaison as e:
            print(f"{nom} : hors saison ({e})")
            if ancien:
                resultat[code] = ancien
        except Exception as e:  # un massif en panne ne doit pas bloquer les autres
            erreurs.append(nom)
            if len(erreurs) == 4 and reussis == 0:
                raise SourceEnPanne(f"{type(e).__name__} {e}") from None
            print(f"::warning::{nom} : {type(e).__name__} {e}")
            if ancien:
                resultat[code] = ancien
    return resultat, erreurs


def completer_histo(histo, massifs, lire=ouvrir):
    """Les 7 derniers jours : {massif: {jour: [risque, hauteur de neige, vent du jour, vent de la veille,
    isotherme 0 °C le plus haut du jour]}}.

    Les vents et l'isotherme servent à dire si la neige est tombée avec du vent, et si elle s'est abîmée depuis.

    Le bulletin en cours s'ajoute à chaque passage. Les jours manquants sont relus dans l'archive
    de data.gouv.fr, publiée avec du retard : un jour encore absent sera cherché la fois suivante."""
    fin = max(m["jour"] for m in massifs)
    debut = (date.fromisoformat(fin) - timedelta(days=7)).isoformat()
    ligne = lambda m: [m["risque"], m["base"], m.get("vent_jour"), m.get("vent_hier"), m.get("iso")]
    neuf = {str(m["code"]): dict(histo.get(str(m["code"]), {})) for m in massifs}
    for m in massifs:
        neuf[str(m["code"])][m["jour"]] = ligne(m)
    for i in range(7, 0, -1):
        jour = date.fromisoformat(fin) - timedelta(days=i)
        manquants = [m["code"] for m in massifs if len(neuf[str(m["code"])].get(jour.isoformat(), [])) < 5]
        if not manquants or lire is None:
            continue
        try:
            index = index_archive(jour - timedelta(days=1), lire, 1)
        except (OSError, ValueError) as e:
            print(f"Archive du {jour} indisponible : {e}")
            break
        for code in manquants:
            if code in index:
                try:
                    time.sleep(.3)
                    b = analyser(lire(index[code][1]), code)
                    neuf[str(code)][b["jour"]] = ligne(b)
                except (HorsSaison, OSError, ValueError, ET.ParseError, AttributeError, TypeError) as e:
                    print(f"Archive du {jour}, {MASSIFS[code]} : {e}")
        print(f"Historique du {jour} : {len(manquants)} bulletins demandés, {len(index)} trouvés.")
    return {c: {j: v for j, v in sorted(d.items()) if debut <= j <= fin} for c, d in neuf.items()}


def garder_veille(avant, apres, aujourdhui):
    """Bulletins valables aujourd'hui et déjà remplacés par celui de demain. La page s'en sert
    tant que la moitié des bulletins de demain n'est pas parue. Vide le reste du temps."""
    if min(m["jour"] for m in apres) > aujourdhui:
        return []
    anciens = {m["code"]: m for m in avant.get("veille", []) + avant["massifs"] if m["jour"] == aujourdhui}
    return [anciens[m["code"]] | {"pdf": None} for m in apres if m["jour"] > aujourdhui and m["code"] in anciens]


def controler_liens():
    casses = []
    for s in json.loads((SITE / "stations.json").read_text("utf-8")):
        if not s["lien"]:
            continue
        try:
            req = urllib.request.Request(s["lien"], headers={"User-Agent": "Mozilla/5.0"})
            urllib.request.urlopen(req, timeout=8).close()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                casses.append(f"{s['nom']} : {s['lien']} ({e.code})")
        except (OSError, ValueError) as e:
            print(f"Sans réponse, à revoir si cela dure : {s['nom']} {s['lien']} ({e})")
    print("\n".join(casses) or "Tous les liens répondent.")
    return 1 if casses else 0


def sortie(nom):
    """Transmet « nom=oui » aux étapes suivantes de GitHub Actions."""
    if chemin := os.environ.get("GITHUB_OUTPUT"):
        with open(chemin, "a", encoding="utf-8") as f:
            f.write(f"{nom}=oui\n")


def heure_paris():
    return datetime.now(ZoneInfo("Europe/Paris"))


def complet():
    """Vrai quand tous les massifs ont leur bulletin du lendemain."""
    massifs = json.loads((SITE / "data.json").read_text("utf-8"))["massifs"]
    return len(massifs) == len(MASSIFS) and min(m["jour"] for m in massifs) > heure_paris().date().isoformat()


def site_modifie():
    """Vrai si le site a changé dans le dépôt pendant la surveillance : on récupère cette version pour la publier."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return False

    def git(*args):
        return subprocess.run(["git", *args], check=True, timeout=60, capture_output=True, text=True).stdout.strip()
    try:
        git("fetch", "-q", "origin", "main")
        if git("rev-parse", "HEAD") == git("rev-parse", "FETCH_HEAD"):
            return False
        git("merge", "--ff-only", "-q", "FETCH_HEAD")
        return True
    except (OSError, subprocess.SubprocessError) as e:
        print(f"::warning::Version du dépôt non vérifiée : {e}")
        return False


def veiller():
    """Attend les parutions de l'après-midi. S'arrête dès qu'il y a du nouveau, pour le mettre en ligne,
    puis demande à GitHub un nouveau passage (« suite ») tant qu'il manque des bulletins."""
    demande = os.environ.get("GITHUB_EVENT_NAME") == "push" or (
        os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and os.environ.get("SUITE") != "true")
    en_cours = lambda: 12 * 60 <= (h := heure_paris()).hour * 60 + h.minute < 21 * 60 + 30
    depart = time.monotonic()
    while True:
        paris = heure_paris()
        attente = (15 * 60 + 35 - paris.hour * 60 - paris.minute) * 60
        if en_cours() and not demande and attente > 0:
            print(f"Première parution attendue vers 15 h 45 : pause de {attente // 60} min.")
            fin = time.monotonic() + attente
            while not demande and (reste := fin - time.monotonic()) > 0:
                time.sleep(min(300, reste))
                demande = site_modifie()
        demande = demande or site_modifie()
        code, change = mise_a_jour(demande)
        if demande or change or complet() or not en_cours() or time.monotonic() - depart > 4 * 3600:
            break
        time.sleep(300)
    if en_cours() and not complet():
        print("Il manque des bulletins : un nouveau passage prend le relais.")
        sortie("suite")
        return 0  # une panne passagère ne doit pas couper la surveillance
    return code


def main():
    if "--liens" in sys.argv:
        return controler_liens()
    if "--veille" in sys.argv:
        return veiller()
    return mise_a_jour(True)[0]


def mise_a_jour(forcer=False):
    """Un passage complet. Renvoie (code d'erreur, du nouveau ?). « forcer » republie même sans nouveauté."""
    cle = os.environ.get("METEOFRANCE_API_KEY", "").strip()
    fichier = SITE / "data.json"
    avant = json.loads(fichier.read_text("utf-8")) if fichier.exists() else {"massifs": []}
    anciens = {m["code"]: m for m in avant["massifs"]}

    def lire_api(code):
        time.sleep(1.4)  # l'API accepte 50 demandes par minute
        racine = ET.fromstring(telecharger(code, cle))
        heure = "".join(c for c in (racine.get("DATEDIFFUSION") or "")[:19] if c.isdigit())
        racine.set("PDF", f"pdf/{code}.pdf?{heure}")
        return racine

    sources = [("Camptocamp", lambda: lecteur_camptocamp(anciens)), ("Archive", lambda: lecteur_archive(anciens))]
    if cle:
        sources.insert(0, ("Météo-France", lambda: lire_api))
    for source, preparer in sources:
        try:
            apres, erreurs = mettre_a_jour(anciens, preparer())
            print(f"Source utilisée : {source}. Massifs lus : {len(apres)}, en erreur : {len(erreurs)}.")
            break
        except (CleRefusee, SourceEnPanne, OSError, ValueError) as e:
            print(f"::warning::{source} indisponible : {e}")
    else:
        print("::error::Aucune source de bulletins ne répond.")
        return 1, False
    massifs = list(apres.values())
    if source == "Météo-France":
        # Les PDF sont copiés dans la page à chaque mise en ligne : les visiteurs n'ont pas besoin de clé
        if massifs != avant["massifs"] or forcer:
            massifs = [m | {"pdf": m["pdf"] if copier_pdf(m["code"], cle) else None} for m in massifs]
    else:
        massifs = [m | {"pdf": CAMPTOCAMP[0][1].format(m["code"])} if (m["pdf"] or "").startswith("pdf/") else m
                   for m in massifs]
    veille = garder_veille(avant, massifs, heure_paris().date().isoformat())
    histo = completer_histo(avant.get("histo", {}), massifs, ouvrir if forcer else None)
    change = massifs != avant["massifs"] or histo != avant.get("histo") or (bool(veille) and veille != avant.get("veille"))
    if change:
        fichier.write_text(json.dumps({"source": source, "massifs": massifs, "veille": veille, "histo": histo},
                                      ensure_ascii=False, indent=1), "utf-8")
        sortie("change")
    if change or forcer:
        sortie("publier")
    print("Page à mettre à jour." if change else "Aucun changement.")
    return 0, change


if __name__ == "__main__":
    sys.exit(main())
