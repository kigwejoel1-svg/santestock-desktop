from django.db import migrations

ROLES = ['Administrateur', 'Pharmacien', 'Caissier']


def creer_groupes(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for role in ROLES:
        Group.objects.get_or_create(name=role)


def supprimer_groupes(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=ROLES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('stock', '0002_vente'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(creer_groupes, supprimer_groupes),
    ]
