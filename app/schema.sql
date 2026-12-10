-- Fonte única do esquema. {PK} é trocado conforme o banco (PostgreSQL ou SQLite).
CREATE TABLE IF NOT EXISTS usuario (
  id {PK},
  nome VARCHAR(120) NOT NULL,
  email VARCHAR(150) NOT NULL UNIQUE,
  senha_hash VARCHAR(255) NOT NULL,
  matricula VARCHAR(30) NULL,
  curso VARCHAR(120) NULL,
  sem_senha BOOLEAN NOT NULL DEFAULT FALSE,
  ativo BOOLEAN NOT NULL DEFAULT TRUE,
  data_cadastro TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS evento (
  id {PK},
  organizador_id INTEGER NOT NULL REFERENCES usuario(id),
  titulo VARCHAR(150) NOT NULL,
  descricao TEXT NOT NULL DEFAULT '',
  local VARCHAR(200) NOT NULL,
  data_inicio TIMESTAMP NOT NULL,
  data_fim TIMESTAMP NOT NULL,
  limite_vagas INTEGER NOT NULL CHECK (limite_vagas > 0),
  carga_horaria INTEGER NULL CHECK (carga_horaria IS NULL OR carga_horaria > 0),
  inicio_inscricao TIMESTAMP NOT NULL,
  fim_inscricao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto','cancelado','encerrado')),
  data_criacao TIMESTAMP NOT NULL,
  CHECK (data_fim > data_inicio),
  CHECK (fim_inscricao > inicio_inscricao)
);

CREATE TABLE IF NOT EXISTS inscricao (
  id {PK},
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  evento_id INTEGER NOT NULL REFERENCES evento(id),
  data_inscricao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'confirmada' CHECK (status IN ('confirmada','cancelada')),
  CONSTRAINT uq_inscricao_usuario_evento UNIQUE (usuario_id, evento_id)
);

CREATE TABLE IF NOT EXISTS ingresso (
  id {PK},
  inscricao_id INTEGER NOT NULL UNIQUE REFERENCES inscricao(id),
  token_salt VARCHAR(64) NOT NULL,
  token_hash VARCHAR(64) NOT NULL UNIQUE,
  codigo_curto VARCHAR(10) NOT NULL UNIQUE,
  data_emissao TIMESTAMP NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'valido' CHECK (status IN ('valido','utilizado','cancelado'))
);

CREATE TABLE IF NOT EXISTS checkin (
  id {PK},
  ingresso_id INTEGER NOT NULL UNIQUE REFERENCES ingresso(id),
  operador_id INTEGER NOT NULL REFERENCES usuario(id),
  data_hora TIMESTAMP NOT NULL,
  tipo VARCHAR(15) NOT NULL CHECK (tipo IN ('qrcode','manual'))
);

CREATE TABLE IF NOT EXISTS checkin_tentativa (
  id {PK},
  evento_id INTEGER NOT NULL REFERENCES evento(id),
  operador_id INTEGER NOT NULL REFERENCES usuario(id),
  motivo VARCHAR(200) NOT NULL,
  data_hora TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS evento_operador (
  id {PK},
  evento_id INTEGER NOT NULL REFERENCES evento(id),
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  data_autorizacao TIMESTAMP NOT NULL,
  CONSTRAINT uq_evento_operador UNIQUE (evento_id, usuario_id)
);

CREATE TABLE IF NOT EXISTS notificacao (
  id {PK},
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
CREATE INDEX IF NOT EXISTS ix_checkin_tentativa_evento ON checkin_tentativa(evento_id);
