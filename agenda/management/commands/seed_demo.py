from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agenda.demo import EMAIL_DONO, EMAIL_FUNCIONARIO, SENHA_DEMO, popular, recriar_se_vencida


class Command(BaseCommand):
    help = "Apaga todos os dados e recria a barbearia de demonstração (mantém os superusuários)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force", action="store_true",
            help="Roda mesmo sem DEMO_MODE=1. Cuidado: apaga agendamentos, clientes, serviços e usuários.",
        )
        parser.add_argument(
            "--se-vencida", action="store_true",
            help="Só recria se a demonstração não existir ou já tiver passado de DEMO_RESET_HORAS (uso ao subir o site).",
        )

    def handle(self, *args, force=False, se_vencida=False, **options):
        if not settings.DEMO_MODE and not force:
            raise CommandError(
                "Este comando apaga todos os dados. Ele só roda com DEMO_MODE=1 ou com --force."
            )
        if se_vencida and not recriar_se_vencida():
            self.stdout.write("Demonstração ainda dentro do prazo; nada a recriar.")
            return
        resultado = popular() if not se_vencida else None
        if resultado:
            self.stdout.write(self.style.SUCCESS(
                f"Demonstração recriada: {resultado['agendamentos']} agendamentos, "
                f"{resultado['clientes']} clientes, {resultado['profissionais']} profissionais."
            ))
        else:
            self.stdout.write(self.style.SUCCESS("Demonstração recriada."))
        self.stdout.write(f"Logins: {EMAIL_DONO} e {EMAIL_FUNCIONARIO}, senha {SENHA_DEMO}")
