# Généalogie GEDCOM

Application locale pour :

1. **convertir un export PDF Geneanet** (« Ascendants de … » ou « Descendants de … ») en GEDCOM 5.5.1 ;
2. **comparer deux GEDCOM** et proposer les doublons, avec un score sur 100 ;
3. **fusionner les deux GEDCOM** en un seul.

Tout est traité sur l'ordinateur : aucun fichier n'est envoyé sur Internet.
L'application s'ouvre dans le navigateur.

---

## Obtenir l'application compilée (GitHub Actions)

Le dépôt contient une recette de compilation (`.github/workflows/build.yml`) qui
fabrique l'application sur les serveurs de GitHub, sans rien installer chez soi :

| Fichier produit | Pour |
|---|---|
| `Genealogie-GEDCOM-macOS-AppleSilicon.zip` | Mac M1, M2, M3, M4… |
| `Genealogie-GEDCOM-macOS-Intel.zip` | Mac à processeur Intel |
| `Genealogie-GEDCOM-Windows.zip` | Windows 10 / 11 |

**Compiler à la demande** : onglet **Actions** › **Compilation** › **Run workflow**.
Au bout de 5 à 10 minutes, les fichiers sont téléchargeables en bas de la page de
l'exécution, rubrique **Artifacts**.

**Publier une version** : créez une étiquette commençant par `v` (par exemple
`v1.1`). Le workflow crée alors une **Release** contenant les trois fichiers.
```
git tag v1.1
git push origin v1.1
```

### Premier lancement sur Mac

L'application n'est pas signée par un compte développeur Apple, donc macOS la
bloque à la première ouverture :

1. décompressez le zip et placez **Genealogie-GEDCOM.app** dans *Applications* ;
2. double-cliquez dessus : macOS affiche un avertissement, cliquez sur **OK** ;
3. ouvrez **Réglages Système › Confidentialité et sécurité**, descendez jusqu'au
   message concernant Genealogie-GEDCOM et cliquez sur **Ouvrir quand même** ;
4. les lancements suivants se font normalement.

Autre solution, dans le Terminal :
```
xattr -dr com.apple.quarantine /Applications/Genealogie-GEDCOM.app
```

L'application n'a pas d'icône dans le Dock : elle ouvre la page dans le navigateur.
Pour l'arrêter, cliquez sur **Quitter** en haut de la page. Elle s'arrête aussi
d'elle-même 5 minutes après la fermeture de l'onglet. Si vous relancez
l'application alors qu'elle tourne encore, la page se rouvre simplement.

### Premier lancement sur Windows

Décompressez le zip, puis lancez `Genealogie-GEDCOM.exe` dans le dossier.
Si SmartScreen s'affiche, cliquez sur **Informations complémentaires** › **Exécuter quand même**.

---

## Utilisation

**1. Convertir un PDF Geneanet.** Choisissez le PDF, indiquez s'il s'agit d'une
ascendance ou d'une descendance, puis cliquez sur **Convertir**. Téléchargez le
GEDCOM, ou envoyez-le directement à l'étape 2.
- *Ascendance* : liste numérotée Sosa avec frères et sœurs. Aucune numérotation
  Sosa n'est écrite dans le GEDCOM (ni `REFN`, ni `TYPE Sosa`).
- *Descendance* : arborescence. Les notes (chronologies, témoins) peuvent être
  importées, et les résidences deviennent des événements `RESI`.
- *Lieux* : au format Heredis (`Commune,CP,Département,Région,Pays,Subdivision`)
  ou tels qu'écrits par Geneanet.
- Si la réponse à la question contredit le titre du PDF, la conversion est refusée.
- Sont acceptés les exports PDF de Geneanet et les pages web d'un arbre Geneanet
  imprimées en PDF depuis le navigateur (ascendance comme descendance) ; les enfants
  cités par leur seul prénom reçoivent le nom de leur père. Un PDF qui ne contient que
  des images des pages (réimprimé) est refusé avec un message explicite.
- Les notes (chronologies, témoins, parrains…) deviennent des notes de l'individu ;
  les contrats de mariage deviennent des événements MARC ; les dates du calendrier
  républicain suivies de leur équivalent grégorien sont converties.
- Les deux styles d'arbre Geneanet sont reconnus : noms en capitales (« Jean PASCAL ») ou
  écrits librement (« Pierre Francois Michelin »), « dont : » sur sa propre ligne ou en fin
  de ligne. Les « Personne masquée » sont conservées pour garder la structure.
- Sexe : quand le PDF ne l'indique pas, il est déduit du prénom (liste intégrée et prénoms
  du fichier dont le sexe est connu). Les prénoms épicènes (Claude, Dominique, Camille…)
  restent sans sexe.

**2. Comparer deux GEDCOM.** Le fichier A est le fichier principal. Les doublons
proposés sont notés sur 100 d'après :
- le nom, avec les variantes d'orthographe (Gignac / GINHAC) ;
- les prénoms ;
- les dates et les lieux ;
- les parents et les conjoints.

Les paires notées 75 ou plus sont cochées d'office. Une personne ne peut figurer
que dans une seule paire.

**3. Fusionner.** Pour chaque paire cochée, la personne de B est fondue dans celle de A :
- A reçoit ce qui lui manque : événements, sources, notes, professions, variantes de nom ;
- une date plus précise et compatible venant de B complète celle de A ;
- en cas de vraie divergence, A garde sa valeur. La divergence est listée dans le
  rapport et, en option, notée sur l'individu.

Les familles devenues identiques sont fusionnées et les sources identiques
réutilisées. Les balises propres à Heredis sont conservées.

---

## Version script (sans compilation)

Il faut Python 3.8 ou plus récent et le module PyMuPDF :
```
pip install pymupdf
python3 app.py
```
Sur Mac, vous pouvez aussi double-cliquer sur `Lancer.command`.

## Compiler soi-même

```
pip install pymupdf pyinstaller
pyinstaller --noconfirm genealogie.spec
```
Le résultat se trouve dans le dossier `dist/`. On ne peut compiler que pour le
système sur lequel on travaille ; GitHub Actions fournit les trois.

## Contenu

| Fichier | Rôle |
|---|---|
| `app.py` | serveur local et points d'entrée de l'application |
| `static/index.html` | interface |
| `pdf_ascendance.py` | conversion d'une ascendance |
| `pdf_descendance.py` | conversion d'une descendance |
| `pdf_arbre.py`, `pdf_arbre_lines.py` | conversion des pages « Arbre » à sources structurées (Titre - Type - Dépôt – Cote – Support) |
| `chronologie.py` | chronologie des fiches → événements sourcés, contrats de mariage |
| `lieux.py` | code postal, département, région et coordonnées des communes françaises |
| `calendrier.py` | équivalent grégorien des dates républicaines (calculs seulement) |
| `data/` | communes et départements (fonctionne hors connexion) |
| `geneanet_common.py` | lecture du PDF (PyMuPDF), dates, lieux, écriture GEDCOM |
| `gedcom_tools.py` | lecture GEDCOM, recherche des doublons, fusion |
| `prenoms.py` | déduction du sexe d'après le prénom |
| `genealogie.spec` | recette PyInstaller |
| `.github/workflows/build.yml` | compilation automatique sur GitHub |

Le `.gitignore` exclut les fichiers `.ged` et `.pdf`, pour ne pas publier de
données généalogiques par mégarde.

## Nouveautés de la version 1.5

- L'application s'ouvre dans sa propre fenêtre (plus besoin du navigateur) ; les fichiers
  produits s'enregistrent avec la boîte « Enregistrer sous ». Pour l'ancien fonctionnement
  dans le navigateur : lancer `app.py --navigateur`.

- Pages « Arbre » Geneanet avec sources Heredis structurées (dépôt, cote, support, notes et témoins).
- Lieux complétés : `Commune,Code postal,Département,Région,PAYS,Subdivision`, avec latitude et longitude.
- Dates républicaines conservées dans leur calendrier (`@#DFRENCH R@ 6 VENT 13`).
- Références d'archives (« AD 43 - … », « Cote … Page … ») : source « Registres paroissiaux / d'état civil de <commune> », référence et lien en PAGE, dépôt « AD xx ».
- Contrats de mariage notariés : événement MARC, notaire en subdivision du lieu.
- Nobles : nom en majuscules avec particules, titres (italique) en TITL.
- Parents « ? ? » et « Personne masquée » non créés ; fratrie germaine conservée avec un père « ? » portant le nom des enfants.
- Événements vides supprimés.

## Données embarquées et licences

- Communes, codes postaux, départements, régions : « Découpage administratif » d'Etalab
  (paquet @etalab/decoupage-administratif), Licence Ouverte 2.0.
- Coordonnées (centre des communes, anciens noms) : calculées à partir de
  gregoiredavid/france-geojson, dérivé des données IGN / Etalab (Licence Ouverte).

## Limites

- Sont reconnus les exports Geneanet « Ascendants de » et « Descendants de », les pages
  « Arbre » imprimées depuis le navigateur, dans leur mise en page actuelle.
- GEDCOM en UTF-8 recommandé : l'ANSI est lu, mais l'ANSEL peut abîmer les accents.
- La comparaison ne cherche pas les doublons à l'intérieur d'un même fichier.
- PyMuPDF est distribué sous licence AGPL : si l'application est publiée, son
  code source doit rester accessible, ce qui est le cas d'un dépôt GitHub public.
