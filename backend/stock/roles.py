"""Source unique de vérité pour les rôles métier de l'application.

Les rôles sont modélisés par des `django.contrib.auth.models.Group` nommés
d'après les constantes ci-dessous. Toute autre partie du code (formulaires,
context processor, journal d'audit) doit importer ces constantes plutôt que
de redéfinir la liste des rôles.
"""

ADMINISTRATEUR = 'Administrateur'
PHARMACIEN = 'Pharmacien'
CAISSIER = 'Caissier'

ROLES_DISPONIBLES = [ADMINISTRATEUR, PHARMACIEN, CAISSIER]

# ─────────────────────────────────────────────────────────────────────────────
# RÈGLE MÉTIER : un seul utilisateur actif par rôle.
# Pour autoriser plusieurs utilisateurs par rôle, augmenter cette constante.
# ─────────────────────────────────────────────────────────────────────────────
MAX_UTILISATEURS_PAR_ROLE = 1


def role_utilisateur(user):
    """Retourne le rôle principal (parmi ROLES_DISPONIBLES) d'un utilisateur, ou None."""
    if user is None or not user.is_authenticated:
        return None
    groupes = set(user.groups.values_list('name', flat=True))
    return next((r for r in ROLES_DISPONIBLES if r in groupes), None)
