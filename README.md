# WorklistPin

Panneau latéral épinglé qui affiche la **Modality Worklist** sur les postes d'acquisition qui n'ont pas l'option DICOM MWL. Le manipulateur copie chaque champ en 1 clic (nom, prénom, ID, DDN, sexe, accession, examen), sans que le logiciel de la console perde le focus clavier.

## Structure

| Fichier | Rôle |
|---|---|
| `main.py` | Point d'entrée : instance unique, journal, hook d'exceptions, ouverture des paramètres au 1er lancement |
| `config_manager.py` | SQLite : configuration, cache hors-ligne de la dernière liste, état « fait » (purgé après 7 jours), démarrage avec Windows |
| `worklist_client.py` | Client DICOM C-FIND MWL (pynetdicom) + C-ECHO, client REST JSON (requests), mode démo, conversion des dates et âges, encodages |
| `ui_drawer.py` | Onglet replié, tiroir déplié, cartes patients, thread réseau, icône de la zone de notification, gestion anti-vol de focus |
| `ui_settings.py` | Fenêtre de paramètres + « Tester la connexion » (non bloquant) + installation du service |
| `service_manager.py` | Service Windows (superviseur), installation / désinstallation, élévation UAC |
| `tools/` | Serveur MWL de test, API REST de test, tests automatiques des clients |
| `build.bat` | Compilation en `dist\WorklistPin.exe` |

## Tester en local

```bat
cd "f:\radio worklist"
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

:: 1) Tests automatiques des clients (lancent eux-mêmes les serveurs de test)
.venv\Scripts\python tools\test_clients.py

:: 2) Application (au 1er lancement, la fenêtre des paramètres s'ouvre ; la source par défaut est « Démo »)
.venv\Scripts\python main.py
```

### Avec un vrai flux DICOM MWL (sans Orthanc)
```bat
.venv\Scripts\python tools\mwl_test_server.py --port 4242 --aet ORTHANC --charset "ISO_IR 100"
```
Dans les paramètres : Source **DICOM MWL**, serveur `127.0.0.1`, port `4242`, AE serveur `ORTHANC`, modalité `CR`.

### Avec l'API REST de test
```bat
.venv\Scripts\python tools\rest_test_server.py --port 8099 --token secret
```
Dans les paramètres : Source **API REST**, URL `http://127.0.0.1:8099/api/worklist?modality=CR`, authentification **Bearer**, token `secret`. L'URL `/api/worklist-dicom` renvoie du DICOM JSON.

### Avec Orthanc
1. Activez le plugin Worklists (`"Worklists": {"Enable": true, "Database": "C:/worklists"}`) et déposez-y des fichiers `.wl`.
2. Déclarez la station dans `DicomModalities` : `"salle1": ["SALLE_RADIO_1", "<IP du poste>", 104]`.
3. Dans WorklistPin : port DICOM d'Orthanc (4242 par défaut), AE `ORTHANC`.

## Compiler en .exe

```bat
build.bat
```
Résultat : `dist\WorklistPin.exe` (environ 40 Mo, un seul fichier, aucune installation nécessaire). Copiez-le sur le poste de la salle.

- **Mode portable** : créez un fichier vide `portable.flag` à côté de l'exe. La configuration (`worklistpin.db`) et le journal sont alors stockés à côté de l'exe et non dans `%APPDATA%\WorklistPin`. C'est pratique pour préparer un poste puis copier le dossier.
- **Journal** pour le support : `worklistpin.log`, dans le même dossier que la base.
- **Windows 7 / 32 bits** : Python 3.13 et plus ne les prennent plus en charge. Pour ces postes, compilez avec Python 3.8 + PyQt5 (non fourni ici).

## Installation comme service Windows

Un service Windows tourne dans la session 0, isolée du bureau, et ne peut pas afficher de fenêtre. Le service **WorklistPin** est donc un **superviseur** :

- il démarre automatiquement avec Windows (compte `LocalSystem`) et Windows le redémarre s'il plante (5 s, 10 s, puis 60 s) ;
- à chaque ouverture de session, il lance l'interface (`WorklistPin.exe --agent`) **dans la session de l'utilisateur**, avec son compte : sa configuration, son presse-papiers, son bureau ;
- si l'interface plante, il la relance (après 5 plantages en 2 minutes, il attend 5 minutes) ;
- si l'utilisateur choisit *Quitter*, l'interface n'est pas relancée avant la prochaine ouverture de session ;
- arrêter le service ferme l'interface.

**Depuis l'interface** : ⚙ > *Comportement* > *Service Windows* > **Installer comme service** (une invite UAC s'affiche). L'instance en cours se ferme et le service relance l'interface dans les 5 secondes.

**En ligne de commande** (déploiement par l'équipe informatique, invite de commandes administrateur) :
```bat
WorklistPin.exe --install-service --quiet
WorklistPin.exe --uninstall-service --quiet
sc query WorklistPin
```
L'installation copie l'exe dans `C:\Program Files\WorklistPin\`, crée un raccourci dans le menu Démarrer et désactive l'option « Lancer au démarrage de Windows » de l'utilisateur, pour éviter un double lancement. La désinstallation supprime le service, le raccourci et les fichiers copiés. La configuration de l'utilisateur est conservée.

- Journal du service : `C:\ProgramData\WorklistPin\service.log`.
- Fonctionne uniquement avec l'exe compilé, pas avec `python main.py`.
- N'utilisez pas le mode portable avec le service : l'interface lit sa configuration dans `%APPDATA%\WorklistPin`.

## Utilisation

- **Onglet** `WL (n)` collé au bord de l'écran : la pastille indique l'état (vert = en ligne, orange = hors-ligne avec le cache, rouge = erreur). Clic : ouvrir. Glisser verticalement : déplacer. Clic droit : menu.
- **Clic sur un champ** : la valeur est copiée et le champ affiche `✓ Copié` pendant 1 s. Clic droit sur une carte : copier `NOM Prénom`, `NOM^Prénom` ou la fiche complète (champs séparés par des tabulations).
- **Recherche** : cliquer dans la barre active temporairement le clavier dans le tiroir. Entrée, Échap ou une copie rendent le focus à la console.
- **« Fait ? »** grise la carte et la passe en bas de la liste (état local uniquement, aucune écriture vers le serveur).
- **Quitter** : icône près de l'horloge > *Quitter WorklistPin*.

## Notes techniques

- **Anti-vol de focus** : les fenêtres utilisent `WS_EX_NOACTIVATE` et `WA_ShowWithoutActivating`. Le « toujours au-dessus » est réaffirmé toutes les 4 s, car certaines consoles en plein écran passent au-dessus.
- **Encodage** : l'application utilise le `SpecificCharacterSet` envoyé par le serveur (ISO_IR 100, ISO_IR 192, etc.). S'il est absent, elle applique l'encodage par défaut choisi dans les paramètres.
- **Formats JSON acceptés** : une liste ou `{"items": [...]}` (ou `data`, `results`, `worklist`…), au format DICOM JSON (PS3.18), au format Orthanc (simplifié ou `?full`), ou avec des clés simples (`nom`, `prenom`, `ipp`, `ddn`, `sexe`, `accession`, `examen`, `scheduled_datetime`…).
"# Worklist" 
