from django.urls import path
from . import views

urlpatterns = [
    path('', views.login_view, name='login'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('inventaire/', views.liste_medicaments, name='liste_medicaments'),
    path('mouvement/nouveau/', views.enregistrer_mouvement, name='enregistrer_mouvement'),
    path('historique/', views.historique_mouvements, name='historique_mouvements'),
    path('medicament/ajouter/', views.ajouter_medicament, name='ajouter_medicament'),
    path('medicament/<int:pk>/modifier/', views.modifier_medicament, name='modifier_medicament'),
    path('medicament/supprimer/<int:pk>/', views.supprimer_medicament, name='supprimer_medicament'),
    path('medicament/<int:pk>/lots/', views.detail_lots, name='detail_lots'),
    path('lots/perimes/', views.lots_perimes, name='lots_perimes'),
    path('logout/', views.logout_view, name='logout'),
    # Ventes
    path('vente/nouvelle/', views.nouvelle_vente, name='nouvelle_vente'),
    path('vente/ticket/<int:pk>/', views.ticket_vente, name='ticket_vente'),
    path('vente/historique/', views.historique_ventes, name='historique_ventes'),
    path('vente/<int:pk>/annuler/', views.annuler_vente, name='annuler_vente'),
    # Gestion des utilisateurs (Administrateur uniquement)
    path('utilisateurs/', views.liste_utilisateurs, name='liste_utilisateurs'),
    path('utilisateurs/creer/', views.creer_utilisateur, name='creer_utilisateur'),
    path('utilisateurs/<int:pk>/modifier/', views.modifier_utilisateur, name='modifier_utilisateur'),
    path('utilisateurs/<int:pk>/reinitialiser-mot-de-passe/', views.reinitialiser_mot_de_passe, name='reinitialiser_mot_de_passe'),
    path('utilisateurs/<int:pk>/basculer/', views.toggler_utilisateur, name='toggler_utilisateur'),
    # Journal d'audit
    path('audit/', views.journal_audit, name='journal_audit'),
]
