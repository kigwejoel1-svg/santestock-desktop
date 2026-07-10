from .models import JournalAudit
from .roles import role_utilisateur


def adresse_ip_client(request):
    """Retourne l'adresse IP du client, en tenant compte d'un éventuel proxy inverse."""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def enregistrer_audit(request, action, cible='', details='', utilisateur=None):
    """Ajoute une entrée au journal d'audit pour l'utilisateur courant de la requête.

    `utilisateur` peut être fourni explicitement pour les actions où l'utilisateur
    a déjà été détaché de la requête (ex. après logout()).
    """
    user = utilisateur if utilisateur is not None else getattr(request, 'user', None)
    authentifie = user is not None and user.is_authenticated

    JournalAudit.objects.create(
        utilisateur=user if authentifie else None,
        nom_utilisateur=(user.get_full_name() or user.username) if authentifie else '',
        role=role_utilisateur(user) or '' if authentifie else '',
        action=action,
        cible=cible,
        details=details,
        adresse_ip=adresse_ip_client(request),
    )
