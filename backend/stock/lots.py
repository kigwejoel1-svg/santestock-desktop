from django.db.models import F, Sum
from django.utils import timezone

from .models import LigneVenteLot, LotStock, Medicament, MouvementStock


class ErreurStockInsuffisant(Exception):
    """Levée lorsque la quantité demandée dépasse le stock réellement disponible
    (somme des lots actifs, hors lots périmés pour une vente) d'un médicament."""


class ErreurLotNonEcartable(Exception):
    """Levée quand on tente d'écarter (nettoyer) un lot qui n'est pas périmé, ou déjà
    vidé — l'écart de péremption ne doit s'appliquer qu'à du stock réellement perdu."""


def quantite_lots_dans_fenetre(medicament, *, date_min=None, date_max=None):
    """Quantité de lots actifs du médicament dont la date de péremption tombe dans la
    fenêtre [date_min, date_max] (bornes incluses, chacune optionnelle). Si le
    médicament n'a pas encore de lot associé (créé avant l'introduction du suivi par
    lot, jamais touché par un mouvement depuis), retombe sur son stock total faute de
    détail par lot. Filtre en mémoire sur `medicament.lots.all()` plutôt que via une
    requête `.filter()` : si l'appelant a préchargé les lots avec
    `prefetch_related('lots')`, aucune requête supplémentaire n'est émise ici."""
    lots = list(medicament.lots.all())
    if not lots:
        return medicament.quantite_stock

    total = 0
    for lot in lots:
        if lot.quantite_restante <= 0:
            continue
        if date_min is not None and lot.date_expiration < date_min:
            continue
        if date_max is not None and lot.date_expiration > date_max:
            continue
        total += lot.quantite_restante
    return total


def prix_reference_lot(medicament, lot):
    """Prix unitaire de référence pour valoriser une quantité issue de ce lot : le prix
    d'achat figé à la réception s'il est connu, sinon le prix de vente courant du
    médicament en repli (lot hérité créé avant le suivi des prix d'achat, ou prix
    d'achat non renseigné à la réception)."""
    if lot is not None and lot.prix_achat is not None:
        return lot.prix_achat
    return medicament.prix_unitaire


def _recalculer_cache_medicament(medicament):
    """Resynchronise `Medicament.quantite_stock`/`date_expiration` (caches dénormalisés)
    à partir des lots actifs. Doit être appelée sous verrou (le médicament est déjà
    verrouillé par l'appelant via select_for_update)."""
    agregat = medicament.lots.aggregate(total=Sum('quantite_restante'))
    medicament.quantite_stock = agregat['total'] or 0

    prochaine_peremption = (
        medicament.lots.filter(quantite_restante__gt=0)
        .order_by('date_expiration', 'pk')
        .values_list('date_expiration', flat=True)
        .first()
    )
    if prochaine_peremption is not None:
        medicament.date_expiration = prochaine_peremption

    medicament.save(update_fields=['quantite_stock', 'date_expiration'])


def _bootstrap_lot_si_necessaire(medicament):
    """Crée un lot hérité pour un médicament existant avant l'ajout du suivi par lot
    (créé directement via `Medicament.objects.create(...)`, sans passer par un lot).
    Doit être appelée sous verrou sur `medicament` pour rester sûre en concurrence."""
    if medicament.quantite_stock > 0 and not medicament.lots.exists():
        LotStock.objects.create(
            medicament=medicament,
            quantite_initiale=medicament.quantite_stock,
            quantite_restante=medicament.quantite_stock,
            date_expiration=medicament.date_expiration,
        )


def ajouter_lot(medicament, quantite, date_expiration, *, fournisseur=None, motif='', numero_lot='', prix_achat=None):
    """Enregistre une entrée de stock : crée un nouveau lot et met à jour les caches
    du médicament. Doit être appelée sous verrou sur `medicament`."""
    _bootstrap_lot_si_necessaire(medicament)

    lot = LotStock.objects.create(
        medicament=medicament,
        numero_lot=numero_lot,
        quantite_initiale=quantite,
        quantite_restante=quantite,
        date_expiration=date_expiration,
        fournisseur=fournisseur,
        prix_achat=prix_achat,
    )
    MouvementStock.objects.create(
        medicament=medicament,
        lot=lot,
        type_mouvement='ENTREE',
        quantite=quantite,
        fournisseur=fournisseur,
        motif=motif,
    )
    _recalculer_cache_medicament(medicament)
    return lot


def consommer_fefo(medicament, quantite, *, motif='', ligne_vente=None, exclure_lots_perimes=True):
    """Déduit `quantite` unités du médicament en consommant d'abord les lots dont la
    date de péremption est la plus proche (FEFO). Répartit sur plusieurs lots si
    besoin et crée un `MouvementStock` par lot touché. Doit être appelée sous verrou
    sur `medicament`. Lève `ErreurStockInsuffisant` si le stock disponible est insuffisant.

    `exclure_lots_perimes` (par défaut vrai) exclut les lots déjà périmés des lots
    consommables : une vente ne doit jamais pouvoir puiser dans un lot périmé, même si
    la quantité demandée pourrait être satisfaite par ailleurs. Un mouvement manuel de
    sortie (retrait/destruction de stock périmé) doit au contraire pouvoir les
    consommer : c'est le seul moyen de les retirer du stock."""
    _bootstrap_lot_si_necessaire(medicament)

    lots_qs = LotStock.objects.select_for_update().filter(medicament=medicament, quantite_restante__gt=0)
    if exclure_lots_perimes:
        lots_qs = lots_qs.filter(date_expiration__gte=timezone.now().date())
    lots_disponibles = list(lots_qs.order_by('date_expiration', 'pk'))

    quantite_disponible = sum(lot.quantite_restante for lot in lots_disponibles)
    if quantite_disponible < quantite:
        precision = " (hors lots périmés)" if exclure_lots_perimes else ""
        raise ErreurStockInsuffisant(
            f"Stock insuffisant pour {medicament.nom}. "
            f"Disponible{precision} : {quantite_disponible} unité(s)."
        )

    restant_a_deduire = quantite
    for lot in lots_disponibles:
        if restant_a_deduire <= 0:
            break

        quantite_prise = min(lot.quantite_restante, restant_a_deduire)
        LotStock.objects.filter(pk=lot.pk).update(
            quantite_restante=F('quantite_restante') - quantite_prise
        )
        MouvementStock.objects.create(
            medicament=medicament,
            lot=lot,
            type_mouvement='SORTIE',
            quantite=quantite_prise,
            motif=motif,
        )
        if ligne_vente is not None:
            LigneVenteLot.objects.create(ligne_vente=ligne_vente, lot=lot, quantite=quantite_prise)

        restant_a_deduire -= quantite_prise

    _recalculer_cache_medicament(medicament)


def consommer_lot_specifique(medicament, lot_pk, quantite, *, motif=''):
    """Déduit `quantite` unités d'un lot précis choisi manuellement, au lieu de
    laisser `consommer_fefo` sélectionner automatiquement par ordre de péremption.
    Réservée aux mouvements manuels (jamais aux ventes) : sert à écouler un lot ciblé
    pour une raison métier (lot endommagé, rappel fournisseur, priorité commerciale)
    même s'il n'est pas celui qui périme le plus tôt — y compris un lot déjà périmé,
    comme un mouvement de sortie manuel classique. Doit être appelée sous verrou sur
    `medicament`. Lève `ErreurStockInsuffisant` si le lot n'appartient pas à ce
    médicament ou si sa quantité restante est inférieure à `quantite`."""
    try:
        lot = LotStock.objects.select_for_update().get(pk=lot_pk)
    except (LotStock.DoesNotExist, ValueError, TypeError):
        raise ErreurStockInsuffisant("Le lot sélectionné n'existe pas ou n'est plus disponible.")

    if lot.medicament_id != medicament.pk:
        raise ErreurStockInsuffisant(f"Ce lot n'appartient pas à {medicament.nom}.")
    if lot.quantite_restante < quantite:
        raise ErreurStockInsuffisant(
            f"Stock insuffisant dans ce lot pour {medicament.nom}. "
            f"Disponible dans ce lot : {lot.quantite_restante} unité(s)."
        )

    LotStock.objects.filter(pk=lot.pk).update(quantite_restante=F('quantite_restante') - quantite)
    MouvementStock.objects.create(
        medicament=medicament, lot=lot, type_mouvement='SORTIE', quantite=quantite, motif=motif,
    )
    _recalculer_cache_medicament(medicament)


def ecarter_lot_perime(lot_pk, *, motif=''):
    """Retire du stock un lot déjà périmé (destruction, retour fournisseur, mise au
    rebut) : contrairement à `consommer_fefo`, cible un lot précis au lieu de choisir
    automatiquement par ordre de péremption — c'est le seul moyen prévu de « nettoyer »
    un lot périmé sans passer par une vente. Verrouille elle-même le lot et son
    médicament, dans cet ordre — médicament puis lot — pour respecter le même ordre de
    verrouillage que `consommer_fefo`/`ajouter_lot` et éviter tout risque d'interblocage
    entre un nettoyage et un mouvement de stock concurrent sur le même médicament.
    Retourne la quantité effectivement écartée."""
    medicament_id = LotStock.objects.values_list('medicament_id', flat=True).get(pk=lot_pk)
    medicament = Medicament.objects.select_for_update().get(pk=medicament_id)
    lot = LotStock.objects.select_for_update().get(pk=lot_pk)

    if lot.date_expiration >= timezone.now().date():
        raise ErreurLotNonEcartable(f"Le lot #{lot.pk} n'est pas périmé.")
    if lot.quantite_restante <= 0:
        raise ErreurLotNonEcartable(f"Le lot #{lot.pk} est déjà vide.")

    quantite_ecartee = lot.quantite_restante
    LotStock.objects.filter(pk=lot.pk).update(quantite_restante=0)
    MouvementStock.objects.create(
        medicament=medicament,
        lot=lot,
        type_mouvement='PEREMPTION',
        quantite=quantite_ecartee,
        motif=motif or f"Retrait de stock périmé — {medicament.nom}",
    )
    _recalculer_cache_medicament(medicament)
    return quantite_ecartee


def restaurer_lots_vente(vente):
    """Restaure, pour chaque ligne d'une vente annulée, les quantités dans les lots
    d'origine (via `LigneVenteLot`). Verrouille elle-même les médicaments concernés
    (dans un ordre stable par pk, comme `nouvelle_vente`) : l'appelant n'a besoin de
    verrouiller que la `Vente` elle-même."""
    lignes = list(vente.lignes.all())
    medicament_ids = {ligne.medicament_id for ligne in lignes}
    medicaments_verrouilles = {
        m.pk: m
        for m in Medicament.objects.select_for_update().filter(pk__in=medicament_ids).order_by('pk')
    }

    for ligne in lignes:
        medicament = medicaments_verrouilles[ligne.medicament_id]
        for consommation in ligne.lots_consommes.select_related('lot').all():
            LotStock.objects.filter(pk=consommation.lot_id).update(
                quantite_restante=F('quantite_restante') + consommation.quantite
            )
            MouvementStock.objects.create(
                medicament=medicament,
                lot=consommation.lot,
                type_mouvement='ENTREE',
                quantite=consommation.quantite,
                motif=motif_annulation(vente),
            )

    for medicament in medicaments_verrouilles.values():
        _recalculer_cache_medicament(medicament)


def motif_annulation(vente):
    return f"Annulation vente {vente.numero_facture}"
