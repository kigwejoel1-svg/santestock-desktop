"""Point d'entrée figé par PyInstaller pour la version desktop.

Responsabilités, dans l'ordre : préparer la base SQLite (copie de la base de départ
pré-remplie au tout premier lancement, puis migrations idempotentes à chaque
lancement), puis servir l'application avec waitress (serveur WSGI pur Python,
fonctionne sur Windows — gunicorn, utilisé en production web, est Linux uniquement).

Ne journalise rien sur la sortie standard par défaut : lancé sans console visible par
Electron (`--noconsole` + `windowsHide`), rien n'y serait lu de toute façon.
"""

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'gestion_stock.settings_desktop')

import django
django.setup()

from django.core.management import call_command

from gestion_stock.settings_desktop import DATA_DIR, resource_path


def assurer_admin_par_defaut():
    """Crée un compte Administrateur avec un mot de passe aléatoire si aucun
    n'existe déjà — cas d'une base fraîchement migrée sans données préchargées
    (builds génériques, ex. GitHub Actions, qui n'embarquent aucune donnée réelle).
    Le mot de passe est généré une fois par installation, jamais partagé entre
    plusieurs installations d'un même exécutable."""
    import secrets
    import string
    from django.contrib.auth.models import Group, User

    if User.objects.filter(groups__name='Administrateur').exists():
        return

    groupe, _ = Group.objects.get_or_create(name='Administrateur')
    alphabet = string.ascii_letters + string.digits
    mot_de_passe = ''.join(secrets.choice(alphabet) for _ in range(16))
    utilisateur = User.objects.create_user(
        username='admin',
        password=mot_de_passe,
        first_name='Administrateur',
        last_name='Initial',
    )
    utilisateur.groups.add(groupe)

    (DATA_DIR / 'identifiants_admin_initial.txt').write_text(
        "Compte administrateur créé automatiquement au premier lancement.\n\n"
        f"Identifiant : admin\nMot de passe : {mot_de_passe}\n\n"
        "Connectez-vous puis changez ce mot de passe immédiatement "
        "(menu Utilisateurs -> réinitialiser le mot de passe).\n",
        encoding='utf-8',
    )


def preparer_base_de_donnees():
    db_path = DATA_DIR / 'db.sqlite3'
    if not db_path.exists():
        seed = resource_path('db_seed.sqlite3')
        if seed.exists():
            shutil.copy(seed, db_path)
    # Idempotent : sur une base neuve (ci-dessus) comme sur une base déjà utilisée,
    # applique uniquement les migrations manquantes (utile aussi lors d'une mise à
    # jour future de l'application, si de nouvelles migrations sont ajoutées).
    call_command('migrate', interactive=False, verbosity=0)
    assurer_admin_par_defaut()


def demarrer_serveur(port_depart=8756, tentatives=10):
    from waitress import serve
    from gestion_stock.wsgi import application

    port_file = DATA_DIR / 'port.txt'
    port = port_depart
    for _ in range(tentatives):
        try:
            # Écrit le port avant le bind : en cas d'échec (port occupé), la valeur
            # sera remplacée par la tentative suivante ; en cas de succès, `serve`
            # bloque indéfiniment et cette dernière valeur écrite reste la bonne —
            # c'est elle qu'Electron lit pour savoir où se connecter.
            port_file.write_text(str(port), encoding='utf-8')
            serve(application, host='127.0.0.1', port=port, threads=6)
            return
        except OSError:
            port += 1
    raise RuntimeError("Impossible de démarrer le serveur : aucun port disponible.")


if __name__ == '__main__':
    preparer_base_de_donnees()
    demarrer_serveur(int(os.environ.get('SANTESTOCK_PORT', '8756')))
