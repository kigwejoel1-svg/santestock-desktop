"""Génère un jeu de données de démonstration entièrement fictif (aucune donnée
réelle) pour les builds génériques (GitHub Actions / distribution publique).

À exécuter une fois, contre une base fraîche, puis exporté via `dumpdata` vers
`demo_data.json` (commité au dépôt — contrairement à seed_data.json/db_seed.sqlite3
qui contiennent les vraies données et restent hors de git, voir .gitignore).
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'gestion_stock.settings_desktop')

import django
django.setup()

from django.contrib.auth.models import Group, User
from django.utils import timezone

from stock.lots import ajouter_lot
from stock.models import Categorie, Fournisseur, Medicament
from stock.roles import ADMINISTRATEUR, CAISSIER, PHARMACIEN

today = timezone.now().date()

categories = {
    nom: Categorie.objects.create(nom=nom)
    for nom in [
        'Antibiotiques', 'Antalgiques', 'Antipaludiques',
        'Antihistaminiques', 'Vitamines', 'Consommables Médicaux',
    ]
}

fournisseurs = [
    Fournisseur.objects.create(nom='PharmaDistrib Demo', telephone='+000000001', email='contact@pharmadistrib.demo'),
    Fournisseur.objects.create(nom='MediSupply Demo', telephone='+000000002', email='contact@medisupply.demo'),
]

medicaments_demo = [
    ('Paracétamol 500mg', 'Paracétamol', 'Antalgiques', 200, 15, 500),
    ('Ibuprofène 400mg', 'Ibuprofène', 'Antalgiques', 150, 15, 750),
    ('Amoxicilline 500mg', 'Amoxicilline trihydrate', 'Antibiotiques', 80, 10, 1500),
    ('Azithromycine 250mg', 'Azithromycine', 'Antibiotiques', 40, 10, 2500),
    ('Artéméther/Luméfantrine', "Artéméther + Luméfantrine", 'Antipaludiques', 60, 10, 3000),
    ('Cétirizine 10mg', 'Cétirizine', 'Antihistaminiques', 100, 10, 800),
    ('Oméprazole 20mg', 'Oméprazole', 'Antalgiques', 90, 10, 1200),
    ('Métronidazole 500mg', 'Métronidazole', 'Antibiotiques', 70, 10, 1000),
    ('Ciprofloxacine 500mg', 'Ciprofloxacine', 'Antibiotiques', 8, 10, 1800),
    ('Vitamine C 1000mg', 'Acide ascorbique', 'Vitamines', 120, 15, 600),
    ('Multivitamines', 'Complexe multivitaminé', 'Vitamines', 60, 10, 2000),
    ('Gants latex (boîte)', '', 'Consommables Médicaux', 30, 5, 3500),
    ('Seringues 5ml (boîte)', '', 'Consommables Médicaux', 45, 10, 2800),
    ('Compresses stériles', '', 'Consommables Médicaux', 5, 10, 1500),
    ('Doliprane 1000mg', 'Paracétamol', 'Antalgiques', 110, 15, 900),
    ('Spasfon', 'Phloroglucinol', 'Antalgiques', 3, 10, 1700),
    ('Efferalgan 500mg', 'Paracétamol', 'Antalgiques', 95, 15, 850),
    ('Aspirine 500mg', 'Acide acétylsalicylique', 'Antalgiques', 130, 15, 400),
    ('Vitamine D3', 'Cholécalciférol', 'Vitamines', 55, 10, 1100),
]

for nom, molecule, cat, stock, seuil, prix in medicaments_demo:
    med = Medicament.objects.create(
        nom=nom, molecule=molecule, categorie=categories[cat],
        quantite_stock=0, seuil_alerte=seuil,
        date_expiration=today + datetime.timedelta(days=365),
        prix_unitaire=prix,
    )
    ajouter_lot(
        med, stock, today + datetime.timedelta(days=365),
        fournisseur=fournisseurs[0], motif='Stock initial (démo)',
        prix_achat=round(prix * 0.6, 2),
    )

# Comptes de démonstration : un par rôle, mot de passe simple et documenté
# (données fictives — aucun risque à publier ces identifiants).
DEMO_PASSWORD = 'Demo1234!'
comptes = [
    ('admin', 'Administrateur', 'Démo', ADMINISTRATEUR),
    ('pharmacien', 'Pharmacien', 'Démo', PHARMACIEN),
    ('caissier', 'Caissier', 'Démo', CAISSIER),
]
for username, prenom, nom, role in comptes:
    groupe, _ = Group.objects.get_or_create(name=role)
    user = User.objects.create_user(
        username=username, password=DEMO_PASSWORD,
        first_name=prenom, last_name=nom,
    )
    user.groups.add(groupe)

print(f"Donnees de demo generees : {len(medicaments_demo)} medicaments, {len(comptes)} comptes.")
print(f"Mot de passe demo (identique pour les 3 comptes) : {DEMO_PASSWORD}")
