# Classement hors-piste BRA

Page web qui classe les massifs à partir des bulletins d'avalanche (BRA) de Météo-France : Alpes du Nord et Alpes du Sud. Aucune IA et aucun serveur à louer.

La note est une formule personnelle. Elle ne valide jamais une pente : lire le bulletin complet et évaluer le terrain sur place.

## Mise en place

1. **Dépôt GitHub** : nouveau dépôt **public** nommé `bra`, avec `main` comme branche principale.
2. **Page** : Settings > Pages > Build and deployment > Source : **GitHub Actions**.
3. **Fichiers** : déposer `README.md`, `scripts` et `site` à la racine (Add file > Upload files).
4. **Automatisme** : Add file > Create new file, nommer le fichier `.github/workflows/maj.yml`, y coller le contenu de `maj.yml`, puis valider. La première mise à jour démarre aussitôt.
5. **Contrôle** : onglet Actions, la ligne doit passer au vert. La page est à l'adresse `https://PSEUDO.github.io/bra/`.

Aucune clé n'est nécessaire : les bulletins de Météo-France sont lus par l'intermédiaire de Camptocamp.org, une association. Leur service peut changer : les prévenir de cet usage et garder la mention en bas de page.

### Facultatif : la clé Météo-France

Créer une clé sur https://portail-api.meteofrance.fr (API « Données Publiques BRA », type **API Key**), puis l'ajouter dans Settings > Secrets and variables > Actions sous le nom `METEOFRANCE_API_KEY`. Le script l'utilise alors en priorité et ne sollicite plus Camptocamp, sauf en secours.

## Modifier

- **Note** : niveaux prêts à l'emploi dans `PRE` (0 ignoré à 3 beaucoup), poids de chaque niveau dans `PTS`, seuils dans `PLEIN` et `val`, dans `site/index.html`. Chaque visiteur peut régler le sien sur la page ; son réglage reste sur son appareil.
- **Stations** : `site/stations.json`. Pour chaque station : massif, altitudes du domaine (`bas`, `haut`), lien, position sur la carte. Mettre `"webcams": true` quand le lien mène aux webcams ; sinon le lien s'affiche « Site ».
- **Neige des 3 jours** : le BRA mesure par tranches de 24 h, de 7 h à 7 h. Pour une sortie le jeudi, le site additionne lundi, mardi et mercredi, soit la neige tombée jusqu'au jeudi 7 h.
- **Horaires** : lignes `cron` de `.github/workflows/maj.yml`, en heure UTC.

- **BRA en PDF** : ouvert à tous les visiteurs, sans compte ni clé. Avec la clé, le script copie les PDF officiels dans la page ; sinon le bouton ouvre le PDF relayé par Camptocamp.
- **Carte** : contours officiels des massifs dans `site/carte.json`.

## En cas de panne

| Message dans Actions | Solution |
|---|---|
| Aucune source de bulletins ne répond | Attendre le passage suivant ; si cela dure, ajouter une clé Météo-France |
| Météo-France refuse la clé (401 ou 403) | Générer une nouvelle clé, ou supprimer le secret |
| Échec à « Mettre la page en ligne » | Refaire l'étape 2 puis relancer |
| Plus aucun lancement automatique | Onglet Actions, réactiver le workflow |

## Sources

Bulletins et contours des massifs : Météo-France, Licence Ouverte 2.0. Altitudes et positions des stations : SkiRadar (skiradar.fr), relevées en décembre 2026.
