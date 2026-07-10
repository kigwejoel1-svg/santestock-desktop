from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('stock', '0005_supprimer_ventes_test'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='vente',
            name='vendeur',
        ),
        migrations.AddField(
            model_name='vente',
            name='vendeur',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='ventes',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='vente',
            name='mode_paiement',
            field=models.CharField(
                choices=[
                    ('ESPECES', 'Espèces'),
                    ('MOBILE_MONEY', 'Mobile Money'),
                    ('CARTE_BANCAIRE', 'Carte bancaire'),
                    ('ASSURANCE', 'Assurance'),
                    ('CREDIT', 'Crédit'),
                ],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='vente',
            name='numero_facture',
            field=models.CharField(blank=True, editable=False, max_length=30, null=True, unique=True),
        ),
    ]
