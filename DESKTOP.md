# SantéStock Desktop

Version desktop Windows de SantéStock (Electron + backend Django figé + SQLite), générée à partir du projet original `gestion_stock`, qui reste inchangé.

## Utilisation

- **Installateur** : `dist/SanteStock Setup 1.0.0.exe` — installation par utilisateur (pas besoin de droits admin), raccourcis bureau/menu démarrer créés automatiquement.
- **Désinstallation** : via "Applications" Windows. Les données (`%APPDATA%\SanteStock\db.sqlite3`) sont conservées, pas supprimées à la désinstallation.
- Aucun Python ni PostgreSQL requis sur la machine de l'utilisateur final.

## Données

La base embarquée au premier lancement (`backend/db_seed.sqlite3`) contient les données réelles exportées de la base PostgreSQL au moment de la génération (10/07/2026) : 49 médicaments, 4 utilisateurs, historique des ventes/mouvements/audit. Chaque installation démarre avec cette même base tant qu'aucune n'a encore tourné (premier lancement uniquement — les lancements suivants réutilisent la base déjà créée dans `%APPDATA%\SanteStock`).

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
