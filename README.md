# Agendamento

Sistema web de agendamento para barbearia, salão, clínica de estética e consultório. O cliente escolhe serviço, profissional e horário livre. O dono vê todas as agendas e o faturamento. O funcionário vê só a própria agenda.

Stack: Django 6.1, PostgreSQL em produção (SQLite no desenvolvimento local), e-mails pelo Resend.

## Status

| Fase | Conteúdo | Situação |
| --- | --- | --- |
| 1 · Fundação | Projeto, login por e-mail, grupos Dono e Funcionário, modelos e migrations | Concluída |
| 2 · Cadastros | Serviços, profissionais com convite de acesso, expediente, configuração | Concluída |
| 3 · Disponibilidade e agendamento público | Cálculo de horários livres, página do cliente, trava de conflito no banco | Concluída |
| 4 · Painel do dia e bloqueios | Agenda por profissional, status, agendamento manual, remarcação, bloqueios | Concluída |
| 5 · Relatório mensal | Atendimentos e faturamento por profissional e serviço, gráfico, CSV | Concluída |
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

Abra http://127.0.0.1:8000/ para a página pública de agendamento. A equipe entra em http://127.0.0.1:8000/conta/login/ (link “Área da equipe” no rodapé) com o e-mail e a senha do superusuário.

## Papéis

- **Dono**: grupo `Dono` (o superusuário também conta como dono). Vê e altera tudo.
- **Funcionário**: grupo `Funcionário`, ligado a um Profissional. Vê só a própria agenda.

Os dois grupos são criados pela migration `contas/0002_grupos_papeis`. O dono cadastra serviços, profissionais, expediente e configuração no menu do sistema. Ao informar o e-mail de um profissional, ele recebe um convite para criar a senha e entra como Funcionário.

## Agendamento pelo cliente

A página inicial é pública: serviço → profissional (ou “qualquer profissional”) → dia e horário → nome, telefone e e-mail → confirmação. O cliente não cria conta; recebe um e-mail com o link para ver e cancelar o agendamento até o prazo da configuração.

- **Horários livres** (`agenda/disponibilidade.py`): o serviço precisa caber no expediente, fora do intervalo, sem tocar em bloqueio nem em agendamento pendente, confirmado ou concluído, respeitando grade, antecedência mínima e janela máxima.
- **Sem conflito** (`agenda/reservas.py`): a gravação trava os profissionais envolvidos e recalcula o horário dentro da transação. No PostgreSQL, a migration `agenda/0004` cria uma exclusion constraint (extensão `btree_gist`) que recusa sobreposição no próprio banco. No SQLite essa migration não faz nada.
- **Abuso**: no máximo `LIMITE_AGENDAMENTOS_POR_HORA` envios por IP. Atrás do proxy do provedor, ajuste `PROXIES_CONFIAVEIS` (normalmente 1) para o limite usar o IP real.

## Painel da equipe

- **Painel do dia** (`/painel/`): uma coluna por profissional numa grade de horário (5 min por linha), com expediente, intervalo, bloqueios, agendamentos coloridos por status, linha da hora atual e resumo do dia. O dono vê todos; o funcionário, só a própria coluna.
- **Atendimento**: concluído e falta (a partir do horário de início), cancelar e desfazer. Reabrir um agendamento confere se o horário continua livre. Cancelamento pela equipe avisa o cliente por e-mail.
- **Agendamento manual e remarcação** (dono): aceitam encaixe em qualquer minuto e fora do expediente (com aviso), mas nunca sobrepõem outro agendamento ou bloqueio.
- **Bloqueios**: por horário, dia inteiro ou vários dias. Se houver agendamento no período, o bloqueio não é salvo e a tela lista os afetados para remarcar ou cancelar.
- **Permissões** (`agenda/acesso.py`): toda consulta do painel passa por um filtro por papel; um funcionário que abre a URL de um agendamento ou bloqueio de outro profissional recebe 404.

## Relatório mensal

`/relatorio/?mes=AAAA-MM` (`agenda/relatorio.py`):

- **Faturamento** = soma dos preços dos atendimentos concluídos no mês, pelo preço congelado no agendamento; faltas e cancelamentos aparecem contados, sem valor. O mês é o do início do atendimento, no fuso do estabelecimento.
- Indicadores (faturamento, concluídos, ticket médio, faltas, cancelados), comparação com o mês anterior (no mês em andamento, com os mesmos dias do mês anterior), aviso de atendimentos que passaram sem baixa, gráfico de faturamento por dia e tabelas por profissional e por serviço.
- O dono vê o estabelecimento inteiro e exporta o CSV do mês (um agendamento por linha, separado por ponto e vírgula, abre direto no Excel; sem telefone nem e-mail do cliente). O funcionário vê só o próprio relatório.
- O gráfico é SVG gerado no servidor, sem biblioteca de JavaScript; os mesmos valores estão numa tabela logo abaixo.

## Testes

```bash
pytest
```

O teste da exclusion constraint só roda com PostgreSQL (`DATABASE_URL=postgres://...`); no SQLite ele é pulado.

## Estrutura

```
config/   configurações, URLs raiz, settings de teste
contas/   usuário com login por e-mail, papéis, controle de acesso
agenda/   serviços, profissionais, expediente, bloqueios, clientes, agendamentos
templates/  base, página pública, gestão, login, e-mails
static/   CSS
```
