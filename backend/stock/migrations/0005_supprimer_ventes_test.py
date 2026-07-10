from django.db import migrations


def supprimer_ventes_de_test(apps, schema_editor):
    """Supprime les ventes créées avant la mise en place de l'authentification :
    leur champ `vendeur` (texte libre) ne correspond à aucun utilisateur réel et
    ne peut donc pas être migré vers la nouvelle ForeignKey obligatoire."""
    Vente = apps.get_model('stock', 'Vente')
    Vente.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ('stock', '0004_journalaudit'),
    ]

    operations = [
        migrations.RunPython(supprimer_ventes_de_test, migrations.RunPython.noop),
    ]
