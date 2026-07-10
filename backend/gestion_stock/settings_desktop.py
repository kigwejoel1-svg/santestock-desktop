"""Réglages spécifiques à la version desktop (Electron + PyInstaller + SQLite).

Reprend `settings.py` tel quel et ne surcharge que ce qui doit différer : base de
données (SQLite au lieu de PostgreSQL), emplacement des fichiers statiques (chemin
figé par PyInstaller), et les protections HTTPS (inutiles et bloquantes sur un
serveur local en HTTP pur).
"""

import os
import sys
from pathlib import Path


def resource_path(relative: str) -> Path:
    """Chemin robuste que l'app soit lancée en dev ou figée par PyInstaller (onedir) :
    `sys._MEIPASS` n'existe que dans l'exécutable figé."""
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
    return base / relative


def user_data_dir() -> Path:
    """Dossier inscriptible par utilisateur, fourni par Electron via la variable
    d'environnement SANTESTOCK_DATA_DIR. Repli spécifique à la plateforme si
    l'exécutable est lancé seul, hors Electron (utile pour les tests manuels) :
    %APPDATA%\\SanteStock sous Windows, ~/Library/Application Support/SanteStock sous
    macOS, ~/.local/share/SanteStock sous Linux — mêmes conventions qu'Electron."""
    d = os.environ.get('SANTESTOCK_DATA_DIR')
    if d:
        return Path(d)
    if sys.platform == 'win32':
        return Path(os.environ['APPDATA']) / 'SanteStock'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'SanteStock'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / 'SanteStock'


DATA_DIR = user_data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Clé secrète générée une seule fois et conservée dans le dossier utilisateur : évite
# de figer une clé fixe dans l'exécutable (elle serait alors identique pour toutes les
# installations) et évite toute dépendance à un fichier .env sur disque une fois figé.
_secret_key_file = DATA_DIR / 'secret_key.txt'
if not _secret_key_file.exists():
    from django.core.management.utils import get_random_secret_key
    _secret_key_file.write_text(get_random_secret_key(), encoding='utf-8')

# python-decouple (utilisé par settings.py) lit os.environ avant de chercher un
# fichier .env sur disque : les fixer ici, avant l'import de settings.py juste en
# dessous, suffit à satisfaire tous ses appels config(...) sans aucun fichier .env —
# la recherche de fichier par decouple est peu fiable une fois le code figé par
# PyInstaller (chemin d'extraction non garanti).
os.environ.setdefault('SECRET_KEY', _secret_key_file.read_text(encoding='utf-8').strip())
os.environ.setdefault('DEBUG', 'False')
os.environ.setdefault('ALLOWED_HOSTS', '127.0.0.1,localhost')

from .settings import *  # noqa: F401,F403 — reprend tout le reste tel quel

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': str(DATA_DIR / 'db.sqlite3'),
    }
}

# Généré par `collectstatic` à la construction (voir build-backend.ps1) puis embarqué
# tel quel dans l'exécutable : rien n'est recalculé au démarrage chez l'utilisateur.
STATIC_ROOT = str(resource_path('staticfiles'))

# settings.py active ces protections HTTPS dès que DEBUG=False (le cas ici). Le
# serveur desktop ne sert que du HTTP en local (127.0.0.1, waitress) : les garder
# activées provoquerait soit une boucle de redirection HTTPS impossible à satisfaire,
# soit le rejet des cookies de session/CSRF — connexion impossible dans les deux cas.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
