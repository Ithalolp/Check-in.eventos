-- =====================================================================
-- Check-in de Eventos — script para o SUPABASE (PostgreSQL)
-- Como usar: Supabase > SQL Editor > New query > colar tudo > Run.
-- Pode ser executado mais de uma vez sem erro.
-- =====================================================================

CREATE TABLE IF NOT EXISTS usuario (
  id SERIAL PRIMARY KEY,
  nome VARCHAR(120) NOT NULL,
  email VARCHAR(150) NOT NULL UNIQUE,
  senha_hash VARCHAR(255) NOT NULL,
  matricula VARCHAR(30) NULL,
  curso VARCHAR(120) NULL,
  sem_senha BOOLEAN NOT NULL DEFAULT FALSE,
  ativo BOOLEAN NOT NULL DEFAULT TRUE,
  data_cadastro TIMESTAMP NOT NULL
);

ALTER TABLE usuario ADD COLUMN IF NOT EXISTS matricula VARCHAR(30);
ALTER TABLE usuario ADD COLUMN IF NOT EXISTS curso VARCHAR(120);
ALTER TABLE usuario ADD COLUMN IF NOT EXISTS sem_senha BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS evento (
  id SERIAL PRIMARY KEY,
  organizador_id INTEGER NOT NULL REFERENCES usuario(id),
  titulo VARCHAR(150) NOT NULL,
  descricao TEXT NOT NULL DEFAULT '',
  local VARCHAR(200) NOT NULL,
  data_inicio TIMESTAMP NOT NULL,
  data_fim TIMESTAMP NOT NULL,
  limite_vagas INTEGER NOT NULL CHECK (limite_vagas > 0),
  inicio_inscricao TIMESTAMP NOT NULL,
  fim_inscricao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto','cancelado','encerrado')),
  data_criacao TIMESTAMP NOT NULL,
  CHECK (data_fim > data_inicio),
  CHECK (fim_inscricao > inicio_inscricao)
);

CREATE TABLE IF NOT EXISTS inscricao (
  id SERIAL PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  evento_id INTEGER NOT NULL REFERENCES evento(id),
  data_inscricao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'confirmada' CHECK (status IN ('confirmada','cancelada')),
  CONSTRAINT uq_inscricao_usuario_evento UNIQUE (usuario_id, evento_id)
);

CREATE TABLE IF NOT EXISTS ingresso (
  id SERIAL PRIMARY KEY,
  inscricao_id INTEGER NOT NULL UNIQUE REFERENCES inscricao(id),
  token_salt VARCHAR(64) NOT NULL,
  token_hash VARCHAR(64) NOT NULL UNIQUE,
  data_emissao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'valido' CHECK (status IN ('valido','utilizado','cancelado'))
);

CREATE TABLE IF NOT EXISTS checkin (
  id SERIAL PRIMARY KEY,
  ingresso_id INTEGER NOT NULL UNIQUE REFERENCES ingresso(id),
  operador_id INTEGER NOT NULL REFERENCES usuario(id),
  data_hora TIMESTAMP NOT NULL,
  tipo VARCHAR(15) NOT NULL CHECK (tipo IN ('qrcode','manual'))
);

CREATE TABLE IF NOT EXISTS evento_operador (
  id SERIAL PRIMARY KEY,
  evento_id INTEGER NOT NULL REFERENCES evento(id),
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  data_autorizacao TIMESTAMP NOT NULL,
  CONSTRAINT uq_evento_operador UNIQUE (evento_id, usuario_id)
);

CREATE TABLE IF NOT EXISTS notificacao (
  id SERIAL PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  evento_id INTEGER REFERENCES evento(id),
  mensagem TEXT NOT NULL,
  tipo VARCHAR(30) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'nao_lida' CHECK (status IN ('nao_lida','lida')),
  data_criacao TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_inscricao_evento ON inscricao(evento_id);
CREATE INDEX IF NOT EXISTS ix_notificacao_usuario ON notificacao(usuario_id);
CREATE INDEX IF NOT EXISTS ix_evento_operador_usuario ON evento_operador(usuario_id);

-- ---------------------------------------------------------------------
-- SEGURANÇA (importante no Supabase): o Supabase expõe as tabelas do
-- schema "public" por uma API pública (chave anon). Sem RLS, qualquer
-- pessoa com essa chave poderia ler e alterar tudo, inclusive os hashes
-- de senha. Ativando o RLS SEM criar políticas, a API pública fica
-- bloqueada. O servidor Flask conecta direto pelo Postgres (usuário
-- postgres) e continua funcionando normalmente.
-- ---------------------------------------------------------------------
ALTER TABLE usuario          ENABLE ROW LEVEL SECURITY;
ALTER TABLE evento           ENABLE ROW LEVEL SECURITY;
ALTER TABLE inscricao        ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingresso         ENABLE ROW LEVEL SECURITY;
ALTER TABLE checkin          ENABLE ROW LEVEL SECURITY;
ALTER TABLE evento_operador  ENABLE ROW LEVEL SECURITY;
ALTER TABLE notificacao      ENABLE ROW LEVEL SECURITY;
