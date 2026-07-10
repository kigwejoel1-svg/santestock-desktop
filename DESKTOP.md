# SantéStock Desktop

Version desktop (Windows + macOS) de SantéStock (Electron + backend Django figé + SQLite), générée à partir du projet original `gestion_stock`, qui reste inchangé. Dépôt : https://github.com/kigwejoel1-svg/santestock-desktop

## Deux façons d'obtenir un exécutable

1. **Build local (`dist/SanteStock Setup 1.0.0.exe`)** — construit à la main sur cette machine Windows, embarque **les vraies données** exportées de PostgreSQL. Réservé à l'usage local, jamais poussé sur GitHub (voir `.gitignore` : `db_seed.sqlite3` et `seed_data.json` restent hors du dépôt).
2. **Builds GitHub Actions (`.exe` + `.dmg`)** — déclenchés par un tag (`git tag vX.Y.Z && git push origin vX.Y.Z`) ou manuellement depuis l'onglet Actions. Embarquent des **données de démonstration entièrement fictives** (voir ci-dessous), jamais les vraies données.

- **Désinstallation** : les données (`db.sqlite3` dans le dossier de données utilisateur) sont conservées, pas supprimées.
- Aucun Python ni PostgreSQL requis sur la machine de l'utilisateur final, quelle que soit la plateforme.

## Données

- **Build local** : base pré-remplie avec les vraies données exportées de PostgreSQL au moment de la génération (10/07/2026) — 49 médicaments, 4 utilisateurs, historique des ventes/mouvements/audit.
- **Builds GitHub (démo)** : base générée depuis `backend/demo_data.json` (commité au dépôt, entièrement fictif — voir `backend/generate_demo_data.py` pour le script qui l'a produit) : 19 médicaments inventés, 2 fournisseurs fictifs, 3 comptes de démonstration.
  - Identifiants de démo (mêmes pour les 3 rôles) : `admin` / `pharmacien` / `caissier`, mot de passe **`Demo1234!`**.
- Dans tous les cas, si jamais une base ne contient aucun compte Administrateur au démarrage (cas limite), `run_desktop_server.py` en crée un automatiquement avec un mot de passe aléatoire, écrit dans `identifiants_admin_initial.txt` à côté de `db.sqlite3`.
- Chaque installation démarre avec sa base embarquée tant qu'aucune n'a encore tourné (premier lancement uniquement — les lancements suivants réutilisent la base déjà créée dans le dossier de données utilisateur).

## Reconstruire après une modification du code

Si le projet `gestion_stock` original évolue et que la version desktop doit être mise à jour :

1. Recopier les fichiers modifiés de `gestion_stock/{gestion_stock,stock}` vers `gestion_stock_desktop/backend/{gestion_stock,stock}` (attention à ne pas écraser `settings_desktop.py`, les templates édités, ni `stock/static/stock/vendor/`).
2. Depuis `backend/`, avec `.venv-build` activé :
   ```powershell
   $env:DJANGO_SETTINGS_MODULE = "gestion_stock.settings_desktop"
   python manage.py collectstatic --noinput
   ```
3. Regénérer le build PyInstaller :
   ```powershell
   pyinstaller --name run_desktop_server --onedir --noconsole `
     --collect-submodules django --collect-submodules stock.migrations --collect-submodules whitenoise `
     --add-data "staticfiles;staticfiles" --add-data "stock\templates;stock\templates" `
     --add-data "db_seed.sqlite3;." `
     run_desktop_server.py
   ```
4. Depuis `electron/` :
   ```powershell
   npx electron-builder
   ```

## Notes techniques (pièges rencontrés pendant la construction, à ne pas réintroduire)

- **`DJANGO_SETTINGS_MODULE` doit être défini explicitement** avant tout appel à PyInstaller — sinon son hook Django auto-détecte `gestion_stock.settings` (l'original, qui exige PostgreSQL) au lieu de `settings_desktop`.
- **`whitenoise` doit être listé dans `--collect-submodules`** : référencé uniquement par chaîne de caractères dans `MIDDLEWARE`/`STATICFILES_STORAGE`, l'analyse statique de PyInstaller ne le détecte pas seule (`ModuleNotFoundError` sinon, silencieux en mode `--noconsole`).
- **`ELECTRON_RUN_AS_NODE`** : si cette variable d'environnement traîne dans la session (utilisée par certains environnements de développement/CI pour empêcher Electron d'ouvrir une vraie fenêtre), `electron.exe` se comporte comme un simple interpréteur Node et `require('electron')` ne renvoie pas l'API attendue. La retirer avant de lancer l'app en dev si elle est présente.
- **Toujours utiliser `python manage.py dumpdata ... --output fichier.json`** plutôt que `> fichier.json` sous PowerShell : la redirection `>` écrit par défaut en UTF-16 (ou dans l'encodage ANSI de la machine selon le contexte), ce qui corrompt les caractères accentués.
