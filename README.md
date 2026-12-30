# Classement hors-piste BRA

Page web qui classe les massifs à partir des bulletins d'avalanche (BRA) de Météo-France : Alpes du Nord et Alpes du Sud. Aucune IA et aucun serveur à louer.

La note est une formule personnelle. Elle ne valide jamais une pente : lire le bulletin complet et évaluer le terrain sur place.

## Mise en place

1. **Dépôt GitHub** : nouveau dépôt **public** nommé `bra`, avec `main` comme branche principale.
2. **Page** : Settings > Pages > Build and deployment > Source : **GitHub Actions**.
3. **Fichiers** : déposer `README.md`, `scripts` et `site` à la racine (Add file > Upload files).
4. **Automatisme** : Add file > Create new file, nommer le fichier `.github/workflows/bulletins.yml`, y coller le contenu de `bulletins.yml`, puis valider. La première mise à jour démarre aussitôt.
5. **Contrôle** : onglet Actions, la ligne doit passer au vert. La page est à l'adresse `https://PSEUDO.github.io/bra/`.

Aucune clé n'est nécessaire : les bulletins de Météo-France sont lus par l'intermédiaire de Camptocamp.org, une association. Leur service peut changer : les prévenir de cet usage et garder la mention en bas de page.

### Facultatif : la clé Météo-France

Créer une clé sur https://portail-api.meteofrance.fr (API « Données Publiques BRA », type **API Key**), puis l'ajouter dans Settings > Secrets and variables > Actions sous le nom `METEOFRANCE_API_KEY`. Le script l'utilise alors en priorité et ne sollicite plus Camptocamp, sauf en secours.

## Modifier

- **Note** : niveaux de départ dans `L` (0 ignoré à 3 beaucoup), poids de chaque niveau dans `PTS`, seuils dans `val`, dans `site/index.html`. Chaque visiteur peut régler le sien ; tout revient au réglage de départ à la visite suivante.
- **Stations** : `site/stations.json`. Pour chaque station : massif, altitudes du domaine (`bas`, `haut`), position GPS (`lat`, `lon`), lien. Facultatif : `"webcam"` et `"plan"`, des adresses qui font apparaître les boutons Webcams et Plan des pistes. `"webcams": true` signale que `lien` mène déjà aux webcams.
- **Ouverture et neige du jour** : flux public de SkiRadar, lu en direct par le navigateur du visiteur. Garder la mention et le lien vers skiradar.fr. Les dates de saison sont dans `stations.json` (`saison`), à refaire chaque automne.
- **Cartes des massifs** : relief ombré de l'IGN, chargé par le navigateur du visiteur. S'il ne répond pas, la carte reste lisible sans relief.
- **Hors connexion** : `site/sw.js` garde une copie du site, des derniers bulletins et des PDF déjà ouverts. Le réseau passe toujours en premier.
- **Bulletins du jour gardés** : `veille` dans `data.json`. La page bascule sur demain quand la moitié des bulletins est parue, chaîne par chaîne.
- **Évolution sur 7 jours** : `histo` dans `data.json` (risque, neige au sol, vent du jour, vent de la veille, isotherme 0 °C). Les jours manquants sont relus dans l'archive de data.gouv.fr à chaque dépôt ou lancement manuel.
- **Page laissée ouverte** : au retour sur la page, les données sont relues et la date est recalculée.
- **Dépôt pendant la surveillance** : le script voit la nouvelle version sous 5 minutes et la met en ligne.
- **Page station** : météo d'Open-Meteo, gratuite tant que le site n'a ni publicité ni abonnement. Fonds de carte de l'IGN, pistes d'OpenSnowMap : garder les mentions affichées sur la carte. `leaflet.js` et `leaflet.css` (Leaflet 1.9.4, licence BSD) affichent la carte.
- **Neige fraîche dans la note** : `tombee` cherche la dernière grosse chute dans les 7 derniers jours du BRA (`PETIT` 5 cm par jour, `GROSSE` 20 cm au total) quantité sans plafond (`quantite` : 30 cm = la moitié des points, 60 = les trois quarts) ; `FRA` la fait baisser après le 3e jour, et `usure` selon le vent (30 à 60 km/h) et l'isotherme 0 °C (2 000 à 3 000 m) depuis la chute. Seuils personnels, sans norme : les comparer aux phrases des BRA. Critère de plaisir, jamais de sécurité. Les boutons 24 h à 7 jours de l'accueil ne changent que l'affichage de la neige tombée, plus la note.
- **Avant 16 h** : les BRA du lendemain ne sont pas parus. L'accueil ouvre alors sur « À venir » avec la neige annoncée par le BRA en cours, jusqu'au lendemain 7 h, et la tendance du risque (`risque_j2`). Le classement suit alors la seule neige annoncée (`sco`), sans note ni priorités, et écarte un massif si le risque du jour ou sa tendance atteint 4. Après parution, il ouvre sur la neige tombée.
- **Neige des 3 jours** : le BRA mesure par tranches de 24 h, de 7 h à 7 h. Pour une sortie le jeudi, le site additionne lundi, mardi et mercredi, soit la neige tombée jusqu'au jeudi 7 h.
- **Horaires** : lignes `cron` de `.github/workflows/bulletins.yml`, en heure UTC. GitHub peut les retarder ou en sauter : un seul départ entre midi et 21 h 30 suffit, le script surveille ensuite les parutions toutes les 5 minutes jusqu'au dernier bulletin.
- **Style 1979** : seul design du site. Tout est dans le bloc `[data-style="1979"]` de la page. Dessins originaux : ne pas y mettre d'image, de musique ni de portrait du film. Ne jamais y changer les couleurs de risque ni les consignes de sécurité.
- **Qualité de la neige sur l'accueil** : `surface` relève des mots du BRA (soufflée, dure, croûtée, humide, légère) et `chute` donne le vent pendant les chutes, tiré de `histo`. Aucune IA : relire quelques bulletins si la rédaction de Météo-France change.
- **Ski de rando** : `scripts/maj_rando.py` relit Camptocamp (CC BY-SA 3.0 : garder la mention et les liens) le 2 de chaque mois, par `.github/workflows/rando.yml`, et écrit `site/rando.json` et un tracé par fichier dans `site/rando/`. Les niveaux se règlent dans la fonction `niveau`. Ne jamais écrire qu'un itinéraire est « sûr » ou « conseillé ».
- **Vue 3D** : `site/3d/vue.mjs`, avec MapLibre GL (licence BSD) hébergé dans le même dossier. Relief et photos de l'IGN, chargés par le navigateur du visiteur. Si l'IGN tarde, un relief mondial moins fin prend le relais.
- **Neige à venir** : `scripts/maj_neige.py` lit deux modèles (Météo-France et centre européen) sur Open-Meteo et écrit `site/neige.json`. Moyenne de 4 points par massif, à 1 800 et 2 500 m. La neige est recalculée à partir des précipitations et de la température (fonction `partager`), car celle d'Open-Meteo est trop faible en montagne. Lecture matin et après-midi par `.github/workflows/neige.yml`. Sans ce fichier, ou s'il a plus de 30 heures, le bouton « À venir » disparaît. Ces chiffres ne comptent jamais dans la note et aucun risque d'avalanche n'en est déduit.
- **Version de test** : `site/test/index.html`, à l'adresse `/bra/test/`. Elle lit les mêmes données que la page principale.

- **BRA en PDF** : ouvert à tous les visiteurs, sans compte ni clé. Avec la clé, le script copie les PDF officiels dans la page ; sinon le bouton ouvre le PDF relayé par Camptocamp.
- **Carte** : contours officiels des massifs dans `site/carte.json`.

## En cas de panne

| Message dans Actions | Solution |
|---|---|
| Aucune source de bulletins ne répond | Attendre le passage suivant ; si cela dure, ajouter une clé Météo-France |
| Météo-France refuse la clé (401 ou 403) | Générer une nouvelle clé, ou supprimer le secret |
| Échec à « Mettre la page en ligne » | Refaire l'étape 2 puis relancer |
| Plus aucun lancement automatique | Onglet Actions, « Run workflow » pour un passage immédiat. En novembre, réactiver le workflow si GitHub l'a coupé pendant l'été |

## Sources

Bulletins et contours des massifs : Météo-France, Licence Ouverte 2.0. Altitudes et positions des stations : SkiRadar (skiradar.fr), relevées en décembre 2026.
