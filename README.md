# Agendamento

Sistema web de agendamento para barbearia, salão, clínica de estética e consultório. O cliente escolhe serviço, profissional e horário livre. O dono vê todas as agendas e o faturamento. O funcionário vê só a própria agenda.

Stack: Django 6.1, PostgreSQL em produção (SQLite no desenvolvimento local), e-mails pelo Resend.

## Status

| Fase | Conteúdo | Situação |
| --- | --- | --- |
| 1 · Fundação | Projeto, login por e-mail, grupos Dono e Funcionário, modelos e migrations | Concluída |
| 2 · Cadastros | Serviços, profissionais com convite de acesso, expediente, configuração | Concluída |
| 3 · Disponibilidade e agendamento público | Cálculo de horários livres, página do cliente, trava de conflito no banco | A fazer |
| 4 · Painel do dia e bloqueios | Agenda por profissional, status, agendamento manual | A fazer |
| 5 · Relatório mensal | Atendimentos e faturamento | A fazer |
| 6 · Demo e deploy | Dados de exemplo, reset, login demo, HTTPS | A fazer |

## Rodar localmente

Requisitos: Python 3.12 ou mais novo.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS
pip install -r requirements-dev.txt

copy .env.example .env          # Windows (cp no Linux/macOS)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Abra http://127.0.0.1:8000/ e entre com o e-mail e a senha do superusuário.

## Papéis

- **Dono**: grupo `Dono` (o superusuário também conta como dono). Vê e altera tudo.
- **Funcionário**: grupo `Funcionário`, ligado a um Profissional. Vê só a própria agenda.

Os dois grupos são criados pela migration `contas/0002_grupos_papeis`. O dono cadastra serviços, profissionais, expediente e configuração no menu do sistema. Ao informar o e-mail de um profissional, ele recebe um convite para criar a senha e entra como Funcionário.

## Testes

```bash
pytest
```

## Estrutura

```
config/   configurações, URLs raiz, settings de teste
contas/   usuário com login por e-mail, papéis, controle de acesso
agenda/   serviços, profissionais, expediente, bloqueios, clientes, agendamentos
templates/  base e telas de login e recuperação de senha
static/   CSS
```
