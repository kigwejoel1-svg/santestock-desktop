from django.conf import settings
from django.db import models

class Categorie(models.Model):
    nom = models.CharField(max_length=100, unique=True)

    class Meta:
        db_table = 'categorie'
    def __str__(self):
        return self.nom

class Fournisseur(models.Model):
    nom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=20, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    adresse = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'fournisseur'
    def __str__(self):
        return self.nom

class Medicament(models.Model):
    nom = models.CharField(max_length=100)
    molecule = models.CharField(max_length=100, blank=True, null=True)
    categorie = models.ForeignKey(Categorie, on_delete=models.CASCADE)
    quantite_stock = models.IntegerField(default=0)
    seuil_alerte = models.IntegerField(default=10)
    date_expiration = models.DateField()
    prix_unitaire = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = 'medicament'
    def __str__(self):
        return self.nom

class LotStock(models.Model):
    """Un lot représente une quantité de médicament reçue à une date donnée, avec sa
    propre date de péremption. Les sorties (ventes et mouvements manuels) consomment
    les lots par ordre de péremption croissante (FEFO)."""

    medicament = models.ForeignKey(Medicament, on_delete=models.CASCADE, related_name='lots')
    numero_lot = models.CharField(max_length=50, blank=True)
    quantite_initiale = models.PositiveIntegerField()
    quantite_restante = models.PositiveIntegerField()
    date_expiration = models.DateField()
    date_entree = models.DateTimeField(auto_now_add=True)
    fournisseur = models.ForeignKey(Fournisseur, on_delete=models.SET_NULL, null=True, blank=True)
    # Prix d'achat unitaire figé à la réception (contrairement à Medicament.prix_unitaire,
    # qui peut changer ensuite) : sert de référence pour valoriser correctement une perte
    # même si le prix de vente a changé depuis. Optionnel : non connu pour les lots hérités
    # (bootstrap) ou si le prix d'achat n'a pas été renseigné à la réception.
    prix_achat = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = 'lot_stock'
        ordering = ['date_expiration', 'pk']

    def __str__(self):
        return f"Lot {self.medicament.nom} — péremption {self.date_expiration:%d/%m/%Y}"


class MouvementStock(models.Model):
    TYPE_CHOICES = [
        ('ENTREE', 'Entrée (Approvisionnement)'),
        ('SORTIE', 'Sortie (Ordonnance/Service)'),
        ('PEREMPTION', 'Péremption (retrait de stock périmé)'),
    ]
    medicament = models.ForeignKey(Medicament, on_delete=models.CASCADE)
    lot = models.ForeignKey(LotStock, on_delete=models.SET_NULL, null=True, blank=True, related_name='mouvements')
    type_mouvement = models.CharField(max_length=10, choices=TYPE_CHOICES)
    quantite = models.IntegerField()
    date_mouvement = models.DateTimeField(auto_now_add=True)
    fournisseur = models.ForeignKey(Fournisseur, on_delete=models.SET_NULL, null=True, blank=True)
    motif = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'mouvement_stock'


class Vente(models.Model):
    class ModePaiement(models.TextChoices):
        ESPECES = 'ESPECES', 'Espèces'
        MOBILE_MONEY = 'MOBILE_MONEY', 'Mobile Money'
        CARTE_BANCAIRE = 'CARTE_BANCAIRE', 'Carte bancaire'
        ASSURANCE = 'ASSURANCE', 'Assurance'
        CREDIT = 'CREDIT', 'Crédit'

    class Statut(models.TextChoices):
        VALIDEE = 'VALIDEE', 'Validée'
        ANNULEE = 'ANNULEE', 'Annulée'

    # Généré par la vue juste après la création (dépend du pk) ; nullable pour
    # n'entrer en conflit avec aucune autre ligne pendant la micro-fenêtre entre
    # l'INSERT et l'UPDATE qui le renseigne (les valeurs NULL n'entrent jamais en
    # collision avec une contrainte unique sous PostgreSQL).
    numero_facture = models.CharField(max_length=30, unique=True, null=True, blank=True, editable=False)
    date_vente = models.DateTimeField(auto_now_add=True)
    vendeur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='ventes',
    )
    patient = models.CharField(max_length=100, blank=True, null=True)
    mode_paiement = models.CharField(max_length=20, choices=ModePaiement.choices)
    montant_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    # Une vente n'est jamais supprimée : une annulation change son statut et
    # restaure le stock, en conservant la trace complète de l'opération.
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.VALIDEE)
    motif_annulation = models.TextField(blank=True)
    annule_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='ventes_annulees',
    )
    date_annulation = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'vente'

    def __str__(self):
        return f"Vente {self.numero_facture or self.pk}"


class LigneVente(models.Model):
    vente = models.ForeignKey(Vente, on_delete=models.CASCADE, related_name='lignes')
    medicament = models.ForeignKey(Medicament, on_delete=models.CASCADE)
    quantite = models.IntegerField()
    prix_unitaire = models.DecimalField(max_digits=10, decimal_places=2)
    sous_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = 'ligne_vente'


class LigneVenteLot(models.Model):
    """Trace quel(s) lot(s) une ligne de vente a consommés et en quelle quantité,
    afin qu'une annulation de vente puisse restaurer exactement les bons lots."""

    ligne_vente = models.ForeignKey(LigneVente, on_delete=models.CASCADE, related_name='lots_consommes')
    lot = models.ForeignKey(LotStock, on_delete=models.CASCADE)
    quantite = models.PositiveIntegerField()

    class Meta:
        db_table = 'ligne_vente_lot'


class JournalAudit(models.Model):
    """Journal d'audit immuable : une entrée par opération sensible effectuée dans l'application."""

    class Action(models.TextChoices):
        CONNEXION = 'CONNEXION', 'Connexion'
        DECONNEXION = 'DECONNEXION', 'Déconnexion'
        CREATION_MEDICAMENT = 'CREATION_MEDICAMENT', 'Création médicament'
        MODIFICATION_MEDICAMENT = 'MODIFICATION_MEDICAMENT', 'Modification médicament'
        SUPPRESSION_MEDICAMENT = 'SUPPRESSION_MEDICAMENT', 'Suppression médicament'
        MOUVEMENT_STOCK = 'MOUVEMENT_STOCK', 'Mouvement de stock'
        VENTE = 'VENTE', 'Vente'
        ANNULATION_VENTE = 'ANNULATION_VENTE', 'Annulation de vente'
        CREATION_UTILISATEUR = 'CREATION_UTILISATEUR', 'Création utilisateur'
        MODIFICATION_UTILISATEUR = 'MODIFICATION_UTILISATEUR', 'Modification utilisateur'
        REINITIALISATION_MDP = 'REINITIALISATION_MDP', 'Réinitialisation mot de passe'
        ACTIVATION_UTILISATEUR = 'ACTIVATION_UTILISATEUR', 'Activation utilisateur'
        DESACTIVATION_UTILISATEUR = 'DESACTIVATION_UTILISATEUR', 'Désactivation utilisateur'

    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='journal_audit',
    )
    # Dénormalisés : préservent l'identité/le rôle au moment de l'action même si
    # l'utilisateur est renommé, retiré d'un groupe ou (cas exceptionnel) supprimé.
    nom_utilisateur = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=50, blank=True)
    action = models.CharField(max_length=30, choices=Action.choices)
    cible = models.CharField(max_length=255, blank=True)
    details = models.TextField(blank=True)
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    date_heure = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'journal_audit'
        ordering = ['-date_heure']
        verbose_name = "Entrée du journal d'audit"
        verbose_name_plural = "Journal d'audit"

    def __str__(self):
        return f"[{self.date_heure:%d/%m/%Y %H:%M}] {self.nom_utilisateur} — {self.get_action_display()}"