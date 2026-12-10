"""Regras de negócio (RN01–RN15). Nenhuma regra depende do navegador."""
import hashlib
import hmac
import secrets
import os
from datetime import datetime

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from . import db


class RegraNegocio(Exception):
    """Violação de regra de negócio; a mensagem é segura para exibir ao usuário."""


def is_admin_email(email):
    allowed = {
        item.strip().casefold()
        for item in os.environ.get("ADMIN_EMAILS", "").split(",")
        if item.strip()
    }
    return bool(email and email.strip().casefold() in allowed)


def agora():
    return datetime.now().replace(microsecond=0)


# ---------- tokens do QR Code ----------
def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _token(salt):
    """Token aleatório derivado do SECRET_KEY: sem dados pessoais e não forjável só com o banco."""
    return hmac.new(current_app.config["SECRET_KEY"].encode(), salt.encode(), hashlib.sha256).hexdigest()


def _codigo_comprovante(checkin_id):
    digest = hmac.new(
        current_app.config["SECRET_KEY"].encode(),
        f"comprovante:{checkin_id}".encode(),
        hashlib.sha256,
    ).hexdigest()[:10].upper()
    return f"{checkin_id}-{digest}"


_ALFABETO_CURTO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _novo_codigo_curto():
    return "".join(secrets.choice(_ALFABETO_CURTO) for _ in range(8))


def token_do_ingresso(ing):
    return _token(ing["token_salt"])


def _emitir_ingresso(inscricao_id):
    salt = secrets.token_hex(32)
    for _ in range(10):
        codigo = _novo_codigo_curto()
        db.execute("SAVEPOINT gerar_codigo_curto")
        try:
            iid = db.insert("INSERT INTO ingresso (inscricao_id, token_salt, token_hash, codigo_curto, data_emissao, status) VALUES (?,?,?,?,?,?)",
                            (inscricao_id, salt, _hash(_token(salt)), codigo, agora(), "valido"))
            db.execute("RELEASE SAVEPOINT gerar_codigo_curto")
            return iid
        except db.INTEGRITY_ERRORS:
            db.execute("ROLLBACK TO SAVEPOINT gerar_codigo_curto")
            db.execute("RELEASE SAVEPOINT gerar_codigo_curto")
            if db.one("SELECT 1 AS ok FROM ingresso WHERE codigo_curto=?", (codigo,)):
                continue
            raise
    raise RegraNegocio("NÃ£o foi possÃ­vel gerar um cÃ³digo de ingresso. Tente novamente.")


def notificar(usuario_id, evento_id, mensagem, tipo):
    db.execute(
        "INSERT INTO notificacao (usuario_id, evento_id, mensagem, tipo, status, data_criacao) VALUES (?,?,?,?,?,?)",
        (usuario_id, evento_id, mensagem, tipo, "nao_lida", agora()),
    )


# ---------- usuários (F01, F02) ----------
def cadastrar_usuario(nome, email, senha):
    nome, email = nome.strip(), email.strip().lower()
    if len(nome) < 3:
        raise RegraNegocio("Informe seu nome completo.")
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 150:
        raise RegraNegocio("Informe um e-mail válido.")
    if len(senha) < 8:
        raise RegraNegocio("A senha deve ter pelo menos 8 caracteres.")
    try:
        with db.transaction():
            return db.insert(
                "INSERT INTO usuario (nome, email, senha_hash, ativo, data_cadastro) VALUES (?,?,?,?,?)",
                (nome, email, generate_password_hash(senha), True, agora()),
            )
    except db.INTEGRITY_ERRORS:
        existente = db.one("SELECT sem_senha FROM usuario WHERE email=?", (email,))
        if existente and existente["sem_senha"]:
            raise RegraNegocio("Este e-mail já foi usado em uma inscrição")
        raise RegraNegocio("Este e-mail já está cadastrado.")


def _criar_usuario_direto(nome, email, matricula, curso):
    return db.insert(
        "INSERT INTO usuario (nome,email,senha_hash,matricula,curso,sem_senha,ativo,data_cadastro) VALUES (?,?,?,?,?,?,?,?)",
        (nome, email, generate_password_hash(secrets.token_urlsafe(32)), matricula, curso, True, True, agora()),
    )


def inscrever_direto(evento_id, nome, email, matricula, curso=""):
    nome, email = (nome or "").strip(), (email or "").strip().lower()
    matricula = (matricula or "").strip()
    curso = (curso or "").strip() or None
    if len(nome) < 3:
        raise RegraNegocio("Informe seu nome completo.")
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 150:
        raise RegraNegocio("Informe um e-mail válido.")
    if not matricula or len(matricula) > 30:
        raise RegraNegocio("Informe uma matrícula válida (até 30 caracteres).")
    if curso and len(curso) > 120:
        raise RegraNegocio("O curso deve ter até 120 caracteres.")
    dominios = [d.strip().lower() for d in os.environ.get("ALLOWED_EMAIL_DOMAINS", "").split(",") if d.strip()]
    if dominios and email.rsplit("@", 1)[-1] not in dominios:
        raise RegraNegocio("Use um e-mail de domínio permitido: " + ", ".join(dominios))
    try:
        with db.transaction():
            ev = db.one("SELECT * FROM evento WHERE id=?{LOCK}", (evento_id,))
            if not ev:
                raise RegraNegocio("Evento não encontrado.")
            motivo = motivo_inscricao_fechada(ev, contar_inscritos(evento_id))
            if motivo:
                raise RegraNegocio(motivo)
            u = db.one("SELECT * FROM usuario WHERE email=?", (email,))
            if u and not u["sem_senha"]:
                raise RegraNegocio("Este e-mail já tem conta. Entre para se inscrever.")
            uid = u["id"] if u else _criar_usuario_direto(nome, email, matricula, curso)
            if u and curso and not u["curso"]:
                db.execute("UPDATE usuario SET curso=? WHERE id=?", (curso, uid))
            iid = _inscrever_tx(uid, evento_id, ev)
            ing = db.one("SELECT * FROM ingresso WHERE id=?", (iid,))
            return iid, token_do_ingresso(ing)
    except db.INTEGRITY_ERRORS:
        raise RegraNegocio("Este e-mail já tem conta. Entre para se inscrever.")


def autenticar(email, senha):
    u = db.one("SELECT * FROM usuario WHERE email=?", (email.strip().lower(),))
    if not u or not u["ativo"] or not check_password_hash(u["senha_hash"], senha):
        raise RegraNegocio("E-mail ou senha incorretos.")
    return u


# ---------- eventos (F03, F04, F05) ----------
def obter_evento(eid):
    return db.one("SELECT * FROM evento WHERE id=?", (eid,))


def contar_inscritos(eid):
    return db.one("SELECT COUNT(*) AS n FROM inscricao WHERE evento_id=? AND status='confirmada'", (eid,))["n"]


def listar_eventos(q=""):
    like = f"%{q.lower()}%"
    return db.all_(
        """SELECT e.*, organizador.nome AS organizador_nome,
                  (SELECT COUNT(*) FROM inscricao i WHERE i.evento_id=e.id AND i.status='confirmada') AS inscritos
           FROM evento e JOIN usuario organizador ON organizador.id=e.organizador_id
           WHERE e.status='aberto' AND e.data_fim >= ?
           AND (lower(e.titulo) LIKE ? OR lower(e.local) LIKE ?) ORDER BY e.data_inicio""",
        (agora(), like, like),
    )


def _dt(valor, campo):
    try:
        return datetime.strptime(valor, "%Y-%m-%dT%H:%M")
    except (ValueError, TypeError):
        raise RegraNegocio(f"{campo} inválida.")


def validar_evento(form):
    titulo, local = form.get("titulo", "").strip(), form.get("local", "").strip()
    if not 3 <= len(titulo) <= 150:
        raise RegraNegocio("O título deve ter entre 3 e 150 caracteres.")
    if not local or len(local) > 200:
        raise RegraNegocio("Informe o local (até 200 caracteres).")
    try:
        vagas = int(form.get("limite_vagas", ""))
    except ValueError:
        raise RegraNegocio("Informe o limite de vagas.")
    if vagas < 1 or vagas > 100000:
        raise RegraNegocio("O limite de vagas deve ser maior que zero.")
    carga_raw = (form.get("carga_horaria") or "").strip()
    if carga_raw:
        try:
            carga_horaria = int(carga_raw)
        except ValueError:
            raise RegraNegocio("A carga horária deve ser um número inteiro positivo.")
        if not 1 <= carga_horaria <= 2147483647:
            raise RegraNegocio("A carga horária deve ser um inteiro entre 1 e 2147483647.")
    else:
        carga_horaria = None
    ini, fim = _dt(form.get("data_inicio"), "Data de início"), _dt(form.get("data_fim"), "Data de término")
    i_ini, i_fim = _dt(form.get("inicio_inscricao"), "Abertura das inscrições"), _dt(form.get("fim_inscricao"), "Fim das inscrições")
    if fim <= ini:
        raise RegraNegocio("O término do evento deve ser depois do início.")
    if i_fim <= i_ini:
        raise RegraNegocio("O fim das inscrições deve ser depois da abertura.")
    if i_fim > fim:
        raise RegraNegocio("As inscrições devem encerrar até o fim do evento.")
    return dict(titulo=titulo, descricao=form.get("descricao", "").strip(), local=local, limite_vagas=vagas,
                carga_horaria=carga_horaria,
                data_inicio=ini, data_fim=fim, inicio_inscricao=i_ini, fim_inscricao=i_fim)


def criar_evento(organizador_id, form):
    d = validar_evento(form)
    with db.transaction():
        return db.insert(
            """INSERT INTO evento (organizador_id, titulo, descricao, local, data_inicio, data_fim, limite_vagas,
               carga_horaria, inicio_inscricao, fim_inscricao, status, data_criacao) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (organizador_id, d["titulo"], d["descricao"], d["local"], d["data_inicio"], d["data_fim"],
             d["limite_vagas"], d["carga_horaria"], d["inicio_inscricao"], d["fim_inscricao"], "aberto", agora()),
        )


def editar_evento(eid, form):
    d = validar_evento(form)
    with db.transaction():
        ev = db.one("SELECT * FROM evento WHERE id=?{LOCK}", (eid,))
        if ev["status"] != "aberto":
            raise RegraNegocio("Só é possível editar eventos abertos.")
        if d["limite_vagas"] < contar_inscritos(eid):
            raise RegraNegocio("O limite de vagas não pode ser menor que o número de inscritos.")
        db.execute(
            """UPDATE evento SET titulo=?, descricao=?, local=?, data_inicio=?, data_fim=?, limite_vagas=?, carga_horaria=?,
               inicio_inscricao=?, fim_inscricao=? WHERE id=?""",
            (d["titulo"], d["descricao"], d["local"], d["data_inicio"], d["data_fim"], d["limite_vagas"], d["carga_horaria"],
             d["inicio_inscricao"], d["fim_inscricao"], eid),
        )


def cancelar_evento(eid):
    """RN13: inscrições deixam de ser válidas para entrada."""
    with db.transaction():
        ev = db.one("SELECT * FROM evento WHERE id=?{LOCK}", (eid,))
        if ev["status"] != "aberto":
            raise RegraNegocio("Só é possível cancelar eventos abertos.")
        db.execute("UPDATE evento SET status='cancelado' WHERE id=?", (eid,))
        db.execute(
            "UPDATE ingresso SET status='cancelado' WHERE status='valido' AND inscricao_id IN "
            "(SELECT id FROM inscricao WHERE evento_id=?)", (eid,))
        db.execute(
            """INSERT INTO notificacao (usuario_id, evento_id, mensagem, tipo, status, data_criacao)
               SELECT usuario_id, evento_id, ?, 'evento_cancelado', 'nao_lida', ?
               FROM inscricao WHERE evento_id=? AND status='confirmada'""",
            (f"O evento “{ev['titulo']}” foi cancelado. Seu ingresso não é mais válido.", agora(), eid))


def encerrar_evento(eid):
    with db.transaction():
        ev = db.one("SELECT * FROM evento WHERE id=?{LOCK}", (eid,))
        if ev["status"] != "aberto":
            raise RegraNegocio("Só é possível encerrar eventos abertos.")
        db.execute("UPDATE evento SET status='encerrado' WHERE id=?", (eid,))
        presentes = db.all_(
            """SELECT ins.usuario_id FROM checkin c
               JOIN ingresso i ON i.id=c.ingresso_id
               JOIN inscricao ins ON ins.id=i.inscricao_id
               WHERE ins.evento_id=?""", (eid,)
        )
        for participante in presentes:
            notificar(participante["usuario_id"], eid, "Seu comprovante de presença está disponível",
                     "comprovante_disponivel")


# ---------- inscrições e ingressos (F06–F09) ----------
def motivo_inscricao_fechada(ev, inscritos):
    n = agora()
    if ev["status"] != "aberto":
        return "Este evento não está aberto."
    if n < ev["inicio_inscricao"]:
        return "As inscrições ainda não começaram."
    if n > ev["fim_inscricao"] or n >= ev["data_fim"]:
        return "As inscrições estão encerradas."
    if inscritos >= ev["limite_vagas"]:
        return "As vagas estão esgotadas."
    return None


def inscrever(usuario_id, evento_id, matricula=None, curso=None):
    """RN01–RN06. O evento é bloqueado (FOR UPDATE) para que duas inscrições
    simultâneas não ultrapassem o limite de vagas."""
    if matricula is not None:
        matricula = (matricula or "").strip()
        curso = (curso or "").strip() or None
        if not matricula or len(matricula) > 30:
            raise RegraNegocio("Informe uma matrícula válida (até 30 caracteres).")
        if curso and len(curso) > 120:
            raise RegraNegocio("O curso deve ter até 120 caracteres.")
    try:
        with db.transaction():
            ev = db.one("SELECT * FROM evento WHERE id=?{LOCK}", (evento_id,))
            if not ev:
                raise RegraNegocio("Evento não encontrado.")
            ingresso_id = _inscrever_tx(usuario_id, evento_id, ev)
            if matricula is not None:
                db.execute(
                    "UPDATE usuario SET matricula=?, curso=COALESCE(?, curso) WHERE id=?",
                    (matricula, curso, usuario_id),
                )
            return ingresso_id
    except db.INTEGRITY_ERRORS:
        raise RegraNegocio("Você já está inscrito neste evento.")


def _inscrever_tx(usuario_id, evento_id, ev):
    ja = db.one("SELECT * FROM inscricao WHERE usuario_id=? AND evento_id=?", (usuario_id, evento_id))
    if ja and ja["status"] == "confirmada":
        raise RegraNegocio("Você já está inscrito neste evento.")
    motivo = motivo_inscricao_fechada(ev, contar_inscritos(evento_id))
    if motivo:
        raise RegraNegocio(motivo)
    if ja:
        db.execute("UPDATE inscricao SET status='confirmada', data_inscricao=? WHERE id=?", (agora(), ja["id"]))
        salt = secrets.token_hex(32)
        for _ in range(10):
            codigo = _novo_codigo_curto()
            db.execute("SAVEPOINT atualizar_codigo_curto")
            try:
                db.execute("UPDATE ingresso SET token_salt=?, token_hash=?, codigo_curto=?, data_emissao=?, status='valido' WHERE inscricao_id=?",
                           (salt, _hash(_token(salt)), codigo, agora(), ja["id"]))
                db.execute("RELEASE SAVEPOINT atualizar_codigo_curto")
                break
            except db.INTEGRITY_ERRORS:
                db.execute("ROLLBACK TO SAVEPOINT atualizar_codigo_curto")
                db.execute("RELEASE SAVEPOINT atualizar_codigo_curto")
                if not db.one("SELECT 1 AS ok FROM ingresso WHERE codigo_curto=?", (codigo,)):
                    raise
        else:
            raise RegraNegocio("Não foi possível gerar um código curto. Tente novamente.")
        ing = db.one("SELECT id FROM ingresso WHERE inscricao_id=?", (ja["id"],))["id"]
    else:
        ins = db.insert("INSERT INTO inscricao (usuario_id, evento_id, data_inscricao, status) VALUES (?,?,?,?)",
                        (usuario_id, evento_id, agora(), "confirmada"))
        ing = _emitir_ingresso(ins)
    notificar(usuario_id, evento_id, f"Inscrição confirmada em “{ev['titulo']}”. Seu ingresso está disponível.", "inscricao_confirmada")
    return ing


def cancelar_inscricao(usuario_id, inscricao_id):
    with db.transaction():
        r = db.one(
            """SELECT ins.id, ins.usuario_id, ins.evento_id, ins.status, i.status AS ing_status
               FROM inscricao ins JOIN ingresso i ON i.inscricao_id=ins.id WHERE ins.id=?{LOCK}""", (inscricao_id,))
        if not r or r["usuario_id"] != usuario_id:
            raise RegraNegocio("Inscrição não encontrada.")
        if r["status"] != "confirmada":
            raise RegraNegocio("Esta inscrição já foi cancelada.")
        if r["ing_status"] == "utilizado":
            raise RegraNegocio("Não é possível cancelar: o ingresso já foi utilizado.")
        db.execute("UPDATE inscricao SET status='cancelada' WHERE id=?", (inscricao_id,))
        db.execute("UPDATE ingresso SET status='cancelado' WHERE inscricao_id=?", (inscricao_id,))


def inscricoes_do_usuario(uid):
    """Ingressos e histórico de participações (RN14)."""
    return db.all_(
        """SELECT ins.id, ins.status, ins.data_inscricao, e.id AS evento_id, e.titulo, e.local, e.data_inicio,
                  e.status AS evento_status, i.id AS ingresso_id, i.status AS ingresso_status, c.data_hora
           FROM inscricao ins JOIN evento e ON e.id=ins.evento_id JOIN ingresso i ON i.inscricao_id=ins.id
           LEFT JOIN checkin c ON c.ingresso_id=i.id WHERE ins.usuario_id=? ORDER BY e.data_inicio DESC""", (uid,))


def minha_inscricao(uid, eid):
    return db.one(
        """SELECT ins.id, ins.status, i.id AS ingresso_id, i.status AS ingresso_status
           FROM inscricao ins JOIN ingresso i ON i.inscricao_id=ins.id WHERE ins.usuario_id=? AND ins.evento_id=?""", (uid, eid))


def ingresso_do_usuario(ingresso_id, uid):
    return db.one(
        """SELECT i.*, ins.usuario_id, ins.evento_id, e.titulo, e.local, e.data_inicio, e.data_fim, e.status AS evento_status,
                  u.nome
           FROM ingresso i JOIN inscricao ins ON ins.id=i.inscricao_id JOIN evento e ON e.id=ins.evento_id
           JOIN usuario u ON u.id=ins.usuario_id WHERE i.id=? AND ins.usuario_id=?""", (ingresso_id, uid))


def ingresso_por_token(token):
    return db.one("""SELECT i.*, ins.usuario_id, ins.evento_id, e.titulo, e.local, e.data_inicio, e.data_fim,
                   e.status AS evento_status, u.nome FROM ingresso i JOIN inscricao ins ON ins.id=i.inscricao_id
                   JOIN evento e ON e.id=ins.evento_id JOIN usuario u ON u.id=ins.usuario_id
                   WHERE i.token_hash=?""", (_hash(token),))


def comprovante(ingresso_id, usuario_id):
    row = db.one(
        """SELECT i.status, i.token_salt, ins.usuario_id, e.titulo, e.local, e.carga_horaria,
                  c.id AS checkin_id, c.data_hora, u.nome
           FROM ingresso i
           JOIN inscricao ins ON ins.id=i.inscricao_id
           JOIN evento e ON e.id=ins.evento_id
           JOIN usuario u ON u.id=ins.usuario_id
           LEFT JOIN checkin c ON c.ingresso_id=i.id
           WHERE i.id=? AND ins.usuario_id=?""", (ingresso_id, usuario_id)
    )
    if not row or row["status"] != "utilizado" or not row["checkin_id"]:
        return None
    data_hora = row["data_hora"]
    return {
        "nome": row["nome"],
        "evento": row["titulo"],
        "local": row["local"],
        "data_entrada": data_hora.strftime("%d/%m/%Y"),
        "hora_entrada": data_hora.strftime("%H:%M"),
        "carga_horaria": row["carga_horaria"],
        "codigo": _codigo_comprovante(row["checkin_id"]),
        "ticket_token": _token(row["token_salt"]),
    }


def verificar_comprovante(codigo):
    if not codigo or not isinstance(codigo, str) or len(codigo) > 32 or not codigo.isascii():
        return None
    id_text, separator, signature = codigo.partition("-")
    if (not separator or not id_text.isdigit() or len(signature) != 10
            or any(char not in "0123456789ABCDEF" for char in signature)):
        return None
    try:
        checkin_id = int(id_text)
    except ValueError:
        return None
    if checkin_id <= 0:
        return None
    row = db.one(
        """SELECT c.id, c.data_hora, u.nome, e.titulo
           FROM checkin c
           JOIN ingresso i ON i.id=c.ingresso_id
           JOIN inscricao ins ON ins.id=i.inscricao_id
           JOIN usuario u ON u.id=ins.usuario_id
           JOIN evento e ON e.id=ins.evento_id
           WHERE c.id=? AND i.status='utilizado'""", (checkin_id,)
    )
    if not row or not hmac.compare_digest(codigo, _codigo_comprovante(row["id"])):
        return None
    partes_nome = row["nome"].split()
    nome_mascarado = f"{partes_nome[0]} {partes_nome[-1][0].upper()}." if len(partes_nome) > 1 else f"{partes_nome[0][0].upper()}."
    return {
        "nome": nome_mascarado,
        "evento": row["titulo"],
        "data_entrada": row["data_hora"].strftime("%d/%m/%Y"),
    }


# ---------- operadores (F14) ----------
def is_operador(uid, eid):
    """RN07: o organizador sempre pode operar; os demais precisam estar autorizados."""
    return db.one(
        "SELECT 1 AS ok FROM evento WHERE id=? AND organizador_id=? "
        "UNION SELECT 1 FROM evento_operador WHERE evento_id=? AND usuario_id=?", (eid, uid, eid, uid)) is not None


def listar_operadores(eid):
    return db.all_(
        """SELECT u.id, u.nome, u.email, o.data_autorizacao FROM evento_operador o
           JOIN usuario u ON u.id=o.usuario_id WHERE o.evento_id=? ORDER BY u.nome""", (eid,))


def adicionar_operador(eid, email):
    u = db.one("SELECT id, nome FROM usuario WHERE email=? AND ativo=?", (email.strip().lower(), True))
    if not u:
        raise RegraNegocio("Nenhum usuário com esse e-mail. Peça para a pessoa criar uma conta primeiro.")
    ev = obter_evento(eid)
    if ev["organizador_id"] == u["id"]:
        raise RegraNegocio("O organizador já tem acesso ao check-in.")
    try:
        with db.transaction():
            db.insert("INSERT INTO evento_operador (evento_id, usuario_id, data_autorizacao) VALUES (?,?,?)", (eid, u["id"], agora()))
            notificar(u["id"], eid, f"Você foi autorizado como operador de check-in em “{ev['titulo']}”.", "operador_autorizado")
    except db.INTEGRITY_ERRORS:
        raise RegraNegocio("Esta pessoa já é operadora deste evento.")
    return u


def remover_operador(eid, uid):
    with db.transaction():
        db.execute("DELETE FROM evento_operador WHERE evento_id=? AND usuario_id=?", (eid, uid))


# ---------- check-in (F10–F13) ----------
_SQL_ING = ("SELECT i.id, i.status, ins.evento_id, ins.status AS inscricao_status, u.nome, u.email "
            "FROM ingresso i JOIN inscricao ins ON ins.id=i.inscricao_id JOIN usuario u ON u.id=ins.usuario_id ")


def _registrar_tentativa(evento_id, operador_id, motivo):
    with db.transaction():
        db.insert(
            "INSERT INTO checkin_tentativa (evento_id, operador_id, motivo, data_hora) VALUES (?,?,?,?)",
            (evento_id, operador_id, motivo[:200], agora()),
        )


def _checkin(evento_id, operador_id, tipo, where, params):
    """Valida e registra a entrada em UMA transação (RN07–RN11, RN15).
    O UPDATE condicional + UNIQUE(ingresso_id) impedem dois check-ins simultâneos."""
    motivo_tentativa = None
    try:
        with db.transaction():
            if not is_operador(operador_id, evento_id):
                raise RegraNegocio("Você não está autorizado a fazer check-in neste evento.")
            ing = db.one(_SQL_ING + where + "{LOCK}", params)
            if not ing:
                motivo_tentativa = "QR não encontrado"
                raise RegraNegocio("Ingresso não encontrado ou QR Code inválido.")
            if ing["evento_id"] != evento_id:
                motivo_tentativa = "Ingresso de outro evento"
                raise RegraNegocio("Este ingresso pertence a outro evento.")
            ev = obter_evento(evento_id)
            if ev["status"] == "cancelado":
                raise RegraNegocio("Evento cancelado.")
            if ev["status"] == "encerrado":
                raise RegraNegocio("Evento encerrado.")
            if ing["status"] == "cancelado" or ing["inscricao_status"] != "confirmada":
                motivo_tentativa = "Ingresso cancelado"
                raise RegraNegocio("Ingresso cancelado.")
            if ing["status"] == "utilizado":
                motivo_tentativa = "Ingresso já utilizado"
                c = db.one("SELECT data_hora FROM checkin WHERE ingresso_id=?", (ing["id"],))
                quando = c["data_hora"].strftime("%H:%M") if c else "?"
                raise RegraNegocio(f"Ingresso já utilizado às {quando} ({ing['nome']}).")
            cur = db.execute("UPDATE ingresso SET status='utilizado' WHERE id=? AND status='valido'", (ing["id"],))
            if cur.rowcount != 1:
                motivo_tentativa = "Ingresso já utilizado"
                raise RegraNegocio("Ingresso já utilizado.")
            agora_ = agora()
            db.insert("INSERT INTO checkin (ingresso_id, operador_id, data_hora, tipo) VALUES (?,?,?,?)",
                      (ing["id"], operador_id, agora_, tipo))
            return {"nome": ing["nome"], "email": ing["email"], "evento": ev["titulo"], "hora": agora_.strftime("%H:%M:%S")}
    except RegraNegocio:
        if motivo_tentativa:
            _registrar_tentativa(evento_id, operador_id, motivo_tentativa)
        raise
    except db.INTEGRITY_ERRORS:
        _registrar_tentativa(evento_id, operador_id, "Ingresso já utilizado")
        raise RegraNegocio("Ingresso já utilizado.")


def checkin_por_token(evento_id, operador_id, token):
    token = (token or "").strip()
    if not token:
        raise RegraNegocio("QR Code vazio.")
    return _checkin(evento_id, operador_id, "qrcode", "WHERE i.token_hash=?", (_hash(token),))


def checkin_por_codigo(evento_id, operador_id, codigo):
    codigo = "".join((codigo or "").upper().replace("-", "").split())
    if len(codigo) != 8 or any(c not in _ALFABETO_CURTO for c in codigo):
        raise RegraNegocio("Código curto inválido.")
    return _checkin(evento_id, operador_id, "qrcode", "WHERE i.codigo_curto=?", (codigo,))


def checkin_manual(evento_id, operador_id, ingresso_id):
    return _checkin(evento_id, operador_id, "manual", "WHERE i.id=?", (ingresso_id,))


# ---------- participantes, dashboard e relatórios (F15–F17) ----------
def participantes(eid, q=""):
    like = f"%{q.strip().lower()}%"
    return db.all_(
        """SELECT u.nome, u.email, u.matricula, u.curso, ins.id AS inscricao_id, ins.data_inscricao, ins.status,
                  i.id AS ingresso_id, i.status AS ingresso_status, c.data_hora, c.tipo,
                  operador.nome AS operador
           FROM inscricao ins JOIN usuario u ON u.id=ins.usuario_id JOIN ingresso i ON i.inscricao_id=ins.id
           LEFT JOIN checkin c ON c.ingresso_id=i.id
           LEFT JOIN usuario operador ON operador.id=c.operador_id
           WHERE ins.evento_id=? AND (lower(u.nome) LIKE ? OR lower(u.email) LIKE ?
                  OR lower(COALESCE(u.matricula, '')) LIKE ? OR lower(COALESCE(u.curso, '')) LIKE ?)
           ORDER BY u.nome""", (eid, like, like, like, like))


def estatisticas(eid):
    ev = obter_evento(eid)
    inscritos = contar_inscritos(eid)
    cancelados = db.one("SELECT COUNT(*) AS n FROM inscricao WHERE evento_id=? AND status='cancelada'", (eid,))["n"]
    horas = db.all_(
        """SELECT c.data_hora FROM checkin c JOIN ingresso i ON i.id=c.ingresso_id
           JOIN inscricao ins ON ins.id=i.inscricao_id WHERE ins.evento_id=? ORDER BY c.data_hora""", (eid,))
    por_hora = {}
    for r in horas:
        k = r["data_hora"].strftime("%d/%m %Hh")
        por_hora[k] = por_hora.get(k, 0) + 1
    presentes = len(horas)
    ultimas = db.all_(
        """SELECT u.nome, c.data_hora, c.tipo, operador.nome AS operador
           FROM checkin c
           JOIN ingresso i ON i.id=c.ingresso_id
           JOIN inscricao ins ON ins.id=i.inscricao_id
           JOIN usuario u ON u.id=ins.usuario_id
           JOIN usuario operador ON operador.id=c.operador_id
           WHERE ins.evento_id=?
           ORDER BY c.data_hora DESC, c.id DESC LIMIT 20""", (eid,)
    )
    recusas = db.one("SELECT COUNT(*) AS n FROM checkin_tentativa WHERE evento_id=?", (eid,))["n"]
    ultimas_recusas = db.all_(
        """SELECT t.motivo, t.data_hora, operador.nome AS operador
           FROM checkin_tentativa t JOIN usuario operador ON operador.id=t.operador_id
           WHERE t.evento_id=?
           ORDER BY t.data_hora DESC, t.id DESC LIMIT 10""", (eid,)
    )
    return {"limite_vagas": ev["limite_vagas"], "inscritos": inscritos, "presentes": presentes,
            "ausentes": max(inscritos - presentes, 0), "cancelados": cancelados,
            "vagas_livres": max(ev["limite_vagas"] - inscritos, 0),
            "taxa_presenca": round(100 * presentes / inscritos, 1) if inscritos else 0.0,
            "por_hora": [{"hora": k, "total": v} for k, v in por_hora.items()],
            "ultimas": [{"nome": r["nome"], "hora": r["data_hora"].strftime("%H:%M"),
                         "tipo": r["tipo"], "operador": r["operador"]} for r in ultimas],
            "recusas": recusas,
            "ultimas_recusas": [{"motivo": r["motivo"], "hora": r["data_hora"].strftime("%H:%M"),
                                 "operador": r["operador"]} for r in ultimas_recusas]}


def eventos_do_organizador(uid):
    return db.all_(
        """SELECT e.*,
                  (SELECT COUNT(*) FROM inscricao ins
                   WHERE ins.evento_id=e.id AND ins.status='confirmada') AS inscritos,
                  (SELECT COUNT(*) FROM checkin c
                   JOIN ingresso i ON i.id=c.ingresso_id
                   JOIN inscricao ins ON ins.id=i.inscricao_id
                   WHERE ins.evento_id=e.id) AS presentes
           FROM evento e WHERE e.organizador_id=? ORDER BY e.data_inicio DESC""", (uid,)
    )


def eventos_admin():
    return db.all_(
        """SELECT e.*, organizador.nome AS organizador_nome,
                  (SELECT COUNT(*) FROM inscricao ins
                   WHERE ins.evento_id=e.id AND ins.status='confirmada') AS inscritos,
                  (SELECT COUNT(*) FROM checkin c
                   JOIN ingresso i ON i.id=c.ingresso_id
                   JOIN inscricao ins ON ins.id=i.inscricao_id
                   WHERE ins.evento_id=e.id) AS presentes
           FROM evento e JOIN usuario organizador ON organizador.id=e.organizador_id
           ORDER BY e.data_inicio DESC, e.id DESC"""
    )


def eventos_operados(uid):
    return db.all_("SELECT e.* FROM evento e JOIN evento_operador o ON o.evento_id=e.id WHERE o.usuario_id=? ORDER BY e.data_inicio DESC", (uid,))


def tem_acesso_painel(uid):
    return db.one(
        """SELECT 1 AS ok WHERE EXISTS (SELECT 1 FROM evento WHERE organizador_id=?)
           OR EXISTS (SELECT 1 FROM evento_operador WHERE usuario_id=?)""",
        (uid, uid),
    ) is not None


def tem_inscricoes_ativas(uid):
    return db.one(
        "SELECT 1 AS ok FROM inscricao WHERE usuario_id=? AND status='confirmada' LIMIT 1", (uid,)
    ) is not None


def notificacoes(uid):
    with db.transaction():
        rows = db.all_(
            """SELECT n.*, i.token_salt AS ingresso_token_salt
               FROM notificacao n
               LEFT JOIN inscricao ins ON ins.usuario_id=n.usuario_id AND ins.evento_id=n.evento_id
               LEFT JOIN ingresso i ON i.inscricao_id=ins.id AND n.tipo='comprovante_disponivel'
               WHERE n.usuario_id=? ORDER BY n.id DESC LIMIT 100""", (uid,)
        )
        db.execute("UPDATE notificacao SET status='lida' WHERE usuario_id=? AND status='nao_lida'", (uid,))
    itens = []
    for row in rows:
        item = dict(row)
        salt = item.pop("ingresso_token_salt")
        item["comprovante_token"] = _token(salt) if item["tipo"] == "comprovante_disponivel" and salt else None
        itens.append(item)
    return itens


def nao_lidas(uid):
    return db.one("SELECT COUNT(*) AS n FROM notificacao WHERE usuario_id=? AND status='nao_lida'", (uid,))["n"]
