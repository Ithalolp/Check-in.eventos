# Check-in de Eventos — Equipe 08

Plataforma web para eventos acadêmicos: inscrição livre, ingresso único com QR Code e controle de entrada.
Tecnologias: **Python + Flask** (servidor), **PostgreSQL no Supabase** (banco), HTML/CSS/JavaScript (telas),
`qrcode` (gera o QR), ZXing (lê o QR pela câmera), Chart.js (gráficos).

---

## PASSO A PASSO COMPLETO

### Antes de começar, instale

1. **Python 3.10 ou mais novo** — https://www.python.org/downloads/
   (No Windows, na primeira tela do instalador, marque **"Add python.exe to PATH"**.)
2. Um editor de código (VS Code) é recomendado, mas não obrigatório.

Para conferir, abra o terminal e digite `python --version` (no Windows pode ser `py --version`).

---

### PARTE 1 — Criar o banco no Supabase

1. Entre em https://supabase.com, faça login e clique em **New project**.
2. Dê um nome (ex.: `checkin-eventos`), crie uma **Database Password** e **anote essa senha**
   (use só letras e números para evitar problemas), escolha a região mais próxima e clique em **Create new project**.
   Aguarde 1–2 minutos até o projeto ficar pronto.
3. No menu lateral esquerdo, abra **SQL Editor** e clique em **New query**.
4. Abra o arquivo **`database/supabase.sql`** deste projeto, copie **todo** o conteúdo, cole no editor do Supabase
   e clique em **Run**. Deve aparecer "Success. No rows returned".
5. Confira em **Table Editor**: devem existir as tabelas
   `usuario`, `evento`, `inscricao`, `ingresso`, `checkin`, `checkin_tentativa`, `evento_operador` e `notificacao`.

> O script `database/supabase.sql` não inclui a coluna `evento.carga_horaria` nem a tabela
> `checkin_tentativa` (incluindo índice); aplique essas partes conforme `app/schema.sql`.
> O comando `flask --app run init-db` cria tabelas ausentes e adiciona com segurança as colunas
> `matricula`, `curso` e `sem_senha` em bancos existentes. Não é necessário apagar o banco.

> O final do script ativa o RLS (segurança do Supabase) nas tabelas. Isso bloqueia o acesso pela API pública
> do Supabase; o seu servidor Flask continua acessando normalmente. Não desative.

#### Pegar a string de conexão

6. No topo da página do projeto, clique em **Connect**.
7. Escolha **Session pooler** (recomendado: funciona em redes sem IPv6; a conexão "Direct" costuma falhar em casa).
8. Copie a string, que tem este formato:
   `postgresql://postgres.abcdefgh:[YOUR-PASSWORD]@aws-0-xx-xxxx-1.pooler.supabase.com:5432/postgres`
9. Troque `[YOUR-PASSWORD]` pela senha do passo 2 (sem os colchetes) e acrescente `?sslmode=require` no final.
   Se a senha tiver símbolos, converta: `@`→`%40`, `#`→`%23`, `/`→`%2F`, `:`→`%3A`, `?`→`%3F`.

---

### PARTE 2 — Preparar o projeto no seu computador

Abra o terminal **dentro da pasta do projeto** (a que contém `run.py`). No VS Code: menu Terminal > New Terminal.

**Windows (PowerShell):**

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Se aparecer erro de "execução de scripts desabilitada", rode uma vez:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` e tente de novo.

**Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Quando o ambiente estiver ativo, aparece `(.venv)` no começo da linha do terminal.

---

### PARTE 3 — Configurar o arquivo `.env`

Abra o arquivo `.env` (criado no passo anterior) e preencha:

- `SECRET_KEY` → gere um valor com o comando abaixo e cole o resultado:
  ```
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- `DATABASE_URL` → cole a string de conexão do Supabase montada na Parte 1 (passo 9).
- `ADMIN_EMAILS` → e-mails das contas autorizadas a acessar `/admin`, separados por vírgula.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` e `SMTP_FROM` → dados do servidor SMTP
  para enviar as confirmações de inscrição. Use `SMTP_STARTTLS=1` para STARTTLS ou
  `SMTP_USE_SSL=1` para SSL direto; não compartilhe nem versione a senha SMTP.

Salve o arquivo. **Não envie o `.env` para o GitHub** (já está no `.gitignore`).
Sem SMTP configurado, a inscrição e o ingresso continuam funcionando, mas a página informa
explicitamente que o e-mail de confirmação não pôde ser enviado.
O painel `/admin` exige login e um e-mail presente em `ADMIN_EMAILS`.

---

### PARTE 4 — Rodar

```bash
python run.py
```

Abra no navegador: **http://127.0.0.1:5000**

Para parar o servidor, volte ao terminal e aperte `Ctrl + C`.

### Deploy na Vercel

O projeto exporta o Flask por `index.py`, que a Vercel reconhece como entrada da aplicação. Mantenha o **Root Directory**
do projeto apontando para a raiz do repositório, onde ficam `index.py` e `requirements.txt`.

Em **Settings → Environment Variables**, configure:

- `SECRET_KEY`: gere uma chave aleatória com o comando da Parte 3.
- `DATABASE_URL`: URL PostgreSQL persistente do Supabase. SQLite não funciona como banco de produção na Vercel.
- `ADMIN_EMAILS`: e-mails autorizados para acessar `/admin`, se necessário.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` e `SMTP_FROM`: opcionais, para e-mails de confirmação.

Inicialize o schema do banco conforme a Parte 1 antes de abrir o site. Os arquivos estáticos ficam em `public/static`
e são publicados pela Vercel nos caminhos `/static/...`. Depois de salvar as variáveis e publicar um novo deploy,
confira os logs de build e os logs da Function se o site ainda não abrir.

#### (Opcional) Dados de demonstração

Com o banco já criado, rode **uma vez**:

```bash
flask --app run seed
```

Cria 3 contas e 1 evento de exemplo (senha de todas: `Demo@12345`):

| Perfil               | E-mail               |
| -------------------- | -------------------- |
| Organizador          | organizador@demo.edu |
| Operador de check-in | operador@demo.edu    |
| Participante         | aluno@demo.edu       |

Não use o `seed` em produção.

---

### PARTE 5 — Como usar o sistema (roteiro de apresentação)

1. **Organizador:** entre com `organizador@demo.edu` → **Painel** → **Novo evento** (ou use o evento de exemplo).
   Em **Operadores**, autorize o e-mail de um usuário já cadastrado.
2. **Participante:** em outra janela anônima, entre com `aluno@demo.edu` → abra o evento → **Inscrever-me**
   → o ingresso com QR Code aparece em **Meus ingressos**.
3. **Operador:** entre com `operador@demo.edu` → **Painel** → abra o check-in → **Ativar câmera** e aponte para o QR
   (no celular ou no notebook). Alternativas: colar o código no campo de texto ou buscar o nome em **Check-in manual**.
4. Tente ler o mesmo QR de novo: o sistema recusa (ingresso já utilizado).
5. **Organizador:** abra **Dashboard** (inscritos, presentes, gráfico e últimas entradas/recusas) e
   **Participantes → Exportar CSV** (inclui o operador da entrada).
6. Ao encerrar o evento, quem entrou recebe um aviso com link para o comprovante de presença.
   O código do comprovante pode ser consultado em **/verificar**.

> A câmera só funciona em `localhost` ou HTTPS. Para testar com o celular, publique o sistema com HTTPS
> (ex.: Render, Railway) ou use o campo de colar código.

---

## Problemas comuns

| Mensagem / sintoma                                         | O que fazer                                                                                           |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `python` não é reconhecido                                 | No Windows use `py`. Se persistir, reinstale o Python marcando "Add to PATH".                         |
| `password authentication failed`                           | Senha errada no `DATABASE_URL`. Se esqueceu: Supabase > Project Settings > Database > Reset password. |
| `could not translate host name` / `Network is unreachable` | Você usou a conexão "Direct". Use a **Session pooler** (Parte 1, passo 7).                            |
| `relation "usuario" does not exist`                        | O SQL não foi executado no Supabase (Parte 1, passo 4).                                               |
| `ModuleNotFoundError`                                      | O ambiente não está ativo ou faltou `pip install -r requirements.txt`.                                |
| Erro 400 "sessão expirada"                                 | Recarregue a página (F5) e tente de novo.                                                             |
| Câmera não abre                                            | Permita o acesso à câmera no navegador e use `localhost` ou HTTPS.                                    |
| Quer testar sem Supabase                                   | No `.env`, use `DATABASE_URL=sqlite:///instance/checkin.db` e rode `flask --app run init-db`.         |

## Testes automáticos

```bash
python -m unittest -v
```

Usam um banco SQLite temporário (não mexem no Supabase).

## Regras e segurança

- RN01–RN15 estão em `app/services.py`; os testes citam o número da regra.
- Senhas com hash; CSRF em todo POST; cookies HttpOnly; consultas parametrizadas; Jinja com escape automático.
- O QR contém um token aleatório sem dados pessoais; o banco guarda só o SHA-256 dele.
- Inscrição e check-in rodam em transação com bloqueio, evitando vaga extra e entrada duplicada.

## Diferenças em relação aos diagramas (atualizem os diagramas)

- `ingresso` tem a coluna extra `token_salt`.
- Não há campo "tipo" em `usuario`: o perfil vem da relação com o evento (organizador, operador, participante).
- Estados: evento (`aberto`, `cancelado`, `encerrado`), inscrição (`confirmada`, `cancelada`), ingresso (`valido`, `utilizado`, `cancelado`).

## Limitações

Sem recuperação de senha; sem limite de tentativas de login; confirmações por e-mail dependem de SMTP configurado;
ZXing e Chart.js vêm de CDN (precisa de internet).

## Estrutura

```
run.py · requirements.txt · .env.example
index.py        entrada WSGI Flask para a Vercel
app/            __init__.py, db.py, services.py, views.py, cli.py, schema.sql, templates/
public/static/  CSS, JavaScript e imagens servidos pela Vercel
database/       supabase.sql (rodar no Supabase), schema_postgres.sql (sem RLS)
tests/          test_regras.py
```
