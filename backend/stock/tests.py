import datetime
import threading
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .lots import quantite_lots_dans_fenetre
from .models import Categorie, JournalAudit, LigneVenteLot, LotStock, Medicament, MouvementStock, Vente


def _creer_utilisateur(username, role, password='Xk9!mVq2Lp$Zt', is_active=True):
    user = User.objects.create_user(
        username=username,
        password=password,
        first_name=username.capitalize(),
        last_name='Test',
        is_active=is_active,
    )
    groupe, _ = Group.objects.get_or_create(name=role)
    user.groups.add(groupe)
    return user


class AuthenticationTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)

    def test_login_page_affiche_formulaire_username_password(self):
        response = self.client.get(reverse('login'))
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertNotContains(response, 'name="role"')

    def test_login_reussi_redirige_vers_dashboard(self):
        response = self.client.post(reverse('login'), {
            'username': 'admin1',
            'password': self.password,
        })
        self.assertRedirects(response, reverse('dashboard'))

    def test_login_echoue_avec_mauvais_mot_de_passe(self):
        response = self.client.post(reverse('login'), {
            'username': 'admin1',
            'password': 'mauvais-mot-de-passe',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'incorrect')

    def test_login_echoue_pour_compte_desactive(self):
        _creer_utilisateur('inactif', 'Caissier', self.password, is_active=False)
        response = self.client.post(reverse('login'), {
            'username': 'inactif',
            'password': self.password,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_deja_authentifie_redirige_vers_dashboard(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('login'))
        self.assertRedirects(response, reverse('dashboard'))

    def test_dashboard_inaccessible_sans_authentification(self):
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)

    def test_logout_en_get_ne_deconnecte_pas(self):
        self.client.login(username='admin1', password=self.password)
        self.client.get(reverse('logout'))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)

    def test_logout_en_post_deconnecte(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('logout'))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)


class PermissionsRoleRequiredTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.pharmacien = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)

    def test_admin_required_refuse_non_admin(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('ajouter_medicament'))
        self.assertEqual(response.status_code, 403)

    def test_admin_required_autorise_admin(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('ajouter_medicament'))
        self.assertEqual(response.status_code, 200)

    def test_role_required_autorise_administrateur_et_pharmacien(self):
        for username in ('admin1', 'pharma1'):
            self.client.login(username=username, password=self.password)
            response = self.client.get(reverse('enregistrer_mouvement'))
            self.assertEqual(response.status_code, 200)
            self.client.logout()

    def test_role_required_refuse_caissier(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('enregistrer_mouvement'))
        self.assertEqual(response.status_code, 403)

    def test_vue_protegee_redirige_anonyme_vers_login(self):
        response = self.client.get(reverse('enregistrer_mouvement'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)


class GestionUtilisateursTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)

    def test_liste_utilisateurs_reservee_a_admin(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('liste_utilisateurs'))
        self.assertEqual(response.status_code, 403)

    def test_admin_peut_creer_un_utilisateur(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('creer_utilisateur'), {
            'first_name': 'Jean',
            'last_name': 'Kamga',
            'username': 'pharma_new',
            'password1': 'Zt7#nQpL9!wR',
            'password2': 'Zt7#nQpL9!wR',
            'role': 'Pharmacien',
        })
        self.assertRedirects(response, reverse('liste_utilisateurs'))
        user = User.objects.get(username='pharma_new')
        self.assertTrue(user.groups.filter(name='Pharmacien').exists())

    def test_impossible_de_creer_un_deuxieme_utilisateur_du_meme_role(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('creer_utilisateur'), {
            'first_name': 'Autre',
            'last_name': 'Admin',
            'username': 'admin2',
            'password1': 'Zt7#nQpL9!wR',
            'password2': 'Zt7#nQpL9!wR',
            'role': 'Administrateur',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='admin2').exists())

    def test_modification_ne_bloque_pas_sur_son_propre_role(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(
            reverse('modifier_utilisateur', args=[self.admin.pk]),
            {
                'first_name': 'Admin',
                'last_name': 'Principal',
                'username': 'admin1',
                'role': 'Administrateur',
                'is_active': 'on',
            },
        )
        self.assertRedirects(response, reverse('liste_utilisateurs'))

    def test_admin_ne_peut_pas_desactiver_son_propre_compte(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('toggler_utilisateur', args=[self.admin.pk]))
        self.assertRedirects(response, reverse('liste_utilisateurs'))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_admin_peut_desactiver_un_autre_utilisateur(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('toggler_utilisateur', args=[self.caissier.pk]))
        self.assertRedirects(response, reverse('liste_utilisateurs'))
        self.caissier.refresh_from_db()
        self.assertFalse(self.caissier.is_active)

    def test_toggler_utilisateur_refuse_get(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('toggler_utilisateur', args=[self.caissier.pk]))
        self.assertEqual(response.status_code, 403)


class GroupesRolesMigrationTests(TestCase):
    def test_les_trois_groupes_de_role_existent(self):
        for role in ('Administrateur', 'Pharmacien', 'Caissier'):
            self.assertTrue(Group.objects.filter(name=role).exists())


class JournalAuditConnexionTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)

    def test_login_reussi_cree_une_entree_connexion(self):
        self.client.post(reverse('login'), {'username': 'admin1', 'password': self.password})
        entree = JournalAudit.objects.get(action=JournalAudit.Action.CONNEXION)
        self.assertEqual(entree.utilisateur, self.admin)
        self.assertEqual(entree.nom_utilisateur, self.admin.get_full_name())
        self.assertEqual(entree.role, 'Administrateur')
        self.assertEqual(entree.adresse_ip, '127.0.0.1')

    def test_login_echoue_ne_cree_aucune_entree(self):
        self.client.post(reverse('login'), {'username': 'admin1', 'password': 'faux'})
        self.assertFalse(JournalAudit.objects.filter(action=JournalAudit.Action.CONNEXION).exists())

    def test_logout_en_post_cree_une_entree_deconnexion(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('logout'))
        entree = JournalAudit.objects.get(action=JournalAudit.Action.DECONNEXION)
        self.assertEqual(entree.utilisateur, self.admin)

    def test_logout_en_get_ne_cree_aucune_entree(self):
        self.client.login(username='admin1', password=self.password)
        self.client.get(reverse('logout'))
        self.assertFalse(JournalAudit.objects.filter(action=JournalAudit.Action.DECONNEXION).exists())


class JournalAuditMedicamentEtStockTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.pharmacien = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.categorie = Categorie.objects.create(nom='Antibiotiques')
        self.client.login(username='admin1', password=self.password)

    def test_creation_medicament_est_journalisee(self):
        response = self.client.post(reverse('ajouter_medicament'), {
            'nom': 'Amoxicilline',
            'molecule': 'Amoxicilline trihydrate',
            'categorie': self.categorie.pk,
            'quantite_stock': 50,
            'seuil_alerte': 10,
            'date_expiration': '2027-01-01',
            'prix_unitaire': '1500',
        })
        self.assertRedirects(response, reverse('liste_medicaments'))
        entree = JournalAudit.objects.get(action=JournalAudit.Action.CREATION_MEDICAMENT)
        self.assertIn('Amoxicilline', entree.cible)
        self.assertEqual(entree.role, 'Administrateur')

    def test_suppression_medicament_est_journalisee(self):
        medicament = Medicament.objects.create(
            nom='Paracétamol', categorie=self.categorie, quantite_stock=20,
            date_expiration='2027-01-01', prix_unitaire='500',
        )
        response = self.client.post(reverse('supprimer_medicament', args=[medicament.pk]))
        self.assertRedirects(response, reverse('liste_medicaments'))
        entree = JournalAudit.objects.get(action=JournalAudit.Action.SUPPRESSION_MEDICAMENT)
        self.assertIn('Paracétamol', entree.cible)

    def test_mouvement_entree_stock_est_journalise(self):
        medicament = Medicament.objects.create(
            nom='Ibuprofène', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='800',
        )
        self.client.logout()
        self.client.login(username='pharma1', password=self.password)
        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk,
            'type_mouvement': 'ENTREE',
            'quantite': 30,
            'date_expiration': '2028-01-01',
            'motif': 'Réapprovisionnement',
        })
        self.assertRedirects(response, reverse('historique_mouvements'))
        entree = JournalAudit.objects.get(action=JournalAudit.Action.MOUVEMENT_STOCK)
        self.assertIn('Ibuprofène', entree.cible)
        self.assertIn('30', entree.details)
        self.assertEqual(entree.role, 'Pharmacien')

    def test_mouvement_entree_sans_date_expiration_valide_refuse_proprement(self):
        medicament = Medicament.objects.create(
            nom='Ibuprofène', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='800',
        )
        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk,
            'type_mouvement': 'ENTREE',
            'quantite': 30,
            'date_expiration': 'pas-une-date',
            'motif': 'Réapprovisionnement',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'date')
        medicament.refresh_from_db()
        self.assertEqual(medicament.quantite_stock, 10)

    def test_mouvement_avec_type_invalide_refuse_proprement(self):
        medicament = Medicament.objects.create(
            nom='Ibuprofène', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='800',
        )
        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk,
            'type_mouvement': 'AUTRE_CHOSE',
            'quantite': 3,
            'motif': 'test',
        })
        self.assertEqual(response.status_code, 200)
        medicament.refresh_from_db()
        self.assertEqual(medicament.quantite_stock, 10)


class JournalAuditVenteTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=100,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='caissier1', password=self.password)

    def test_vente_est_journalisee(self):
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': 'Jean Dupont',
            'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['2'],
        })
        self.assertEqual(response.status_code, 302)
        entree = JournalAudit.objects.get(action=JournalAudit.Action.VENTE)
        self.assertEqual(entree.utilisateur, self.caissier)
        self.assertIn('2000', entree.details)
        self.assertIn('Espèces', entree.details)


class VenteGestionTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='caissier1', password=self.password)

    def test_vendeur_est_toujours_utilisateur_connecte(self):
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': Vente.ModePaiement.MOBILE_MONEY,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['1'],
        })
        vente = Vente.objects.get()
        self.assertEqual(vente.vendeur, self.caissier)
        self.assertEqual(vente.mode_paiement, Vente.ModePaiement.MOBILE_MONEY)

    def test_numero_facture_genere_et_unique(self):
        for _ in range(2):
            self.medicament.quantite_stock = 10
            self.medicament.save(update_fields=['quantite_stock'])
            self.client.post(reverse('nouvelle_vente'), {
                'patient': '',
                'mode_paiement': Vente.ModePaiement.ESPECES,
                'medicament_id': [str(self.medicament.pk)],
                'quantite': ['1'],
            })
        numeros = list(Vente.objects.values_list('numero_facture', flat=True))
        self.assertEqual(len(numeros), len(set(numeros)))
        self.assertTrue(all(n.startswith('FAC-') for n in numeros))

    def test_mode_paiement_invalide_refuse(self):
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': 'BITCOIN',
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['1'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Vente.objects.exists())

    def test_vente_refusee_si_stock_insuffisant(self):
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['999'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Stock insuffisant')
        self.assertFalse(Vente.objects.exists())
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 10)

    def test_vente_decremente_le_stock(self):
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': Vente.ModePaiement.CREDIT,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['3'],
        })
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 7)


class ConcurrenceVenteTests(TransactionTestCase):
    """Vérifie que select_for_update() empêche deux ventes concurrentes de survendre
    la dernière unité en stock (protection contre le stock négatif en concurrence réelle)."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.caissier1 = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.caissier2 = _creer_utilisateur('caissier2', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Rare')
        self.medicament = Medicament.objects.create(
            nom='DerniereDose', categorie=self.categorie, quantite_stock=1,
            date_expiration='2027-01-01', prix_unitaire='100',
        )

    def test_deux_ventes_concurrentes_sur_le_dernier_stock(self):
        resultats = {}

        def vendre(username):
            try:
                client = Client()
                client.login(username=username, password=self.password)
                response = client.post(reverse('nouvelle_vente'), {
                    'patient': '',
                    'mode_paiement': Vente.ModePaiement.ESPECES,
                    'medicament_id': [str(self.medicament.pk)],
                    'quantite': ['1'],
                })
                resultats[username] = response.status_code
            finally:
                connection.close()

        t1 = threading.Thread(target=vendre, args=('caissier1',))
        t2 = threading.Thread(target=vendre, args=('caissier2',))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 0)
        self.assertEqual(Vente.objects.count(), 1)
        # Une vente aboutit (redirection 302), l'autre échoue proprement (200, stock insuffisant).
        self.assertEqual(sorted(resultats.values()), [200, 302])


class ConcurrenceMouvementStockTests(TransactionTestCase):
    """Même garantie que ConcurrenceVenteTests, pour deux sorties de stock manuelles concurrentes."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.pharmacien1 = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.pharmacien2 = _creer_utilisateur('pharma2', 'Pharmacien', self.password)
        self.categorie = Categorie.objects.create(nom='Rare')
        self.medicament = Medicament.objects.create(
            nom='DerniereDose', categorie=self.categorie, quantite_stock=1,
            date_expiration='2027-01-01', prix_unitaire='100',
        )

    def test_deux_sorties_concurrentes_sur_le_dernier_stock(self):
        resultats = {}

        def sortir(username):
            try:
                client = Client()
                client.login(username=username, password=self.password)
                response = client.post(reverse('enregistrer_mouvement'), {
                    'medicament': self.medicament.pk,
                    'type_mouvement': 'SORTIE',
                    'quantite': 1,
                    'motif': 'Test concurrence',
                })
                resultats[username] = response.status_code
            finally:
                connection.close()

        t1 = threading.Thread(target=sortir, args=('pharma1',))
        t2 = threading.Thread(target=sortir, args=('pharma2',))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 0)
        self.assertEqual(sorted(resultats.values()), [200, 302])


class JournalAuditGestionUtilisateursTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.client.login(username='admin1', password=self.password)

    def test_creation_utilisateur_est_journalisee(self):
        self.client.post(reverse('creer_utilisateur'), {
            'first_name': 'Jean',
            'last_name': 'Kamga',
            'username': 'pharma_new',
            'password1': 'Zt7#nQpL9!wR',
            'password2': 'Zt7#nQpL9!wR',
            'role': 'Pharmacien',
        })
        entree = JournalAudit.objects.get(action=JournalAudit.Action.CREATION_UTILISATEUR)
        self.assertIn('pharma_new', entree.cible)

    def test_desactivation_utilisateur_est_journalisee(self):
        cible = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.client.post(reverse('toggler_utilisateur', args=[cible.pk]))
        entree = JournalAudit.objects.get(action=JournalAudit.Action.DESACTIVATION_UTILISATEUR)
        self.assertIn('caissier1', entree.cible)


class JournalAuditVueTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)

    def test_journal_audit_reserve_a_admin(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('journal_audit'))
        self.assertEqual(response.status_code, 403)

    def test_journal_audit_accessible_a_admin(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('journal_audit'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Journal d'Audit")

    def test_filtre_par_action(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('journal_audit'), {'action': JournalAudit.Action.CONNEXION})
        self.assertEqual(response.status_code, 200)
        for entree in response.context['page_obj']:
            self.assertEqual(entree.action, JournalAudit.Action.CONNEXION)


class AnnulationVenteTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['4'],
        })
        self.vente = Vente.objects.get()
        self.medicament.refresh_from_db()
        self.client.logout()

    def test_annulation_reservee_a_admin(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('annuler_vente', args=[self.vente.pk]))
        self.assertEqual(response.status_code, 403)

    def test_get_affiche_le_formulaire_de_confirmation(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('annuler_vente', args=[self.vente.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Annuler une Vente')

    def test_motif_obligatoire(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {'motif': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'motif')
        self.vente.refresh_from_db()
        self.assertEqual(self.vente.statut, Vente.Statut.VALIDEE)

    def test_annulation_restaure_le_stock_et_trace_qui_quand_pourquoi(self):
        stock_avant = self.medicament.quantite_stock
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {
            'motif': 'Erreur de saisie du caissier',
        })
        self.assertRedirects(response, reverse('historique_ventes'))

        self.vente.refresh_from_db()
        self.assertEqual(self.vente.statut, Vente.Statut.ANNULEE)
        self.assertEqual(self.vente.motif_annulation, 'Erreur de saisie du caissier')
        self.assertEqual(self.vente.annule_par, self.admin)
        self.assertIsNotNone(self.vente.date_annulation)

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, stock_avant + 4)

        entree = JournalAudit.objects.get(action=JournalAudit.Action.ANNULATION_VENTE)
        self.assertEqual(entree.utilisateur, self.admin)
        self.assertIn('Erreur de saisie', entree.details)

    def test_double_annulation_ne_restaure_pas_deux_fois_le_stock(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {'motif': 'Premier motif'})
        stock_apres_premiere_annulation = Medicament.objects.get(pk=self.medicament.pk).quantite_stock

        response = self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {'motif': 'Deuxième tentative'})
        self.assertRedirects(response, reverse('historique_ventes'))

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, stock_apres_premiere_annulation)
        self.vente.refresh_from_db()
        self.assertEqual(self.vente.motif_annulation, 'Premier motif')

    def test_vente_annulee_exclue_du_chiffre_affaires(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {'motif': 'Test'})

        response = self.client.get(reverse('historique_ventes'))
        self.assertEqual(response.context['chiffre_affaires'], 0)
        self.assertEqual(response.context['total_ventes'], 1)


class ConcurrenceAnnulationVenteTests(TransactionTestCase):
    """Deux annulations concurrentes de la même vente ne doivent restaurer le stock qu'une fois."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin1 = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.admin2 = _creer_utilisateur('admin2', 'Administrateur', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        client = Client()
        client.login(username='caissier1', password=self.password)
        client.post(reverse('nouvelle_vente'), {
            'patient': '',
            'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)],
            'quantite': ['4'],
        })
        self.vente = Vente.objects.get()
        connection.close()

    def test_deux_annulations_concurrentes_de_la_meme_vente(self):
        resultats = {}

        def annuler(username):
            try:
                client = Client()
                client.login(username=username, password=self.password)
                response = client.post(reverse('annuler_vente', args=[self.vente.pk]), {
                    'motif': f'Annulation par {username}',
                })
                resultats[username] = response.status_code
            finally:
                connection.close()

        t1 = threading.Thread(target=annuler, args=('admin1',))
        t2 = threading.Thread(target=annuler, args=('admin2',))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 10)
        self.vente.refresh_from_db()
        self.assertEqual(self.vente.statut, Vente.Statut.ANNULEE)


class HistoriqueVentesRechercheTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.pharmacien = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.categorie = Categorie.objects.create(nom='Test')
        self.doliprane = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=100,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.amoxicilline = Medicament.objects.create(
            nom='Amoxicilline', categorie=self.categorie, quantite_stock=100,
            date_expiration='2027-01-01', prix_unitaire='2000',
        )

        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.doliprane.pk)], 'quantite': ['1'],
        })
        self.client.logout()

        self.client.login(username='pharma1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.MOBILE_MONEY,
            'medicament_id': [str(self.amoxicilline.pk)], 'quantite': ['1'],
        })
        self.client.logout()

        self.vente_ancienne, self.vente_recente = Vente.objects.order_by('pk')
        # Recule la première vente de deux ans pour tester les filtres de période.
        Vente.objects.filter(pk=self.vente_ancienne.pk).update(
            date_vente=timezone.now().replace(year=timezone.now().year - 2)
        )
        self.vente_ancienne.refresh_from_db()
        self.vente_recente.refresh_from_db()

        self.client.login(username='caissier1', password=self.password)

    def test_recherche_par_numero_facture(self):
        response = self.client.get(reverse('historique_ventes'), {
            'numero_facture': self.vente_recente.numero_facture,
        })
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_filtre_par_vendeur(self):
        response = self.client.get(reverse('historique_ventes'), {'vendeur': self.pharmacien.pk})
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_filtre_par_medicament(self):
        response = self.client.get(reverse('historique_ventes'), {'medicament': self.amoxicilline.pk})
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_filtre_par_mode_paiement(self):
        response = self.client.get(reverse('historique_ventes'), {
            'mode_paiement': Vente.ModePaiement.MOBILE_MONEY,
        })
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_filtre_par_date_precise(self):
        response = self.client.get(reverse('historique_ventes'), {
            'date': self.vente_recente.date_vente.date().isoformat(),
        })
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_filtre_periode_annee_exclut_la_vente_ancienne(self):
        response = self.client.get(reverse('historique_ventes'), {'periode': 'annee'})
        resultats = list(response.context['page_obj'])
        self.assertEqual(resultats, [self.vente_recente])

    def test_sans_filtre_affiche_toutes_les_ventes(self):
        response = self.client.get(reverse('historique_ventes'))
        self.assertEqual(response.context['total_ventes'], 2)

    def test_filtre_sans_resultat_affiche_message_adapte(self):
        response = self.client.get(reverse('historique_ventes'), {'numero_facture': 'INEXISTANT'})
        self.assertContains(response, 'Aucune vente ne correspond à ces critères')


class DashboardTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Test')

        today = timezone.now().date()
        self.med_perime = Medicament.objects.create(
            nom='Perime', categorie=self.categorie, quantite_stock=5,
            date_expiration=today - datetime.timedelta(days=5), prix_unitaire='100',
        )
        self.med_proche = Medicament.objects.create(
            nom='ProchePeremption', categorie=self.categorie, quantite_stock=5,
            date_expiration=today + datetime.timedelta(days=10), prix_unitaire='100',
        )
        self.med_lointain = Medicament.objects.create(
            nom='Lointain', categorie=self.categorie, quantite_stock=5,
            date_expiration=today + datetime.timedelta(days=200), prix_unitaire='100',
        )

    def test_medicament_perime_absent_des_proches_peremption(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('dashboard'))
        self.assertNotIn(self.med_perime, list(response.context['proches_peremption']))
        self.assertEqual(response.context['expires_count'], 1)

    def test_medicament_proche_peremption_detecte(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('dashboard'))
        proches = list(response.context['proches_peremption'])
        self.assertIn(self.med_proche, proches)
        self.assertNotIn(self.med_lointain, proches)
        self.assertEqual(response.context['proches_peremption_count'], 1)

    def test_ca_mois_et_ca_jour_excluent_les_ventes_annulees(self):
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.med_proche.pk)], 'quantite': ['1'],
        })
        vente = Vente.objects.get()
        self.client.logout()

        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('annuler_vente', args=[vente.pk]), {'motif': 'Test'})

        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['ca_jour'], 0)
        self.assertEqual(response.context['ca_mois'], 0)
        self.assertEqual(response.context['nb_ventes_jour'], 0)

    def test_repartition_paiements_regroupe_par_mode(self):
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.med_proche.pk)], 'quantite': ['1'],
        })
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.med_lointain.pk)], 'quantite': ['1'],
        })
        self.client.logout()

        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('dashboard'))
        repartition = {ligne['mode_paiement']: ligne for ligne in response.context['repartition_paiements']}
        self.assertEqual(repartition[Vente.ModePaiement.ESPECES]['nombre'], 2)
        self.assertEqual(repartition[Vente.ModePaiement.ESPECES]['total'], 200)

    def test_derniere_connexion_et_dernier_paiement_affiches(self):
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.MOBILE_MONEY,
            'medicament_id': [str(self.med_proche.pk)], 'quantite': ['1'],
        })
        self.client.logout()

        # self.client.login() court-circuite login_view (donc n'écrit aucune entrée
        # d'audit) : on passe ici par un vrai POST pour tester "dernière connexion".
        self.client.post(reverse('login'), {'username': 'admin1', 'password': self.password})
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.context['derniere_connexion'].nom_utilisateur, self.admin.get_full_name())
        self.assertEqual(response.context['derniere_vente'].mode_paiement, Vente.ModePaiement.MOBILE_MONEY)


class ModifierMedicamentTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.autre_categorie = Categorie.objects.create(nom='Antibiotiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', molecule='Paracétamol', categorie=self.categorie, quantite_stock=42,
            seuil_alerte=5, date_expiration='2027-01-01', prix_unitaire='1000',
        )

    def test_modification_reservee_a_admin(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('modifier_medicament', args=[self.medicament.pk]))
        self.assertEqual(response.status_code, 403)

    def test_get_preremplit_le_formulaire(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('modifier_medicament', args=[self.medicament.pk]))
        self.assertContains(response, 'value="Doliprane"')
        self.assertContains(response, '42 unité')

    def test_post_modifie_les_champs(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('modifier_medicament', args=[self.medicament.pk]), {
            'nom': 'Doliprane 1000mg',
            'molecule': 'Paracétamol',
            'categorie': self.autre_categorie.pk,
            'seuil_alerte': 15,
            'date_expiration': '2028-06-01',
            'prix_unitaire': '1200',
        })
        self.assertRedirects(response, reverse('liste_medicaments'))
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.nom, 'Doliprane 1000mg')
        self.assertEqual(self.medicament.categorie, self.autre_categorie)
        self.assertEqual(self.medicament.seuil_alerte, 15)
        self.assertEqual(str(self.medicament.prix_unitaire), '1200.00')

    def test_quantite_stock_non_modifiable_via_ce_formulaire(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('modifier_medicament', args=[self.medicament.pk]), {
            'nom': 'Doliprane',
            'molecule': 'Paracétamol',
            'categorie': self.categorie.pk,
            'seuil_alerte': 5,
            'date_expiration': '2027-01-01',
            'prix_unitaire': '1000',
            'quantite_stock': 999999,
        })
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 42)

    def test_modification_est_journalisee(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('modifier_medicament', args=[self.medicament.pk]), {
            'nom': 'Doliprane Fort',
            'molecule': 'Paracétamol',
            'categorie': self.categorie.pk,
            'seuil_alerte': 5,
            'date_expiration': '2027-01-01',
            'prix_unitaire': '1000',
        })
        entree = JournalAudit.objects.get(action=JournalAudit.Action.MODIFICATION_MEDICAMENT)
        self.assertIn('Doliprane Fort', entree.cible)
        self.assertEqual(entree.role, 'Administrateur')

    def test_champs_obligatoires_manquants_refuse(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('modifier_medicament', args=[self.medicament.pk]), {
            'nom': '',
            'categorie': self.categorie.pk,
            'seuil_alerte': 5,
            'date_expiration': '2027-01-01',
            'prix_unitaire': '1000',
        })
        self.assertEqual(response.status_code, 200)
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.nom, 'Doliprane')

    def test_prix_unitaire_invalide_refuse_proprement(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('modifier_medicament', args=[self.medicament.pk]), {
            'nom': 'Doliprane', 'molecule': 'Paracétamol', 'categorie': self.categorie.pk,
            'seuil_alerte': 5, 'prix_unitaire': 'gratuit',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'prix')
        self.medicament.refresh_from_db()
        self.assertEqual(str(self.medicament.prix_unitaire), '1000.00')

    def test_ajout_avec_date_invalide_ne_plante_pas(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('ajouter_medicament'), {
            'nom': 'Test', 'categorie': self.categorie.pk, 'quantite_stock': 1,
            'seuil_alerte': 5, 'date_expiration': 'invalide', 'prix_unitaire': '100',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Medicament.objects.filter(nom='Test').exists())


class SuppressionMedicamentSecuriteTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.categorie = Categorie.objects.create(nom='Test')
        self.medicament = Medicament.objects.create(
            nom='ASupprimer', categorie=self.categorie, quantite_stock=1,
            date_expiration='2027-01-01', prix_unitaire='100',
        )
        self.client.login(username='admin1', password=self.password)

    def test_suppression_via_get_refusee(self):
        response = self.client.get(reverse('supprimer_medicament', args=[self.medicament.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Medicament.objects.filter(pk=self.medicament.pk).exists())

    def test_bouton_supprimer_est_bien_un_formulaire_post(self):
        response = self.client.get(reverse('liste_medicaments'))
        self.assertContains(response, f'action="/medicament/supprimer/{self.medicament.pk}/"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_suppression_possible_meme_si_un_lot_a_ete_vendu(self):
        """Régression : un lot déjà consommé par une vente (LigneVenteLot) ne doit pas
        empêcher la suppression du médicament (le FK LigneVenteLot -> LotStock doit
        cascader, pas protéger, sinon la suppression lève ProtectedError)."""
        caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.client.logout()
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['1'],
        })
        self.assertTrue(LigneVenteLot.objects.exists())

        self.client.logout()
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('supprimer_medicament', args=[self.medicament.pk]))
        self.assertRedirects(response, reverse('liste_medicaments'))
        self.assertFalse(Medicament.objects.filter(pk=self.medicament.pk).exists())


class VenteFormXSSTests(TestCase):
    """Vérifie que la liste des médicaments injectée en JS dans nouvelle_vente est
    échappée via `json_script` et ne permet pas de sortir de la balise <script>."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Test')
        Medicament.objects.create(
            nom='Doliprane</script><script>alert(1)</script>',
            categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='100',
        )
        self.client.login(username='caissier1', password=self.password)

    def test_nom_medicament_ne_casse_pas_la_balise_script(self):
        response = self.client.get(reverse('nouvelle_vente'))
        contenu = response.content.decode()
        self.assertNotIn('</script><script>alert(1)</script>', contenu)
        self.assertIn('\\u003C/script\\u003E', contenu)


class HistoriqueVentesFiltresCombinesTests(TestCase):
    """Régression : les boutons de raccourci de période ne doivent pas écraser
    silencieusement les autres filtres de recherche déjà actifs."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.client.login(username='admin1', password=self.password)

    def test_les_liens_de_periode_conservent_le_filtre_vendeur(self):
        response = self.client.get(reverse('historique_ventes'), {'vendeur': str(self.admin.pk)})
        contenu = response.content.decode()
        self.assertIn(f'vendeur={self.admin.pk}', contenu)
        # Le lien "Aujourd'hui" doit combiner periode=jour ET le filtre vendeur actif.
        self.assertRegex(contenu, r'vendeur=' + str(self.admin.pk) + r'[^"]*periode=jour')

    def test_les_liens_de_periode_conservent_la_recherche_facture(self):
        response = self.client.get(reverse('historique_ventes'), {'numero_facture': 'FAC-TEST'})
        contenu = response.content.decode()
        self.assertRegex(contenu, r'numero_facture=FAC-TEST[^"]*periode=mois')


class SmokeTestToutesLesPages(TestCase):
    """Visite chaque page de l'application avec des données réelles (médicament,
    vente, mouvement, annulation, audit) pour détecter une éventuelle erreur de
    rendu de template qui ne se manifeste qu'avec du contenu non vide."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.pharmacien = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)

        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', molecule='Paracétamol', categorie=self.categorie,
            quantite_stock=50, seuil_alerte=5, date_expiration='2027-01-01', prix_unitaire='1000',
        )

        # Une vente validée...
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': 'Patient Test', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['2'],
        })
        self.vente_validee = Vente.objects.get()

        # ... et une vente annulée, pour couvrir les deux branches d'affichage.
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.MOBILE_MONEY,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['1'],
        })
        self.vente_annulee = Vente.objects.exclude(pk=self.vente_validee.pk).get()
        self.client.logout()

        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('annuler_vente', args=[self.vente_annulee.pk]), {'motif': 'Test smoke'})

        # Un mouvement de stock manuel.
        self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 10, 'date_expiration': '2028-01-01', 'motif': 'Réappro test',
        })

    def _verifier_get(self, nom_url, args=None, statut_attendu=200, **get_params):
        url = reverse(nom_url, args=args) if args else reverse(nom_url)
        response = self.client.get(url, get_params)
        self.assertEqual(
            response.status_code, statut_attendu,
            f"{nom_url} a répondu {response.status_code} au lieu de {statut_attendu}",
        )
        return response

    def test_pages_accessibles_a_tous_les_roles(self):
        for username in ('admin1', 'pharma1', 'caissier1'):
            self.client.logout()
            self.client.login(username=username, password=self.password)
            self._verifier_get('dashboard')
            self._verifier_get('liste_medicaments')
            self._verifier_get('historique_mouvements')
            self._verifier_get('nouvelle_vente')
            self._verifier_get('ticket_vente', args=[self.vente_validee.pk])
            self._verifier_get('ticket_vente', args=[self.vente_annulee.pk])
            self._verifier_get('historique_ventes')

    def test_pages_historique_ventes_avec_chaque_filtre(self):
        self.client.login(username='admin1', password=self.password)
        self._verifier_get('historique_ventes', numero_facture=self.vente_validee.numero_facture)
        self._verifier_get('historique_ventes', vendeur=self.caissier.pk)
        self._verifier_get('historique_ventes', medicament=self.medicament.pk)
        self._verifier_get('historique_ventes', mode_paiement=Vente.ModePaiement.ESPECES)
        self._verifier_get('historique_ventes', date=str(timezone.now().date()))
        for periode in ('jour', 'semaine', 'mois', 'annee'):
            self._verifier_get('historique_ventes', periode=periode)

    def test_pages_reservees_admin(self):
        self.client.login(username='admin1', password=self.password)
        self._verifier_get('ajouter_medicament')
        self._verifier_get('modifier_medicament', args=[self.medicament.pk])
        self._verifier_get('enregistrer_mouvement')
        self._verifier_get('lots_perimes')
        self._verifier_get('annuler_vente', args=[self.vente_validee.pk])
        self._verifier_get('liste_utilisateurs')
        self._verifier_get('creer_utilisateur')
        self._verifier_get('modifier_utilisateur', args=[self.pharmacien.pk])
        self._verifier_get('reinitialiser_mot_de_passe', args=[self.pharmacien.pk])
        self._verifier_get('journal_audit')
        for action in JournalAudit.Action.values:
            self._verifier_get('journal_audit', action=action)
        for periode in ('jour', 'semaine', 'mois', 'annee'):
            self._verifier_get('journal_audit', periode=periode)


class RechercheMedicamentsTests(TestCase):
    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.antibiotiques = Categorie.objects.create(nom='Antibiotiques')
        self.antalgiques = Categorie.objects.create(nom='Antalgiques')
        Medicament.objects.create(
            nom='Amoxicilline', molecule='Amoxicilline trihydrate', categorie=self.antibiotiques,
            quantite_stock=10, date_expiration='2027-01-01', prix_unitaire='1000',
        )
        Medicament.objects.create(
            nom='Doliprane', molecule='Paracétamol', categorie=self.antalgiques,
            quantite_stock=10, date_expiration='2027-01-01', prix_unitaire='500',
        )
        self.client.login(username='admin1', password=self.password)

    def test_recherche_par_nom(self):
        response = self.client.get(reverse('liste_medicaments'), {'q': 'amoxi'})
        noms = [m.nom for m in response.context['medicaments']]
        self.assertEqual(noms, ['Amoxicilline'])

    def test_recherche_par_molecule(self):
        response = self.client.get(reverse('liste_medicaments'), {'q': 'paracétamol'})
        noms = [m.nom for m in response.context['medicaments']]
        self.assertEqual(noms, ['Doliprane'])

    def test_filtre_par_categorie(self):
        response = self.client.get(reverse('liste_medicaments'), {'categorie': self.antalgiques.pk})
        noms = [m.nom for m in response.context['medicaments']]
        self.assertEqual(noms, ['Doliprane'])

    def test_recherche_sans_resultat(self):
        response = self.client.get(reverse('liste_medicaments'), {'q': 'inexistant'})
        self.assertContains(response, 'Aucun médicament ne correspond')

    def test_sans_filtre_affiche_tout(self):
        response = self.client.get(reverse('liste_medicaments'))
        self.assertEqual(len(response.context['medicaments']), 2)


class LotStockFefoTests(TestCase):
    """Vérifie que les entrées de stock créent des lots avec leur propre date de
    péremption, et que les sorties (mouvement manuel ou vente) consomment d'abord
    le lot qui périme le plus tôt (FEFO)."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='admin1', password=self.password)

    def _entree(self, quantite, date_expiration):
        return self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk,
            'type_mouvement': 'ENTREE',
            'quantite': quantite,
            'date_expiration': date_expiration,
            'motif': 'Réappro test',
        })

    def test_entree_cree_un_lot_avec_sa_propre_peremption(self):
        self._entree(20, '2027-06-01')
        lot = LotStock.objects.get(medicament=self.medicament)
        self.assertEqual(lot.quantite_restante, 20)
        self.assertEqual(str(lot.date_expiration), '2027-06-01')
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 20)
        self.assertEqual(str(self.medicament.date_expiration), '2027-06-01')

    def test_date_expiration_medicament_suit_le_lot_le_plus_proche(self):
        self._entree(10, '2028-01-01')
        self._entree(10, '2027-03-01')  # périme plus tôt que le premier lot
        self.medicament.refresh_from_db()
        self.assertEqual(str(self.medicament.date_expiration), '2027-03-01')

    def test_sortie_manuelle_consomme_le_lot_qui_perime_en_premier(self):
        lot_lointain = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration='2028-01-01',
        )
        self._entree(10, '2027-03-01')
        lot_proche = LotStock.objects.get(date_expiration='2027-03-01')
        self.medicament.refresh_from_db()

        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk,
            'type_mouvement': 'SORTIE',
            'quantite': 5,
            'motif': 'Test FEFO',
        })
        self.assertRedirects(response, reverse('historique_mouvements'))

        lot_proche.refresh_from_db()
        lot_lointain.refresh_from_db()
        self.assertEqual(lot_proche.quantite_restante, 5)
        self.assertEqual(lot_lointain.quantite_restante, 10)

    def test_sortie_repartie_sur_plusieurs_lots_si_le_premier_ne_suffit_pas(self):
        self._entree(5, '2027-03-01')
        self._entree(10, '2028-01-01')
        lot_proche = LotStock.objects.get(date_expiration='2027-03-01')
        lot_lointain = LotStock.objects.get(date_expiration='2028-01-01')

        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk,
            'type_mouvement': 'SORTIE',
            'quantite': 8,
            'motif': 'Test FEFO multi-lots',
        })
        self.assertRedirects(response, reverse('historique_mouvements'))

        lot_proche.refresh_from_db()
        lot_lointain.refresh_from_db()
        self.assertEqual(lot_proche.quantite_restante, 0)
        self.assertEqual(lot_lointain.quantite_restante, 7)
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 7)
        # Le lot proche est épuisé : la péremption affichée bascule sur le lot restant.
        self.assertEqual(str(self.medicament.date_expiration), '2028-01-01')

    def test_vente_consomme_le_lot_qui_perime_en_premier(self):
        self._entree(5, '2027-03-01')
        self._entree(10, '2028-01-01')
        lot_proche = LotStock.objects.get(date_expiration='2027-03-01')
        lot_lointain = LotStock.objects.get(date_expiration='2028-01-01')

        self.client.logout()
        self.client.login(username='caissier1', password=self.password)
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['8'],
        })
        self.assertEqual(response.status_code, 302)

        lot_proche.refresh_from_db()
        lot_lointain.refresh_from_db()
        self.assertEqual(lot_proche.quantite_restante, 0)
        self.assertEqual(lot_lointain.quantite_restante, 7)

        ligne_vente = Vente.objects.get().lignes.get()
        consommations = {c.lot_id: c.quantite for c in ligne_vente.lots_consommes.all()}
        self.assertEqual(consommations, {lot_proche.pk: 5, lot_lointain.pk: 3})

    def test_bootstrap_lot_herite_pour_medicament_sans_lot(self):
        """Un médicament créé directement (avant l'introduction des lots, ou en
        fixture de test) sans LotStock associé doit quand même pouvoir être vendu :
        un lot hérité est créé au premier mouvement qui le touche."""
        medicament_legacy = Medicament.objects.create(
            nom='Legacy', categorie=self.categorie, quantite_stock=15,
            date_expiration='2027-09-01', prix_unitaire='200',
        )
        self.assertFalse(LotStock.objects.filter(medicament=medicament_legacy).exists())

        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament_legacy.pk,
            'type_mouvement': 'SORTIE',
            'quantite': 5,
            'motif': 'Sortie sur médicament legacy',
        })
        self.assertRedirects(response, reverse('historique_mouvements'))

        lot = LotStock.objects.get(medicament=medicament_legacy)
        self.assertEqual(lot.quantite_initiale, 15)
        self.assertEqual(lot.quantite_restante, 10)
        self.assertEqual(str(lot.date_expiration), '2027-09-01')
        medicament_legacy.refresh_from_db()
        self.assertEqual(medicament_legacy.quantite_stock, 10)


class LotsPerimesEtAlertesTests(TestCase):
    """Vérifie les trois limites corrigées : l'alerte du dashboard affiche la quantité
    réellement concernée par la fenêtre de péremption (pas le stock total du
    médicament), une vente ne peut jamais consommer un lot déjà périmé, et on ne peut
    pas réceptionner (ni créer un médicament avec) un lot déjà périmé."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='admin1', password=self.password)

    def _entree(self, quantite, date_expiration):
        return self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk,
            'type_mouvement': 'ENTREE',
            'quantite': quantite,
            'date_expiration': date_expiration,
            'motif': 'Réappro test',
        })

    def test_dashboard_affiche_la_quantite_du_lot_proche_pas_le_stock_total(self):
        today = timezone.now().date()
        proche = (today + datetime.timedelta(days=10)).isoformat()
        lointain = (today + datetime.timedelta(days=200)).isoformat()
        self._entree(2, proche)
        self._entree(500, lointain)

        response = self.client.get(reverse('dashboard'))
        [med] = [m for m in response.context['proches_peremption'] if m.pk == self.medicament.pk]
        self.assertEqual(med.quantite_a_risque, 2)
        self.assertContains(response, '2 unité(s) concernée(s)')

    def test_vente_refuse_si_seul_du_stock_perime_est_disponible(self):
        lot_perime = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration=timezone.now().date() - datetime.timedelta(days=5),
        )
        Medicament.objects.filter(pk=self.medicament.pk).update(quantite_stock=10)

        self.client.logout()
        self.client.login(username='caissier1', password=self.password)
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['1'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Stock insuffisant')
        self.assertFalse(Vente.objects.exists())
        lot_perime.refresh_from_db()
        self.assertEqual(lot_perime.quantite_restante, 10)

    def test_mouvement_manuel_peut_ecarter_un_lot_perime(self):
        lot_perime = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration=timezone.now().date() - datetime.timedelta(days=5),
        )
        Medicament.objects.filter(pk=self.medicament.pk).update(quantite_stock=10)

        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk,
            'type_mouvement': 'SORTIE',
            'quantite': 10,
            'motif': 'Destruction stock périmé',
        })
        self.assertRedirects(response, reverse('historique_mouvements'))
        lot_perime.refresh_from_db()
        self.assertEqual(lot_perime.quantite_restante, 0)

    def test_entree_avec_date_deja_perimee_refusee(self):
        hier = (timezone.now().date() - datetime.timedelta(days=1)).isoformat()
        response = self._entree(10, hier)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'passé')
        self.assertFalse(LotStock.objects.filter(medicament=self.medicament).exists())

    def test_ajout_medicament_avec_date_deja_perimee_refuse(self):
        hier = (timezone.now().date() - datetime.timedelta(days=1)).isoformat()
        response = self.client.post(reverse('ajouter_medicament'), {
            'nom': 'Nouveau', 'categorie': self.categorie.pk, 'quantite_stock': 5,
            'seuil_alerte': 5, 'date_expiration': hier, 'prix_unitaire': '100',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'passé')
        self.assertFalse(Medicament.objects.filter(nom='Nouveau').exists())


class NettoyageLotsPerimesTests(TestCase):
    """Vérifie la page de nettoyage des lots périmés : accès réservé, écart d'un lot
    périmé (avec traçabilité), refus d'écarter un lot non périmé ou déjà vide, et
    exactitude du rapport (valeur à risque / valeur déjà perdue)."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.pharmacien = _creer_utilisateur('pharma1', 'Pharmacien', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.lot_perime = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration=timezone.now().date() - datetime.timedelta(days=5),
        )
        Medicament.objects.filter(pk=self.medicament.pk).update(quantite_stock=10)

    def test_page_reservee_a_admin_et_pharmacien(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.get(reverse('lots_perimes'))
        self.assertEqual(response.status_code, 403)

    def test_page_accessible_a_admin_et_pharmacien(self):
        for username in ('admin1', 'pharma1'):
            self.client.login(username=username, password=self.password)
            response = self.client.get(reverse('lots_perimes'))
            self.assertEqual(response.status_code, 200)
            self.client.logout()

    def test_page_liste_le_lot_perime_avec_sa_valeur(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('lots_perimes'))
        self.assertEqual(list(response.context['lots_a_traiter']), [self.lot_perime])
        self.assertEqual(response.context['valeur_a_risque'], 10000)

    def test_ecarter_un_lot_perime_le_vide_et_le_trace(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('lots_perimes'), {'lot_id': self.lot_perime.pk})
        self.assertRedirects(response, reverse('lots_perimes'))

        self.lot_perime.refresh_from_db()
        self.assertEqual(self.lot_perime.quantite_restante, 0)
        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 0)

        mouvement = MouvementStock.objects.get(type_mouvement='PEREMPTION')
        self.assertEqual(mouvement.lot, self.lot_perime)
        self.assertEqual(mouvement.quantite, 10)

        entree = JournalAudit.objects.get(action=JournalAudit.Action.MOUVEMENT_STOCK)
        self.assertIn('Doliprane', entree.cible)
        self.assertIn('10', entree.details)

    def test_rapport_reflete_le_lot_ecarte(self):
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('lots_perimes'), {'lot_id': self.lot_perime.pk})

        response = self.client.get(reverse('lots_perimes'))
        self.assertEqual(list(response.context['lots_a_traiter']), [])
        self.assertEqual(response.context['valeur_a_risque'], 0)
        self.assertEqual(response.context['valeur_perdue'], 10000)
        self.assertEqual(list(response.context['historique_peremptions']).__len__(), 1)

    def test_refuse_d_ecarter_un_lot_non_perime(self):
        lot_valide = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=5, quantite_restante=5,
            date_expiration=timezone.now().date() + datetime.timedelta(days=30),
        )
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('lots_perimes'), {'lot_id': lot_valide.pk})
        self.assertRedirects(response, reverse('lots_perimes'))

        lot_valide.refresh_from_db()
        self.assertEqual(lot_valide.quantite_restante, 5)
        self.assertFalse(MouvementStock.objects.filter(type_mouvement='PEREMPTION').exists())

    def test_refuse_d_ecarter_un_lot_deja_vide(self):
        lot_vide = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=5, quantite_restante=0,
            date_expiration=timezone.now().date() - datetime.timedelta(days=1),
        )
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('lots_perimes'), {'lot_id': lot_vide.pk})
        self.assertRedirects(response, reverse('lots_perimes'))
        self.assertFalse(MouvementStock.objects.filter(type_mouvement='PEREMPTION').exists())

    def test_valeur_utilise_le_prix_d_achat_du_lot_si_renseigne(self):
        """Le prix d'achat figé sur le lot doit primer sur le prix de vente courant du
        médicament pour valoriser une perte — même si ce dernier a changé depuis."""
        self.lot_perime.prix_achat = Decimal('700')
        self.lot_perime.save(update_fields=['prix_achat'])
        Medicament.objects.filter(pk=self.medicament.pk).update(prix_unitaire='1500')

        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('lots_perimes'))
        self.assertEqual(response.context['valeur_a_risque'], 7000)

        self.client.post(reverse('lots_perimes'), {'lot_id': self.lot_perime.pk})
        response = self.client.get(reverse('lots_perimes'))
        self.assertEqual(response.context['valeur_perdue'], 7000)


class PrixAchatLotTests(TestCase):
    """Vérifie que le prix d'achat (optionnel) saisi à la réception d'un lot est bien
    enregistré, aussi bien via un mouvement d'entrée que via la création initiale
    d'un médicament."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.client.login(username='admin1', password=self.password)

    def test_entree_avec_prix_achat_est_enregistre_sur_le_lot(self):
        medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 10, 'date_expiration': '2028-01-01', 'prix_achat': '650',
            'motif': 'Réappro test',
        })
        lot = LotStock.objects.get(medicament=medicament)
        self.assertEqual(lot.prix_achat, Decimal('650'))

    def test_entree_sans_prix_achat_le_laisse_vide(self):
        medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 10, 'date_expiration': '2028-01-01',
            'motif': 'Réappro test',
        })
        lot = LotStock.objects.get(medicament=medicament)
        self.assertIsNone(lot.prix_achat)

    def test_ajout_medicament_avec_prix_achat_initial(self):
        self.client.post(reverse('ajouter_medicament'), {
            'nom': 'Amoxicilline', 'categorie': self.categorie.pk, 'quantite_stock': 20,
            'seuil_alerte': 5, 'date_expiration': '2028-01-01', 'prix_unitaire': '1200',
            'prix_achat': '900',
        })
        medicament = Medicament.objects.get(nom='Amoxicilline')
        lot = LotStock.objects.get(medicament=medicament)
        self.assertEqual(lot.prix_achat, Decimal('900'))

    def test_prix_achat_invalide_refuse_proprement(self):
        medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 10, 'date_expiration': '2028-01-01', 'prix_achat': 'gratuit',
            'motif': 'Réappro test',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(LotStock.objects.filter(medicament=medicament).exists())


class HistoriqueMouvementsCompteursTests(TestCase):
    """Régression : le comptage par type de mouvement (entrées/sorties/péremptions)
    doit rester correct même groupé en une seule requête — un bug classique de Django
    consiste à laisser le tri hérité s'ajouter au GROUP BY et fausser les comptes."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.categorie = Categorie.objects.create(nom='Test')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='admin1', password=self.password)

    def test_compteurs_corrects_avec_plusieurs_mouvements_du_meme_type(self):
        for _ in range(3):
            self.client.post(reverse('enregistrer_mouvement'), {
                'medicament': self.medicament.pk, 'type_mouvement': 'ENTREE',
                'quantite': 5, 'date_expiration': '2028-01-01', 'motif': 'Réappro',
            })
        for _ in range(2):
            self.client.post(reverse('enregistrer_mouvement'), {
                'medicament': self.medicament.pk, 'type_mouvement': 'SORTIE',
                'quantite': 1, 'motif': 'Sortie',
            })

        response = self.client.get(reverse('historique_mouvements'))
        self.assertEqual(response.context['total_entrees'], 3)
        self.assertEqual(response.context['total_sorties'], 2)
        self.assertEqual(response.context['total_peremptions'], 0)
        self.assertEqual(response.context['total'], 5)


class QuantiteLotsDansFenetreTests(TestCase):
    """Vérifie que `quantite_lots_dans_fenetre` exploite le cache de
    `prefetch_related('lots')` sans requête supplémentaire (optimisation du dashboard)."""

    def setUp(self):
        categorie = Categorie.objects.create(nom='Test')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        today = timezone.now().date()
        LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=2, quantite_restante=2,
            date_expiration=today + datetime.timedelta(days=10),
        )
        LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=500, quantite_restante=500,
            date_expiration=today + datetime.timedelta(days=200),
        )
        self.today = today

    def test_ne_declenche_aucune_requete_supplementaire_avec_prefetch(self):
        medicament = Medicament.objects.prefetch_related('lots').get(pk=self.medicament.pk)
        with self.assertNumQueries(0):
            quantite = quantite_lots_dans_fenetre(
                medicament, date_min=self.today, date_max=self.today + datetime.timedelta(days=30),
            )
        self.assertEqual(quantite, 2)

    def test_fonctionne_aussi_sans_prefetch(self):
        medicament = Medicament.objects.get(pk=self.medicament.pk)
        quantite = quantite_lots_dans_fenetre(
            medicament, date_min=self.today, date_max=self.today + datetime.timedelta(days=30),
        )
        self.assertEqual(quantite, 2)


class SortieLotSpecifiqueTests(TestCase):
    """Un mouvement manuel de sortie doit pouvoir cibler un lot précis (choisi
    manuellement) au lieu de laisser le système choisir automatiquement par FEFO —
    utile pour un lot endommagé, un rappel fournisseur ou une priorité commerciale."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.lot_proche = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration=timezone.now().date() + datetime.timedelta(days=10),
        )
        self.lot_lointain = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=10, quantite_restante=10,
            date_expiration=timezone.now().date() + datetime.timedelta(days=200),
        )
        Medicament.objects.filter(pk=self.medicament.pk).update(quantite_stock=20)
        self.client.login(username='admin1', password=self.password)

    def _sortie(self, quantite, lot_id=None):
        payload = {
            'medicament': self.medicament.pk,
            'type_mouvement': 'SORTIE',
            'quantite': quantite,
            'motif': 'Test lot spécifique',
        }
        if lot_id is not None:
            payload['lot_id'] = lot_id
        return self.client.post(reverse('enregistrer_mouvement'), payload)

    def test_choisir_le_lot_lointain_ignore_l_ordre_fefo(self):
        response = self._sortie(4, lot_id=self.lot_lointain.pk)
        self.assertRedirects(response, reverse('historique_mouvements'))

        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 10)
        self.assertEqual(self.lot_lointain.quantite_restante, 6)

        mouvement = MouvementStock.objects.get(type_mouvement='SORTIE')
        self.assertEqual(mouvement.lot, self.lot_lointain)

    def test_sans_lot_choisi_le_comportement_fefo_est_inchange(self):
        response = self._sortie(4)
        self.assertRedirects(response, reverse('historique_mouvements'))

        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 6)
        self.assertEqual(self.lot_lointain.quantite_restante, 10)

    def test_refuse_si_le_lot_choisi_n_a_pas_assez_de_stock(self):
        """Ne doit pas se rabattre sur l'autre lot : cibler un lot précis signifie
        consommer seulement ce lot, pas compléter ailleurs."""
        response = self._sortie(15, lot_id=self.lot_proche.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Stock insuffisant')

        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 10)
        self.assertEqual(self.lot_lointain.quantite_restante, 10)

    def test_refuse_un_lot_appartenant_a_un_autre_medicament(self):
        autre_medicament = Medicament.objects.create(
            nom='Amoxicilline', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='500',
        )
        lot_autre = LotStock.objects.create(
            medicament=autre_medicament, quantite_initiale=5, quantite_restante=5,
            date_expiration=timezone.now().date() + datetime.timedelta(days=10),
        )
        response = self._sortie(1, lot_id=lot_autre.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "appartient pas")

        lot_autre.refresh_from_db()
        self.assertEqual(lot_autre.quantite_restante, 5)

    def test_lot_id_invalide_ne_plante_pas(self):
        response = self._sortie(1, lot_id='999999')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "existe pas")

    def test_lot_id_non_numerique_ne_plante_pas(self):
        response = self._sortie(1, lot_id='abc')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "existe pas")

    def test_peut_cibler_un_lot_deja_perime(self):
        lot_perime = LotStock.objects.create(
            medicament=self.medicament, quantite_initiale=3, quantite_restante=3,
            date_expiration=timezone.now().date() - datetime.timedelta(days=1),
        )
        Medicament.objects.filter(pk=self.medicament.pk).update(quantite_stock=23)

        response = self._sortie(3, lot_id=lot_perime.pk)
        self.assertRedirects(response, reverse('historique_mouvements'))

        lot_perime.refresh_from_db()
        self.assertEqual(lot_perime.quantite_restante, 0)
        # Les deux autres lots (non ciblés) restent intacts.
        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 10)
        self.assertEqual(self.lot_lointain.quantite_restante, 10)

    def test_selecteur_de_lot_present_dans_le_formulaire(self):
        response = self.client.get(reverse('enregistrer_mouvement'))
        self.assertContains(response, 'id="lotSelect"')
        self.assertContains(response, 'lots-data')


class ParametresMalFormesNePlantentPasTests(TestCase):
    """Régression : un identifiant non numérique dans une requête (champ POST modifié,
    URL de recherche éditée à la main, lien obsolète) ne doit jamais faire planter une
    vue avec une ValueError/TypeError issue de la conversion du filtre ORM — il doit
    être traité comme invalide/absent (404 propre, ou filtre simplement ignoré)."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Test')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=10,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )

    def test_mouvement_avec_medicament_non_numerique_renvoie_404(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': 'abc', 'type_mouvement': 'SORTIE', 'quantite': 1, 'motif': 'test',
        })
        self.assertEqual(response.status_code, 404)

    def test_vente_avec_medicament_id_non_numerique_refusee_proprement(self):
        self.client.login(username='caissier1', password=self.password)
        response = self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': ['abc'], 'quantite': ['1'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Vente.objects.exists())

    def test_lots_perimes_avec_lot_id_non_numerique_refuse_proprement(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('lots_perimes'), {'lot_id': 'abc'})
        self.assertRedirects(response, reverse('lots_perimes'))

    def test_lots_perimes_avec_lot_id_inexistant_refuse_proprement(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('lots_perimes'), {'lot_id': '999999'})
        self.assertRedirects(response, reverse('lots_perimes'))

    def test_historique_ventes_avec_vendeur_non_numerique_ignore_le_filtre(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('historique_ventes'), {'vendeur': 'abc'})
        self.assertEqual(response.status_code, 200)

    def test_historique_ventes_avec_medicament_non_numerique_ignore_le_filtre(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('historique_ventes'), {'medicament': 'abc'})
        self.assertEqual(response.status_code, 200)

    def test_historique_ventes_avec_date_invalide_ignore_le_filtre(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('historique_ventes'), {'date': 'abc'})
        self.assertEqual(response.status_code, 200)

    def test_journal_audit_avec_utilisateur_non_numerique_ignore_le_filtre(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('journal_audit'), {'utilisateur': 'abc'})
        self.assertEqual(response.status_code, 200)

    def test_liste_medicaments_avec_categorie_non_numerique_ignore_le_filtre(self):
        self.client.login(username='admin1', password=self.password)
        response = self.client.get(reverse('liste_medicaments'), {'categorie': 'abc'})
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.medicament, list(response.context['medicaments']))


class AnnulationVenteRestaureLesLotsTests(TestCase):
    """L'annulation d'une vente doit restaurer les quantités dans les lots
    d'origine (traçabilité par lot), pas dans un lot générique."""

    def setUp(self):
        self.password = 'Xk9!mVq2Lp$Zt'
        self.admin = _creer_utilisateur('admin1', 'Administrateur', self.password)
        self.caissier = _creer_utilisateur('caissier1', 'Caissier', self.password)
        self.categorie = Categorie.objects.create(nom='Antalgiques')
        self.medicament = Medicament.objects.create(
            nom='Doliprane', categorie=self.categorie, quantite_stock=0,
            date_expiration='2027-01-01', prix_unitaire='1000',
        )
        self.client.login(username='admin1', password=self.password)
        self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 5, 'date_expiration': '2027-03-01', 'motif': 'Lot proche',
        })
        self.client.post(reverse('enregistrer_mouvement'), {
            'medicament': self.medicament.pk, 'type_mouvement': 'ENTREE',
            'quantite': 10, 'date_expiration': '2028-01-01', 'motif': 'Lot lointain',
        })
        self.lot_proche = LotStock.objects.get(date_expiration='2027-03-01')
        self.lot_lointain = LotStock.objects.get(date_expiration='2028-01-01')

        self.client.logout()
        self.client.login(username='caissier1', password=self.password)
        self.client.post(reverse('nouvelle_vente'), {
            'patient': '', 'mode_paiement': Vente.ModePaiement.ESPECES,
            'medicament_id': [str(self.medicament.pk)], 'quantite': ['8'],
        })
        self.vente = Vente.objects.get()
        self.client.logout()

    def test_annulation_restaure_les_quantites_dans_les_bons_lots(self):
        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 0)
        self.assertEqual(self.lot_lointain.quantite_restante, 7)

        self.client.login(username='admin1', password=self.password)
        response = self.client.post(reverse('annuler_vente', args=[self.vente.pk]), {
            'motif': 'Erreur de saisie',
        })
        self.assertRedirects(response, reverse('historique_ventes'))

        self.lot_proche.refresh_from_db()
        self.lot_lointain.refresh_from_db()
        self.assertEqual(self.lot_proche.quantite_restante, 5)
        self.assertEqual(self.lot_lointain.quantite_restante, 10)

        self.medicament.refresh_from_db()
        self.assertEqual(self.medicament.quantite_stock, 15)
        self.assertEqual(str(self.medicament.date_expiration), '2027-03-01')
