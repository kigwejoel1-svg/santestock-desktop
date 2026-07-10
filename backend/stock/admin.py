from django.contrib import admin

from .models import JournalAudit


@admin.register(JournalAudit)
class JournalAuditAdmin(admin.ModelAdmin):
    """Journal d'audit en lecture seule : même un superutilisateur ne doit pas pouvoir
    créer, modifier ou supprimer une entrée depuis l'admin Django."""

    list_display = ('date_heure', 'nom_utilisateur', 'role', 'action', 'cible', 'adresse_ip')
    list_filter = ('action', 'role')
    search_fields = ('nom_utilisateur', 'cible', 'details', 'adresse_ip')
    date_hierarchy = 'date_heure'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
