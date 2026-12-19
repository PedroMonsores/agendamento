from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agenda.demo import EMAIL_DONO, EMAIL_FUNCIONARIO, SENHA_DEMO, popular


class Command(BaseCommand):
    help = "Apaga todos os dados e recria a barbearia de demonstração (mantém os superusuários)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force", action="store_true",
            help="Roda mesmo sem DEMO_MODE=1. Cuidado: apaga agendamentos, clientes, serviços e usuários.",
        )

    def handle(self, *args, force=False, **options):
        if not settings.DEMO_MODE and not force:
            raise CommandError(
                "Este comando apaga todos os dados. Ele só roda com DEMO_MODE=1 ou com --force."
            )
        resultado = popular()
        self.stdout.write(self.style.SUCCESS(
            f"Demonstração recriada: {resultado['agendamentos']} agendamentos, "
            f"{resultado['clientes']} clientes, {resultado['profissionais']} profissionais."
        ))
        self.stdout.write(f"Logins: {EMAIL_DONO} e {EMAIL_FUNCIONARIO}, senha {SENHA_DEMO}")
