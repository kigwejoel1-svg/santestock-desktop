from .roles import ADMINISTRATEUR, CAISSIER, PHARMACIEN, role_utilisateur


def user_context(request):
    """
    Injecte dans chaque template :
      - user_role      : rôle principal de l'utilisateur ('Administrateur', 'Pharmacien', 'Caissier')
      - is_admin       : booléen
      - is_pharmacien  : booléen
      - is_caissier    : booléen
    """
    role = role_utilisateur(request.user)
    return {
        'user_role': role,
        'is_admin': role == ADMINISTRATEUR,
        'is_pharmacien': role == PHARMACIEN,
        'is_caissier': role == CAISSIER,
    }
