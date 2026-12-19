from django.db import migrations


def criar_configuracao(apps, schema_editor):
    Configuracao = apps.get_model("agenda", "Configuracao")
    Configuracao.objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("agenda", "0002_initial")]

    operations = [migrations.RunPython(criar_configuracao, migrations.RunPython.noop)]
