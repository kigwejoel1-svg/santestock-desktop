from datetime import timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import Http404
from django.shortcuts import render, redirect
from django.shortcuts import get_object_or_404 as _get_object_or_404_django
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme

from .audit import enregistrer_audit
from .forms import (
    ConnexionForm,
    UtilisateurCreationForm,
    UtilisateurModificationForm,
    ReinitialisationMotDePasseForm,
)
from .lots import (
    ErreurLotNonEcartable,
    ErreurStockInsuffisant,
    ajouter_lot,
    consommer_fefo,
    consommer_lot_specifique,
    ecarter_lot_perime,
    prix_reference_lot,
    quantite_lots_dans_fenetre,
    restaurer_lots_vente,
)
from .models import Medicament, Fournisseur, LotStock, MouvementStock, Vente, LigneVente, JournalAudit


def get_object_or_404(klass, *args, **kwargs):
    """Comme `django.shortcuts.get_object_or_404`, mais convertit aussi une valeur de
    clé mal formée (ValueError/TypeError — ex. un id non numérique reçu dans un champ
    de formulaire POST) en 404 plutôt que de laisser remonter une erreur serveur 500.
    Le get_object_or_404 de Django ne rattrape que DoesNotExist : sans danger pour un
    <int:pk> d'URL (déjà validé par le convertisseur avant même d'appeler la vue), mais
    ce fichier l'utilise aussi avec des id venant directement de request.POST."""
    try:
        return _get_object_or_404_django(klass, *args, **kwargs)
    except (ValueError, TypeError):
        raise Http404("Aucun objet ne correspond à la requête.")


class ErreurVenteDejaAnnulee(Exception):
    """Levée à l'intérieur d'une transaction atomique pour empêcher qu'une vente déjà
    annulée ne restaure une deuxième fois son stock (double annulation concurrente)."""


class ErreurValidationMedicament(Exception):
    """Porte un message d'erreur destiné à l'utilisateur (date ou prix invalide)."""


def _valider_date_expiration(date_expiration_str):
    """Convertit et valide une date d'expiration reçue à la réception d'un lot (entrée de
    stock ou création d'un médicament). Lève `ErreurValidationMedicament` (message
    utilisateur) plutôt que de laisser remonter une erreur serveur 500 si le champ est
    manquant ou mal formé, ou si la date est déjà dans le passé : on ne doit jamais
    pouvoir réceptionner un lot déjà périmé."""
    date_expiration = parse_date(date_expiration_str) if date_expiration_str else None
    if date_expiration is None:
        raise ErreurValidationMedicament("La date d'expiration est invalide.")
    if date_expiration < timezone.now().date():
        raise ErreurValidationMedicament("La date de péremption ne peut pas être dans le passé.")
    return date_expiration


def _valider_prix(prix_unitaire_str):
    """Convertit et valide un prix unitaire. Lève `ErreurValidationMedicament` (message
    utilisateur) plutôt que de laisser remonter une erreur serveur 500 si le champ est
    mal formé."""
    try:
        return Decimal(prix_unitaire_str)
    except (InvalidOperation, TypeError):
        raise ErreurValidationMedicament("Le prix unitaire doit être un nombre valide.")


def _valider_date_et_prix(date_expiration_str, prix_unitaire_str):
    return _valider_date_expiration(date_expiration_str), _valider_prix(prix_unitaire_str)


def _valider_prix_optionnel(prix_str):
    """Comme `_valider_prix`, mais un champ vide est valide (retourne `None`) : le prix
    d'achat d'un lot est optionnel, contrairement au prix de vente du médicament."""
    if not prix_str:
        return None
    return _valider_prix(prix_str)


# ─────────────────────────────────────────────────────────────────────────────
# DÉCORATEURS DE PERMISSIONS
# ─────────────────────────────────────────────────────────────────────────────

def role_required(*roles):
    """Restreint l'accès aux utilisateurs appartenant à l'un des groupes listés."""
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapper(request, *args, **kwargs):
            if not request.user.groups.filter(name__in=roles).exists():
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


def admin_required(view_func):
    return role_required('Administrateur')(view_func)


# ─────────────────────────────────────────────────────────────────────────────
# AUTHENTIFICATION
# ─────────────────────────────────────────────────────────────────────────────

def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    form = ConnexionForm(request, data=request.POST or None)
    error = None

    if request.method == 'POST':
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            enregistrer_audit(request, JournalAudit.Action.CONNEXION)
            next_url = request.GET.get('next', '')
            if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                next_url = 'dashboard'
            return redirect(next_url or 'dashboard')
        else:
            error = "Identifiant ou mot de passe incorrect."

    return render(request, 'stock/login.html', {'form': form, 'error': error})


def logout_view(request):
    if request.method == 'POST' and request.user.is_authenticated:
        enregistrer_audit(request, JournalAudit.Action.DECONNEXION, utilisateur=request.user)
        logout(request)
    return redirect('login')


# ─────────────────────────────────────────────────────────────────────────────
# TABLEAU DE BORD
# ─────────────────────────────────────────────────────────────────────────────

# Fenêtre au-delà de laquelle un médicament n'est plus considéré comme
# "proche de la péremption" (standard courant en gestion pharmaceutique).
SEUIL_PROCHE_PEREMPTION_JOURS = 30


@login_required
def dashboard(request):
    today = timezone.now().date()
    total_medicaments = Medicament.objects.count()
    alertes_stock = Medicament.objects.filter(quantite_stock__lte=F('seuil_alerte')).order_by('quantite_stock')
    alertes_count = alertes_stock.count()
    expires_count = Medicament.objects.filter(date_expiration__lt=today).count()

    proches_peremption = Medicament.objects.filter(
        date_expiration__gte=today,
        date_expiration__lte=today + timedelta(days=SEUIL_PROCHE_PEREMPTION_JOURS),
    ).order_by('date_expiration')
    proches_peremption_count = proches_peremption.count()

    # prefetch_related : les 6 lignes affichées ci-dessous ont besoin de leurs lots
    # pour calculer la quantité à risque ; sans ça, quantite_lots_dans_fenetre
    # émettrait une requête par médicament (N+1).
    proches_peremption_affiches = list(proches_peremption.prefetch_related('lots')[:6])
    for medicament in proches_peremption_affiches:
        # La quantité concernée par la fenêtre de péremption, pas le stock total du
        # médicament : un médicament peut avoir un lot de 2 unités qui périme
        # bientôt et un autre de 500 qui périme dans un an.
        medicament.quantite_a_risque = quantite_lots_dans_fenetre(
            medicament,
            date_min=today,
            date_max=today + timedelta(days=SEUIL_PROCHE_PEREMPTION_JOURS),
        )

    mouvements_recents = MouvementStock.objects.select_related('medicament').order_by('-date_mouvement')[:8]

    ventes_valides = Vente.objects.filter(statut=Vente.Statut.VALIDEE)

    ventes_aujourd_hui = ventes_valides.filter(date_vente__date=today)
    nb_ventes_jour = ventes_aujourd_hui.count()
    ca_jour = ventes_aujourd_hui.aggregate(total=Sum('montant_total'))['total'] or Decimal('0')

    ventes_mois = ventes_valides.filter(date_vente__year=today.year, date_vente__month=today.month)
    nb_ventes_mois = ventes_mois.count()
    ca_mois = ventes_mois.aggregate(total=Sum('montant_total'))['total'] or Decimal('0')

    libelles_paiement = dict(Vente.ModePaiement.choices)
    repartition_paiements = [
        {
            'mode_paiement': ligne['mode_paiement'],
            'libelle': libelles_paiement.get(ligne['mode_paiement'], ligne['mode_paiement']),
            'total': ligne['total'],
            'nombre': ligne['nombre'],
        }
        for ligne in (
            ventes_mois.values('mode_paiement')
            .annotate(total=Sum('montant_total'), nombre=Count('id'))
            .order_by('-total')
        )
    ]

    derniere_vente = ventes_valides.select_related('vendeur').order_by('-date_vente').first()
    derniere_connexion = (
        JournalAudit.objects.filter(action=JournalAudit.Action.CONNEXION).order_by('-date_heure').first()
    )

    return render(request, 'stock/dashboard.html', {
        'total_medicaments': total_medicaments,
        'alertes_count': alertes_count,
        'expires_count': expires_count,
        'alertes_stock': alertes_stock[:6],
        'proches_peremption': proches_peremption_affiches,
        'proches_peremption_count': proches_peremption_count,
        'seuil_peremption_jours': SEUIL_PROCHE_PEREMPTION_JOURS,
        'mouvements_recents': mouvements_recents,
        'nb_ventes_jour': nb_ventes_jour,
        'ca_jour': ca_jour,
        'nb_ventes_mois': nb_ventes_mois,
        'ca_mois': ca_mois,
        'repartition_paiements': repartition_paiements,
        'derniere_vente': derniere_vente,
        'derniere_connexion': derniere_connexion,
        'today': today,
    })


# ─────────────────────────────────────────────────────────────────────────────
# MÉDICAMENTS
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def liste_medicaments(request):
    from .models import Categorie

    recherche = request.GET.get('q', '').strip()
    categorie_id = request.GET.get('categorie', '')

    medicaments = Medicament.objects.select_related('categorie').all()
    if recherche:
        medicaments = medicaments.filter(Q(nom__icontains=recherche) | Q(molecule__icontains=recherche))
    if categorie_id.isdigit():
        medicaments = medicaments.filter(categorie_id=categorie_id)

    return render(request, 'stock/medicament_list.html', {
        'medicaments': medicaments.order_by('nom'),
        'categories': Categorie.objects.all().order_by('nom'),
        'recherche': recherche,
        'categorie_id': categorie_id,
    })


@admin_required
def ajouter_medicament(request):
    from .models import Categorie
    contexte = {'categories': Categorie.objects.all().order_by('nom'), 'today': timezone.now().date()}

    if request.method == 'POST':
        nom = request.POST.get('nom', '').strip()
        molecule = request.POST.get('molecule', '').strip()
        categorie_id = request.POST.get('categorie')
        quantite_stock = request.POST.get('quantite_stock', 0)
        seuil_alerte = request.POST.get('seuil_alerte', 10)
        date_expiration = request.POST.get('date_expiration')
        prix_unitaire = request.POST.get('prix_unitaire')

        if not nom or not categorie_id or not date_expiration or not prix_unitaire:
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': "Veuillez remplir tous les champs obligatoires.", 'data': request.POST,
            })

        try:
            quantite_stock = int(quantite_stock)
            seuil_alerte = int(seuil_alerte)
        except (ValueError, TypeError):
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': "Les quantités doivent être des nombres entiers.", 'data': request.POST,
            })

        try:
            date_expiration, prix_unitaire = _valider_date_et_prix(date_expiration, prix_unitaire)
            prix_achat = _valider_prix_optionnel(request.POST.get('prix_achat'))
        except ErreurValidationMedicament as exc:
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': str(exc), 'data': request.POST,
            })

        categorie = get_object_or_404(Categorie, id=categorie_id)
        with transaction.atomic():
            medicament = Medicament.objects.create(
                nom=nom,
                molecule=molecule,
                categorie=categorie,
                quantite_stock=0,
                seuil_alerte=seuil_alerte,
                date_expiration=date_expiration,
                prix_unitaire=prix_unitaire,
            )
            if quantite_stock > 0:
                ajouter_lot(
                    medicament, quantite_stock, date_expiration,
                    motif="Stock initial à la création du médicament", prix_achat=prix_achat,
                )
        enregistrer_audit(
            request,
            JournalAudit.Action.CREATION_MEDICAMENT,
            cible=f"Médicament #{medicament.pk} — {nom}",
            details=f"Stock initial : {quantite_stock}, Prix unitaire : {prix_unitaire} F CFA.",
        )
        messages.success(request, f"Le médicament « {nom} » a été ajouté avec succès.")
        return redirect('liste_medicaments')

    return render(request, 'stock/medicament_form.html', contexte)


@admin_required
def modifier_medicament(request, pk):
    """Modifie les informations d'un médicament (nom, molécule, catégorie, seuil, prix).

    La quantité en stock et la date d'expiration ne sont volontairement pas
    modifiables ici : la première ne doit changer que via un mouvement de stock
    tracé (voir `enregistrer_mouvement`), la seconde est dérivée automatiquement
    du lot actif qui périme le plus tôt (voir `stock/lots.py`).
    """
    from .models import Categorie
    medicament = get_object_or_404(Medicament, pk=pk)
    contexte = {'categories': Categorie.objects.all().order_by('nom'), 'medicament': medicament}

    if request.method == 'POST':
        nom = request.POST.get('nom', '').strip()
        molecule = request.POST.get('molecule', '').strip()
        categorie_id = request.POST.get('categorie')
        seuil_alerte = request.POST.get('seuil_alerte', 10)
        prix_unitaire = request.POST.get('prix_unitaire')

        if not nom or not categorie_id or not prix_unitaire:
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': "Veuillez remplir tous les champs obligatoires.", 'data': request.POST,
            })

        try:
            seuil_alerte = int(seuil_alerte)
        except (ValueError, TypeError):
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': "Le seuil d'alerte doit être un nombre entier.", 'data': request.POST,
            })

        try:
            prix_unitaire = _valider_prix(prix_unitaire)
        except ErreurValidationMedicament as exc:
            return render(request, 'stock/medicament_form.html', {
                **contexte, 'error': str(exc), 'data': request.POST,
            })

        categorie = get_object_or_404(Categorie, id=categorie_id)
        ancien_nom = medicament.nom
        medicament.nom = nom
        medicament.molecule = molecule
        medicament.categorie = categorie
        medicament.seuil_alerte = seuil_alerte
        medicament.prix_unitaire = prix_unitaire
        medicament.save(update_fields=[
            'nom', 'molecule', 'categorie', 'seuil_alerte', 'prix_unitaire',
        ])

        enregistrer_audit(
            request,
            JournalAudit.Action.MODIFICATION_MEDICAMENT,
            cible=f"Médicament #{medicament.pk} — {nom}",
            details=f"Ancien nom : {ancien_nom}." if ancien_nom != nom else '',
        )
        messages.success(request, f"Le médicament « {nom} » a été mis à jour.")
        return redirect('liste_medicaments')

    data = {
        'nom': medicament.nom,
        'molecule': medicament.molecule or '',
        'categorie': str(medicament.categorie_id),
        'prix_unitaire': str(medicament.prix_unitaire),
        'seuil_alerte': str(medicament.seuil_alerte),
        'date_expiration': medicament.date_expiration.isoformat(),
    }
    return render(request, 'stock/medicament_form.html', {**contexte, 'data': data})


@admin_required
def supprimer_medicament(request, pk):
    if request.method != 'POST':
        raise PermissionDenied
    medicament = get_object_or_404(Medicament, pk=pk)
    nom = medicament.nom
    medicament_pk = medicament.pk
    medicament.delete()
    enregistrer_audit(
        request,
        JournalAudit.Action.SUPPRESSION_MEDICAMENT,
        cible=f"Médicament #{medicament_pk} — {nom}",
    )
    messages.success(request, f"Le médicament « {nom} » a été supprimé définitivement.")
    return redirect('liste_medicaments')


@login_required
def detail_lots(request, pk):
    medicament = get_object_or_404(Medicament, pk=pk)
    lots = medicament.lots.select_related('fournisseur').order_by('date_expiration', 'pk')
    return render(request, 'stock/lot_list.html', {
        'medicament': medicament,
        'lots': lots,
    })


@role_required('Administrateur', 'Pharmacien')
def lots_perimes(request):
    """Nettoyage du stock périmé (retrait des lots dont la date de péremption est
    passée) et rapport des pertes déjà actées (valeur du stock jeté pour péremption)."""
    today = timezone.now().date()

    if request.method == 'POST':
        lot_id = request.POST.get('lot_id')
        # get_object_or_404 ne rattrape que DoesNotExist : un lot_id non numérique
        # (requête manipulée) ferait planter la conversion du filtre pk= (ValueError),
        # d'où la capture explicite ici plutôt qu'un get_object_or_404 nu.
        try:
            lot = LotStock.objects.select_related('medicament').get(pk=lot_id)
        except (LotStock.DoesNotExist, ValueError, TypeError):
            messages.error(request, "Le lot sélectionné n'existe pas ou n'est plus disponible.")
            return redirect('lots_perimes')

        try:
            with transaction.atomic():
                quantite_ecartee = ecarter_lot_perime(lot_id)
        except ErreurLotNonEcartable as exc:
            messages.error(request, str(exc))
            return redirect('lots_perimes')

        enregistrer_audit(
            request,
            JournalAudit.Action.MOUVEMENT_STOCK,
            cible=f"Médicament #{lot.medicament_id} — {lot.medicament.nom}",
            details=(
                f"Retrait de {quantite_ecartee} unité(s) périmée(s) "
                f"(lot périmé le {lot.date_expiration:%d/%m/%Y})."
            ),
        )
        messages.success(
            request,
            f"{quantite_ecartee} unité(s) périmée(s) retirée(s) du stock de « {lot.medicament.nom} ».",
        )
        return redirect('lots_perimes')

    lots_a_traiter = (
        LotStock.objects.filter(date_expiration__lt=today, quantite_restante__gt=0)
        .select_related('medicament')
        .order_by('date_expiration')
    )
    valeur_a_risque = sum(
        (lot.quantite_restante * prix_reference_lot(lot.medicament, lot) for lot in lots_a_traiter),
        Decimal('0'),
    )

    historique_peremptions = (
        MouvementStock.objects.filter(type_mouvement='PEREMPTION')
        .select_related('medicament', 'lot')
        .order_by('-date_mouvement')
    )
    valeur_perdue = sum(
        (
            mouvement.quantite * prix_reference_lot(mouvement.medicament, mouvement.lot)
            for mouvement in historique_peremptions
        ),
        Decimal('0'),
    )

    return render(request, 'stock/lots_perimes.html', {
        'lots_a_traiter': lots_a_traiter,
        'valeur_a_risque': valeur_a_risque,
        'historique_peremptions': historique_peremptions,
        'valeur_perdue': valeur_perdue,
        'today': today,
    })


# ─────────────────────────────────────────────────────────────────────────────
# MOUVEMENTS DE STOCK
# ─────────────────────────────────────────────────────────────────────────────

@role_required('Administrateur', 'Pharmacien')
def enregistrer_mouvement(request):
    # Sérialisé en JS (via json_script) pour peupler dynamiquement le sélecteur de lot
    # « Sortie » selon le médicament choisi : par défaut, la sortie manuelle continue
    # de consommer automatiquement le lot qui périme le plus tôt (FEFO) ; ce sélecteur
    # permet de cibler explicitement un autre lot (endommagé, rappelé, priorité
    # commerciale) sans passer par ce choix automatique.
    lots_par_medicament = {
        str(m.pk): [
            {
                'id': lot.pk,
                'numero_lot': lot.numero_lot,
                'quantite_restante': lot.quantite_restante,
                'date_expiration': lot.date_expiration.strftime('%d/%m/%Y'),
            }
            for lot in sorted(m.lots.all(), key=lambda l: (l.date_expiration, l.pk))
            if lot.quantite_restante > 0
        ]
        for m in Medicament.objects.prefetch_related('lots').all()
    }

    contexte = {
        'medicaments': Medicament.objects.all(),
        'fournisseurs': Fournisseur.objects.all(),
        'today': timezone.now().date(),
        'lots_par_medicament': lots_par_medicament,
    }

    if request.method == 'POST':
        med_id = request.POST.get('medicament')
        type_mouvement = request.POST.get('type_mouvement')
        fournisseur_id = request.POST.get('fournisseur') or None
        motif = request.POST.get('motif', '')
        numero_lot = request.POST.get('numero_lot', '').strip()
        lot_id = request.POST.get('lot_id') or None

        try:
            quantite = int(request.POST.get('quantite', 0))
            if quantite <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return render(request, 'stock/mouvement_form.html', {
                **contexte, 'error': "La quantité doit être un entier positif.",
            })

        if type_mouvement not in dict(MouvementStock.TYPE_CHOICES):
            return render(request, 'stock/mouvement_form.html', {
                **contexte, 'error': "Veuillez sélectionner un type de mouvement valide.",
            })

        date_expiration = None
        prix_achat = None
        if type_mouvement == 'ENTREE':
            try:
                date_expiration = _valider_date_expiration(request.POST.get('date_expiration'))
                prix_achat = _valider_prix_optionnel(request.POST.get('prix_achat'))
            except ErreurValidationMedicament as exc:
                return render(request, 'stock/mouvement_form.html', {**contexte, 'error': str(exc)})

        fournisseur = Fournisseur.objects.filter(id=fournisseur_id).first() if fournisseur_id else None

        try:
            with transaction.atomic():
                # select_for_update() verrouille la ligne le temps de la transaction :
                # deux mouvements concurrents sur le même médicament s'exécutent en série,
                # ce qui empêche un stock négatif issu d'une double lecture obsolète.
                medicament = get_object_or_404(Medicament.objects.select_for_update(), id=med_id)

                if type_mouvement == 'SORTIE':
                    if lot_id:
                        # Choix manuel d'un lot précis (lot endommagé, rappel fournisseur,
                        # priorité commerciale...) plutôt que le choix automatique par FEFO.
                        consommer_lot_specifique(medicament, lot_id, quantite, motif=motif)
                    else:
                        # Un mouvement manuel de sortie doit pouvoir écarter du stock périmé
                        # (destruction, retour fournisseur) : contrairement à une vente, il
                        # peut donc consommer des lots déjà périmés.
                        consommer_fefo(medicament, quantite, motif=motif, exclure_lots_perimes=False)
                else:
                    ajouter_lot(
                        medicament, quantite, date_expiration,
                        fournisseur=fournisseur, motif=motif, numero_lot=numero_lot, prix_achat=prix_achat,
                    )
        except ErreurStockInsuffisant as exc:
            return render(request, 'stock/mouvement_form.html', {**contexte, 'error': str(exc)})

        enregistrer_audit(
            request,
            JournalAudit.Action.MOUVEMENT_STOCK,
            cible=f"Médicament #{medicament.pk} — {medicament.nom}",
            details=(
                f"{dict(MouvementStock.TYPE_CHOICES).get(type_mouvement, type_mouvement)} "
                f"de {quantite} unité(s)."
                + (f" Fournisseur : {fournisseur.nom}." if fournisseur else "")
                + (f" Motif : {motif}." if motif else "")
            ),
        )

        messages.success(request, f"Mouvement de {quantite} unité(s) enregistré pour {medicament.nom}.")
        return redirect('historique_mouvements')

    return render(request, 'stock/mouvement_form.html', contexte)


@login_required
def historique_mouvements(request):
    mouvements = MouvementStock.objects.select_related('medicament', 'fournisseur', 'lot').order_by('-date_mouvement')

    # Une seule requête groupée plutôt qu'un .count() par type de mouvement.
    # .order_by() (sans argument) réinitialise le tri hérité de `mouvements` : sans ça,
    # `date_mouvement` s'ajouterait au GROUP BY et casserait le regroupement par type.
    compte_par_type = dict(
        mouvements.order_by().values('type_mouvement').annotate(n=Count('id')).values_list('type_mouvement', 'n')
    )
    total_entrees = compte_par_type.get('ENTREE', 0)
    total_sorties = compte_par_type.get('SORTIE', 0)
    total_peremptions = compte_par_type.get('PEREMPTION', 0)
    total = total_entrees + total_sorties + total_peremptions

    return render(request, 'stock/historique.html', {
        'mouvements': mouvements,
        'total': total,
        'total_entrees': total_entrees,
        'total_sorties': total_sorties,
        'total_peremptions': total_peremptions,
    })


# ─────────────────────────────────────────────────────────────────────────────
# VENTES
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def nouvelle_vente(request):
    medicaments = Medicament.objects.filter(quantite_stock__gt=0).select_related('categorie').order_by('nom')
    # Sérialisé via le filtre de template `json_script` (et non `json.dumps(...)|safe`) :
    # celui-ci échappe correctement les caractères HTML dangereux (ex. `</script>`
    # dans un nom de médicament), ce qu'un `|safe` brut n'aurait pas fait.
    medicaments_data = [
        {
            'id': m.id,
            'nom': m.nom,
            'prix': float(m.prix_unitaire),
            'stock': m.quantite_stock,
            'categorie': m.categorie.nom,
        }
        for m in medicaments
    ]

    if request.method == 'POST':
        patient = request.POST.get('patient', '').strip()
        mode_paiement = request.POST.get('mode_paiement', '')
        med_ids = request.POST.getlist('medicament_id')
        quantites = request.POST.getlist('quantite')

        ctx_erreur = {
            'medicaments': medicaments,
            'medicaments_data': medicaments_data,
            'modes_paiement': Vente.ModePaiement.choices,
        }

        if mode_paiement not in Vente.ModePaiement.values:
            ctx_erreur['error'] = "Veuillez sélectionner un mode de paiement valide."
            return render(request, 'stock/vente_form.html', ctx_erreur)

        valides = [(mid, qte) for mid, qte in zip(med_ids, quantites) if mid]
        if not valides:
            ctx_erreur['error'] = "Veuillez ajouter au moins un médicament à la vente."
            return render(request, 'stock/vente_form.html', ctx_erreur)

        agregat = {}
        for med_id, qte_str in valides:
            try:
                qte = int(qte_str)
                if qte <= 0:
                    raise ValueError
            except (ValueError, TypeError):
                ctx_erreur['error'] = "Toutes les quantités doivent être des entiers positifs."
                return render(request, 'stock/vente_form.html', ctx_erreur)
            # medicament_id doit être un entier valide avant d'être utilisé dans un
            # filtre pk__in= : une valeur non numérique (requête manipulée) ferait
            # planter la requête (ValueError) plutôt que d'échouer proprement ici.
            if not med_id.isdigit():
                ctx_erreur['error'] = "Médicament sélectionné invalide."
                return render(request, 'stock/vente_form.html', ctx_erreur)
            agregat[med_id] = agregat.get(med_id, 0) + qte

        try:
            with transaction.atomic():
                # Verrouille toutes les lignes de médicaments concernées, dans un ordre stable
                # (tri par pk) pour éviter les interblocages entre ventes concurrentes portant
                # sur plusieurs médicaments communs.
                medicaments_verrouilles = {
                    str(m.pk): m
                    for m in Medicament.objects.select_for_update().filter(pk__in=agregat.keys()).order_by('pk')
                }

                lignes_data = []
                for med_id, qte in agregat.items():
                    med = medicaments_verrouilles.get(str(med_id))
                    if med is None:
                        raise Http404
                    if qte > med.quantite_stock:
                        raise ErreurStockInsuffisant(
                            f"Stock insuffisant pour {med.nom}. "
                            f"Demandé : {qte} — Disponible : {med.quantite_stock}."
                        )
                    sous_total = Decimal(str(med.prix_unitaire)) * qte
                    lignes_data.append({
                        'medicament': med,
                        'quantite': qte,
                        'prix_unitaire': med.prix_unitaire,
                        'sous_total': sous_total,
                    })

                montant_total = sum(l['sous_total'] for l in lignes_data)

                vente = Vente.objects.create(
                    vendeur=request.user,
                    patient=patient or None,
                    mode_paiement=mode_paiement,
                    montant_total=montant_total,
                )
                vente.numero_facture = f"FAC-{vente.date_vente:%Y%m}-{vente.pk:06d}"
                vente.save(update_fields=['numero_facture'])

                for ligne in lignes_data:
                    ligne_vente = LigneVente.objects.create(
                        vente=vente,
                        medicament=ligne['medicament'],
                        quantite=ligne['quantite'],
                        prix_unitaire=ligne['prix_unitaire'],
                        sous_total=ligne['sous_total'],
                    )
                    consommer_fefo(
                        ligne['medicament'], ligne['quantite'],
                        motif=f"Vente {vente.numero_facture}" + (f" — {patient}" if patient else ""),
                        ligne_vente=ligne_vente,
                    )
        except ErreurStockInsuffisant as exc:
            ctx_erreur['error'] = str(exc)
            return render(request, 'stock/vente_form.html', ctx_erreur)

        enregistrer_audit(
            request,
            JournalAudit.Action.VENTE,
            cible=f"Vente {vente.numero_facture}",
            details=(
                f"Montant total : {montant_total} F CFA — "
                f"Paiement : {vente.get_mode_paiement_display()} — {len(lignes_data)} ligne(s)."
            ),
        )

        messages.success(request, f"Vente {vente.numero_facture} validée ! Total : {montant_total} F CFA")
        return redirect('ticket_vente', pk=vente.id)

    return render(request, 'stock/vente_form.html', {
        'medicaments': medicaments,
        'medicaments_data': medicaments_data,
        'modes_paiement': Vente.ModePaiement.choices,
    })


@login_required
def ticket_vente(request, pk):
    vente = get_object_or_404(Vente.objects.select_related('vendeur'), pk=pk)
    lignes = vente.lignes.select_related('medicament').all()
    return render(request, 'stock/ticket_vente.html', {'vente': vente, 'lignes': lignes})


@login_required
def historique_ventes(request):
    ventes = (
        Vente.objects.select_related('vendeur')
        .prefetch_related('lignes__medicament')
        .order_by('-date_vente')
    )

    numero_facture = request.GET.get('numero_facture', '').strip()
    vendeur_id = request.GET.get('vendeur', '')
    medicament_id = request.GET.get('medicament', '')
    mode_paiement = request.GET.get('mode_paiement', '')
    date_recherche = request.GET.get('date', '')
    periode = request.GET.get('periode', '')

    # .isdigit()/parse_date() : une valeur de filtre GET mal formée (lien obsolète, URL
    # modifiée à la main) ne doit jamais faire planter la recherche — elle est ignorée
    # plutôt que de faire remonter une erreur serveur 500 sur un simple filtre.
    if numero_facture:
        ventes = ventes.filter(numero_facture__icontains=numero_facture)
    if vendeur_id.isdigit():
        ventes = ventes.filter(vendeur_id=vendeur_id)
    if medicament_id.isdigit():
        ventes = ventes.filter(lignes__medicament_id=medicament_id).distinct()
    if mode_paiement:
        ventes = ventes.filter(mode_paiement=mode_paiement)
    if date_recherche and parse_date(date_recherche):
        ventes = ventes.filter(date_vente__date=date_recherche)

    today = timezone.now().date()
    if periode == 'jour':
        ventes = ventes.filter(date_vente__date=today)
    elif periode == 'semaine':
        debut_semaine = today - timedelta(days=today.weekday())
        ventes = ventes.filter(date_vente__date__gte=debut_semaine)
    elif periode == 'mois':
        ventes = ventes.filter(date_vente__year=today.year, date_vente__month=today.month)
    elif periode == 'annee':
        ventes = ventes.filter(date_vente__year=today.year)

    total_ventes = ventes.count()
    # Une vente Annulée ne doit jamais compter dans le chiffre d'affaires réel.
    chiffre_affaires = ventes.filter(statut=Vente.Statut.VALIDEE).aggregate(
        total=Sum('montant_total')
    )['total'] or Decimal('0')

    paginator = Paginator(ventes, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'stock/historique_ventes.html', {
        'ventes': page_obj,
        'page_obj': page_obj,
        'total_ventes': total_ventes,
        'chiffre_affaires': chiffre_affaires,
        'vendeurs': User.objects.exclude(is_superuser=True).order_by('last_name', 'first_name'),
        'medicaments_liste': Medicament.objects.order_by('nom'),
        'modes_paiement': Vente.ModePaiement.choices,
        'filtre_numero_facture': numero_facture,
        'filtre_vendeur': vendeur_id,
        'filtre_medicament': medicament_id,
        'filtre_mode_paiement': mode_paiement,
        'filtre_date': date_recherche,
        'filtre_periode': periode,
    })


@admin_required
def annuler_vente(request, pk):
    vente = get_object_or_404(Vente.objects.select_related('vendeur'), pk=pk)

    if vente.statut == Vente.Statut.ANNULEE:
        messages.error(request, f"La vente {vente.numero_facture} est déjà annulée.")
        return redirect('historique_ventes')

    if request.method == 'POST':
        motif = request.POST.get('motif', '').strip()
        if not motif:
            return render(request, 'stock/vente_annuler.html', {
                'vente': vente,
                'error': "Le motif d'annulation est obligatoire.",
            })

        try:
            with transaction.atomic():
                # Verrouille la vente : si deux annulations concurrentes arrivent en même
                # temps, la seconde voit le nouveau statut et ne restaure pas le stock deux fois.
                vente_verrouillee = Vente.objects.select_for_update().get(pk=vente.pk)
                if vente_verrouillee.statut == Vente.Statut.ANNULEE:
                    raise ErreurVenteDejaAnnulee

                restaurer_lots_vente(vente_verrouillee)

                vente_verrouillee.statut = Vente.Statut.ANNULEE
                vente_verrouillee.motif_annulation = motif
                vente_verrouillee.annule_par = request.user
                vente_verrouillee.date_annulation = timezone.now()
                vente_verrouillee.save(update_fields=[
                    'statut', 'motif_annulation', 'annule_par', 'date_annulation',
                ])
        except ErreurVenteDejaAnnulee:
            messages.error(request, f"La vente {vente.numero_facture} est déjà annulée.")
            return redirect('historique_ventes')

        enregistrer_audit(
            request,
            JournalAudit.Action.ANNULATION_VENTE,
            cible=f"Vente {vente.numero_facture}",
            details=f"Motif : {motif}",
        )
        messages.success(request, f"La vente {vente.numero_facture} a été annulée et le stock restauré.")
        return redirect('historique_ventes')

    return render(request, 'stock/vente_annuler.html', {'vente': vente})


# ─────────────────────────────────────────────────────────────────────────────
# GESTION DES UTILISATEURS (Administrateur uniquement)
# ─────────────────────────────────────────────────────────────────────────────

@admin_required
def liste_utilisateurs(request):
    utilisateurs = (
        User.objects
        .exclude(is_superuser=True)
        .prefetch_related('groups')
        .order_by('last_name', 'first_name')
    )
    return render(request, 'stock/users/user_list.html', {'utilisateurs': utilisateurs})


@admin_required
def creer_utilisateur(request):
    if request.method == 'POST':
        form = UtilisateurCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            enregistrer_audit(
                request,
                JournalAudit.Action.CREATION_UTILISATEUR,
                cible=f"Utilisateur {user.username}",
                details=f"Rôle attribué : {form.cleaned_data['role']}.",
            )
            messages.success(request, f"L'utilisateur {user.get_full_name()} a été créé avec succès.")
            return redirect('liste_utilisateurs')
    else:
        form = UtilisateurCreationForm()
    return render(request, 'stock/users/user_form.html', {
        'form': form,
        'titre': "Créer un utilisateur",
        'btn_label': "Créer l'utilisateur",
    })


@admin_required
def modifier_utilisateur(request, pk):
    utilisateur = get_object_or_404(User, pk=pk)
    if utilisateur.is_superuser:
        raise Http404

    if request.method == 'POST':
        form = UtilisateurModificationForm(request.POST, instance=utilisateur)
        if form.is_valid():
            form.save()
            enregistrer_audit(
                request,
                JournalAudit.Action.MODIFICATION_UTILISATEUR,
                cible=f"Utilisateur {utilisateur.username}",
                details=f"Rôle : {form.cleaned_data['role']}.",
            )
            messages.success(request, f"L'utilisateur {utilisateur.get_full_name()} a été mis à jour.")
            return redirect('liste_utilisateurs')
    else:
        form = UtilisateurModificationForm(instance=utilisateur)

    return render(request, 'stock/users/user_form.html', {
        'form': form,
        'titre': f"Modifier : {utilisateur.get_full_name()}",
        'btn_label': "Enregistrer les modifications",
        'utilisateur': utilisateur,
    })


@admin_required
def reinitialiser_mot_de_passe(request, pk):
    utilisateur = get_object_or_404(User, pk=pk)
    if utilisateur.is_superuser:
        raise Http404

    if request.method == 'POST':
        form = ReinitialisationMotDePasseForm(utilisateur, request.POST)
        if form.is_valid():
            form.save()
            enregistrer_audit(
                request,
                JournalAudit.Action.REINITIALISATION_MDP,
                cible=f"Utilisateur {utilisateur.username}",
            )
            messages.success(request, f"Mot de passe de {utilisateur.get_full_name()} réinitialisé avec succès.")
            return redirect('liste_utilisateurs')
    else:
        form = ReinitialisationMotDePasseForm(utilisateur)

    return render(request, 'stock/users/user_reset_password.html', {
        'form': form,
        'utilisateur': utilisateur,
    })


@admin_required
def toggler_utilisateur(request, pk):
    """Active ou désactive un compte utilisateur via POST."""
    if request.method != 'POST':
        raise PermissionDenied

    utilisateur = get_object_or_404(User, pk=pk)
    if utilisateur.is_superuser:
        raise Http404
    if utilisateur == request.user:
        messages.error(request, "Vous ne pouvez pas désactiver votre propre compte.")
        return redirect('liste_utilisateurs')

    utilisateur.is_active = not utilisateur.is_active
    utilisateur.save(update_fields=['is_active'])
    statut = "activé" if utilisateur.is_active else "désactivé"
    enregistrer_audit(
        request,
        JournalAudit.Action.ACTIVATION_UTILISATEUR if utilisateur.is_active else JournalAudit.Action.DESACTIVATION_UTILISATEUR,
        cible=f"Utilisateur {utilisateur.username}",
    )
    messages.success(request, f"Le compte de {utilisateur.get_full_name()} a été {statut}.")
    return redirect('liste_utilisateurs')


# ─────────────────────────────────────────────────────────────────────────────
# JOURNAL D'AUDIT (Administrateur uniquement)
# ─────────────────────────────────────────────────────────────────────────────

@admin_required
def journal_audit(request):
    entries = JournalAudit.objects.select_related('utilisateur').all()

    utilisateur_id = request.GET.get('utilisateur', '')
    action = request.GET.get('action', '')
    periode = request.GET.get('periode', '')

    if utilisateur_id.isdigit():
        entries = entries.filter(utilisateur_id=utilisateur_id)
    if action:
        entries = entries.filter(action=action)

    today = timezone.now().date()
    if periode == 'jour':
        entries = entries.filter(date_heure__date=today)
    elif periode == 'semaine':
        debut_semaine = today - timedelta(days=today.weekday())
        entries = entries.filter(date_heure__date__gte=debut_semaine)
    elif periode == 'mois':
        entries = entries.filter(date_heure__year=today.year, date_heure__month=today.month)
    elif periode == 'annee':
        entries = entries.filter(date_heure__year=today.year)

    paginator = Paginator(entries, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'stock/journal_audit.html', {
        'page_obj': page_obj,
        'utilisateurs': User.objects.exclude(is_superuser=True).order_by('last_name', 'first_name'),
        'actions': JournalAudit.Action.choices,
        'filtre_utilisateur': utilisateur_id,
        'filtre_action': action,
        'filtre_periode': periode,
    })
