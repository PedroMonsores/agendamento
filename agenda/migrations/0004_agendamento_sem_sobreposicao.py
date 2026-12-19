"""
Proteção contra sobreposição de agendamentos no próprio banco (somente PostgreSQL).

Dois agendamentos ativos (pendente, confirmado, concluído) do mesmo profissional
não podem ter intervalos [inicio, fim) que se cruzam. Precisa da extensão btree_gist
para combinar igualdade (profissional) e sobreposição (intervalo) no mesmo índice GiST.

Em outros bancos (SQLite no desenvolvimento) a migration não faz nada; a validação
dentro da transação de `agenda.reservas.reservar` continua valendo.
"""

from django.db import migrations

NOME = "agendamento_sem_sobreposicao"


def criar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    schema_editor.execute(
        f"""
        ALTER TABLE agenda_agendamento ADD CONSTRAINT {NOME}
        EXCLUDE USING gist (
            profissional_id WITH =,
            tstzrange(inicio, fim, '[)') WITH &&
        )
        WHERE (status IN ('pendente', 'confirmado', 'concluido'))
        """
    )


def remover(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(f"ALTER TABLE agenda_agendamento DROP CONSTRAINT IF EXISTS {NOME}")


class Migration(migrations.Migration):
    dependencies = [("agenda", "0003_configuracao_inicial")]

    operations = [migrations.RunPython(criar, remover)]
