import csv
import io
import base64
import os
from datetime import datetime
from functools import wraps

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)

from . import db, services as sv
from .services import RegraNegocio
from .mailer import EmailConfigurationError, EmailDeliveryError, send_registration_confirmation

bp = Blueprint("main", __name__)


def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.user:
            flash("Entre na sua conta para continuar.", "erro")
            return redirect(url_for("main.login"))
        return f(*a, **k)
    return w


def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.user:
            flash("Entre na sua conta para continuar.", "erro")
            return redirect(url_for("main.login"))
        if not sv.is_admin_email(g.user["email"]):
            abort(403)
        return f(*a, **k)
    return w


def _is_admin():
    return bool(g.user and sv.is_admin_email(g.user["email"]))


def _evento(eid):
    ev = sv.obter_evento(eid)
    if not ev:
        abort(404)
    return ev


def _organizador_ou_admin(eid):
    ev = _evento(eid)
    if ev["organizador_id"] != g.user["id"] and not _is_admin():
        abort(403)
    return ev


def _operador_ou_admin(eid):
    ev = _evento(eid)
    if not _is_admin() and not sv.is_operador(g.user["id"], eid):
        abort(403)
    return ev


def _send_registration_confirmation(email, name, event, token):
    ticket_url = url_for("main.ingresso_publico", token=token, _external=True)
    try:
        send_registration_confirmation(email, name, event, ticket_url)
    except EmailConfigurationError:
        current_app.logger.warning("SMTP is not configured for registration confirmation, event %s.", event["id"])
        flash("Inscrição confirmada, mas o e-mail não foi enviado: o SMTP ainda não está configurado.", "erro")
    except EmailDeliveryError:
        current_app.logger.exception("Registration confirmation email failed for event %s.", event["id"])
        flash("Inscrição confirmada, mas o e-mail não pôde ser enviado. Seu ingresso está disponível nesta página.", "erro")


# ---------- contas ----------
@bp.route("/cadastro", methods=["GET", "POST"])
def cadastro():
    if request.method == "POST":
        try:
            uid = sv.cadastrar_usuario(request.form.get("nome", ""), request.form.get("email", ""), request.form.get("senha", ""))
        except RegraNegocio as e:
            flash(str(e), "erro")
        else:
            session.clear()
            session["uid"] = uid
            flash("Conta criada com sucesso!", "ok")
            return redirect(url_for("main.index"))
    return render_template("cadastro.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            u = sv.autenticar(request.form.get("email", ""), request.form.get("senha", ""))
        except RegraNegocio as e:
            flash(str(e), "erro")
        else:
            session.clear()
            session["uid"] = u["id"]
            return redirect(url_for("main.index"))
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.index"))


# ---------- eventos ----------
@bp.route("/")
def index():
    q = request.args.get("q", "").strip()
    eventos = sv.listar_eventos(q)
    tem_meus_eventos = bool(g.user and sv.tem_inscricoes_ativas(g.user["id"]))
    return render_template(
        "index.html",
        eventos=eventos,
        proximo=eventos[0] if eventos else None,
        q=q,
        tem_meus_eventos=tem_meus_eventos,
    )


@bp.route("/eventos")
def eventos():
    q = request.args.get("q", "").strip()
    return render_template("eventos.html", eventos=sv.listar_eventos(q), q=q)


@bp.route("/eventos/<int:eid>")
def evento(eid):
    ev = _evento(eid)
    inscritos = sv.contar_inscritos(eid)
    minha = sv.minha_inscricao(g.user["id"], eid) if g.user else None
    resumo = sv.estatisticas(eid) if ev["status"] == "encerrado" else None
    return render_template("evento.html", ev=ev, inscritos=inscritos, minha=minha,
                           motivo=sv.motivo_inscricao_fechada(ev, inscritos),
                           resumo=resumo,
                           eh_org=bool(g.user and (g.user["id"] == ev["organizador_id"] or _is_admin())),
                           eh_op=bool(g.user and (_is_admin() or sv.is_operador(g.user["id"], eid))))


@bp.route("/eventos/<int:eid>.ics")
def evento_ics(eid):
    ev = _evento(eid)

    def ics_escape(value):
        return str(value or "").replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")

    def ics_datetime(value):
        if isinstance(value, datetime):
            return value.strftime("%Y%m%dT%H%M%S")
        return ""

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Check-in.eventos//Eventos//PT-BR",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:evento-{ev['id']}@checkin.eventos",
        f"DTSTAMP:{datetime.now().strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{ics_datetime(ev['data_inicio'])}",
        f"DTEND:{ics_datetime(ev['data_fim'])}",
        f"SUMMARY:{ics_escape(ev['titulo'])}",
        f"LOCATION:{ics_escape(ev['local'])}",
        f"DESCRIPTION:{ics_escape(ev['descricao'])}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    body = "\r\n".join(lines) + "\r\n"
    return Response(body, mimetype="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="evento-{eid}.ics"'})


@bp.post("/eventos/<int:eid>/inscrever-direto")
def inscrever_direto(eid):
    if g.user:
        return redirect(url_for("main.evento", eid=eid))
    if request.form.get("website"):
        return redirect(url_for("main.evento", eid=eid))
    ev = _evento(eid)
    try:
        iid, token = sv.inscrever_direto(eid, request.form.get("nome", ""), request.form.get("email", ""),
                                         request.form.get("matricula", ""), request.form.get("curso", ""))
    except RegraNegocio as e:
        flash(str(e), "erro")
        return redirect(url_for("main.evento", eid=eid))
    session["uid"] = db.one("SELECT usuario_id FROM inscricao WHERE id=(SELECT inscricao_id FROM ingresso WHERE id=?)", (iid,))["usuario_id"]
    flash("Inscrição confirmada! Seu ingresso foi emitido.", "ok")
    participante = db.one("SELECT nome, email FROM usuario WHERE id=?", (session["uid"],))
    _send_registration_confirmation(participante["email"], participante["nome"], ev, token)
    return redirect(url_for("main.ingresso_publico", token=token))


@bp.route("/eventos/novo", methods=["GET", "POST"])
@login_required
def evento_novo():
    if request.method == "POST":
        try:
            eid = sv.criar_evento(g.user["id"], request.form)
        except RegraNegocio as e:
            flash(str(e), "erro")
        else:
            flash("Evento criado.", "ok")
            return redirect(url_for("main.evento", eid=eid))
    return render_template("evento_form.html", ev=None, v=request.form)


@bp.route("/eventos/<int:eid>/editar", methods=["GET", "POST"])
@login_required
def evento_editar(eid):
    ev = _organizador_ou_admin(eid)
    if request.method == "POST":
        try:
            sv.editar_evento(eid, request.form)
        except RegraNegocio as e:
            flash(str(e), "erro")
        else:
            flash("Evento atualizado.", "ok")
            return redirect(url_for("main.evento", eid=eid))
    return render_template("evento_form.html", ev=ev, v=request.form if request.method == "POST" else ev)


@bp.post("/eventos/<int:eid>/cancelar")
@login_required
def evento_cancelar(eid):
    _organizador_ou_admin(eid)
    try:
        sv.cancelar_evento(eid)
        flash("Evento cancelado. Os ingressos deixaram de ser válidos.", "ok")
    except RegraNegocio as e:
        flash(str(e), "erro")
    return redirect(url_for("main.evento", eid=eid))


@bp.post("/eventos/<int:eid>/encerrar")
@login_required
def evento_encerrar(eid):
    _organizador_ou_admin(eid)
    try:
        sv.encerrar_evento(eid)
        flash("Evento encerrado.", "ok")
    except RegraNegocio as e:
        flash(str(e), "erro")
    return redirect(url_for("main.evento", eid=eid))


# ---------- inscrições e ingressos ----------
@bp.post("/eventos/<int:eid>/inscrever")
@login_required
def inscrever(eid):
    ev = _evento(eid)
    try:
        ingresso_id = sv.inscrever(
            g.user["id"],
            eid,
            request.form.get("matricula", ""),
            request.form.get("curso", ""),
        )
    except RegraNegocio as e:
        flash(str(e), "erro")
        return redirect(url_for("main.evento", eid=eid))
    flash("Inscrição confirmada! Seu ingresso foi emitido.", "ok")
    ing = sv.ingresso_do_usuario(ingresso_id, g.user["id"])
    _send_registration_confirmation(
        g.user["email"], g.user["nome"], ev, sv.token_do_ingresso(ing)
    )
    return redirect(url_for("main.ingresso", iid=ingresso_id))


@bp.post("/inscricoes/<int:iid>/cancelar")
@login_required
def inscricao_cancelar(iid):
    try:
        sv.cancelar_inscricao(g.user["id"], iid)
        flash("Inscrição cancelada.", "ok")
    except RegraNegocio as e:
        flash(str(e), "erro")
    return redirect(url_for("main.meus_ingressos"))


@bp.route("/meus-ingressos")
@login_required
def meus_ingressos():
    return render_template("meus_ingressos.html", itens=sv.inscricoes_do_usuario(g.user["id"]))


@bp.route("/ingressos/<int:iid>")
@login_required
def ingresso(iid):
    ing = sv.ingresso_do_usuario(iid, g.user["id"])
    if not ing:
        abort(404)
    return redirect(url_for("main.ingresso_publico", token=sv.token_do_ingresso(ing)))


@bp.route("/i/<token>")
def ingresso_publico(token):
    ing = sv.ingresso_por_token(token)
    if not ing:
        abort(404)
    import qrcode
    buf = io.BytesIO()
    qrcode.make(token, box_size=8, border=2).save(buf, format="PNG")
    qr_data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    resp = Response(render_template(
        "ingresso.html", ing=ing, qr_data=qr_data, public=True,
        comprovante_url=url_for("main.comprovante_publico", token=token),
    ), mimetype="text/html")
    resp.headers["Cache-Control"] = "private"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@bp.route("/ingressos/<int:iid>/comprovante")
@login_required
def comprovante_ingresso(iid):
    item = sv.comprovante(iid, g.user["id"])
    if not item:
        abort(404)
    resp = Response(render_template("comprovante.html", comp=item), mimetype="text/html")
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@bp.route("/i/<token>/comprovante")
def comprovante_publico(token):
    ing = sv.ingresso_por_token(token)
    if not ing:
        abort(404)
    item = sv.comprovante(ing["id"], ing["usuario_id"])
    if not item:
        abort(404)
    resp = Response(render_template("comprovante.html", comp=item), mimetype="text/html")
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@bp.route("/verificar")
def verificar():
    codigo = request.args.get("codigo", "").strip()
    if codigo:
        return redirect(url_for("main.verificar_codigo", codigo=codigo))
    return render_template("verificar.html", resultado=None, enviado=False)


@bp.route("/verificar/<codigo>")
def verificar_codigo(codigo):
    return render_template("verificar.html", resultado=sv.verificar_comprovante(codigo), enviado=True)


@bp.route("/sw.js")
def service_worker():
    return send_file(current_app.static_folder + "/sw.js", mimetype="application/javascript", max_age=0)


@bp.route("/ingressos/<int:iid>/qr.png")
@login_required
def ingresso_qr(iid):
    ing = sv.ingresso_do_usuario(iid, g.user["id"])
    if not ing or ing["status"] != "valido":
        abort(404)
    import qrcode  # importado aqui para o app subir mesmo sem a biblioteca instalada
    buf = io.BytesIO()
    qrcode.make(sv.token_do_ingresso(ing), box_size=8, border=2).save(buf, format="PNG")
    buf.seek(0)
    resp = send_file(buf, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/notificacoes")
@login_required
def notificacoes():
    return render_template("notificacoes.html", itens=sv.notificacoes(g.user["id"]))


# ---------- painel do organizador ----------
@bp.route("/painel")
@login_required
def painel():
    return render_template("painel.html", meus=sv.eventos_do_organizador(g.user["id"]),
                           operados=sv.eventos_operados(g.user["id"]))


@bp.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", eventos=sv.eventos_admin())


@bp.route("/eventos/<int:eid>/participantes")
@login_required
def participantes(eid):
    ev = _organizador_ou_admin(eid)
    q = request.args.get("q", "")
    return render_template("participantes.html", ev=ev, itens=sv.participantes(eid, q), q=q)


def _seguro_csv(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


@bp.route("/eventos/<int:eid>/relatorio.csv")
@login_required
def relatorio(eid):
    _organizador_ou_admin(eid)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Nome", "E-mail", "Inscrição", "Situação", "Ingresso", "Entrada", "Tipo", "Operador"])
    for p in sv.participantes(eid):
        w.writerow([_seguro_csv(p["nome"]), _seguro_csv(p["email"]), p["data_inscricao"], p["status"],
                    p["ingresso_status"], p["data_hora"] or "", p["tipo"] or "", _seguro_csv(p["operador"] or "")])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=evento-{eid}-relatorio.csv"})


@bp.route("/eventos/<int:eid>/operadores", methods=["GET", "POST"])
@login_required
def operadores(eid):
    ev = _organizador_ou_admin(eid)
    if request.method == "POST":
        try:
            u = sv.adicionar_operador(eid, request.form.get("email", ""))
            flash(f"{u['nome']} agora pode operar o check-in.", "ok")
        except RegraNegocio as e:
            flash(str(e), "erro")
        return redirect(url_for("main.operadores", eid=eid))
    return render_template("operadores.html", ev=ev, itens=sv.listar_operadores(eid))


@bp.post("/eventos/<int:eid>/operadores/<int:uid>/remover")
@login_required
def operador_remover(eid, uid):
    _organizador_ou_admin(eid)
    sv.remover_operador(eid, uid)
    flash("Operador removido.", "ok")
    return redirect(url_for("main.operadores", eid=eid))


@bp.route("/eventos/<int:eid>/dashboard")
@login_required
def dashboard(eid):
    return render_template("dashboard.html", ev=_organizador_ou_admin(eid))


@bp.route("/eventos/<int:eid>/dashboard.json")
@login_required
def dashboard_json(eid):
    _organizador_ou_admin(eid)
    return jsonify(sv.estatisticas(eid))


# ---------- check-in ----------
@bp.route("/eventos/<int:eid>/checkin")
@login_required
def checkin(eid):
    ev = _operador_ou_admin(eid)
    q = request.args.get("q", "").strip()
    return render_template("checkin.html", ev=ev, q=q, itens=sv.participantes(eid, q) if q else [])


@bp.route("/eventos/<int:eid>/checkin/contagem")
@login_required
def checkin_contagem(eid):
    _operador_ou_admin(eid)
    presentes = db.one(
        """SELECT COUNT(*) AS n FROM checkin c
           JOIN ingresso i ON i.id=c.ingresso_id
           JOIN inscricao ins ON ins.id=i.inscricao_id
           WHERE ins.evento_id=?""", (eid,)
    )["n"]
    response = jsonify(presentes=presentes, inscritos=sv.contar_inscritos(eid))
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.post("/eventos/<int:eid>/checkin/validar")
@login_required
def checkin_validar(eid):
    _operador_ou_admin(eid)
    token = (request.get_json(silent=True) or {}).get("token", "")
    try:
        if len(token.replace("-", "").replace(" ", "")) <= 10:
            resultado = sv.checkin_por_codigo(eid, g.user["id"], token)
        else:
            resultado = sv.checkin_por_token(eid, g.user["id"], token)
        return jsonify(ok=True, **resultado)
    except RegraNegocio as e:
        return jsonify(ok=False, mensagem=str(e)), 422


@bp.post("/eventos/<int:eid>/checkin/manual")
@login_required
def checkin_manual(eid):
    _operador_ou_admin(eid)
    try:
        r = sv.checkin_manual(eid, g.user["id"], int(request.form.get("ingresso_id", "0")))
        flash(f"Entrada registrada: {r['nome']} às {r['hora']}.", "ok")
    except (RegraNegocio, ValueError) as e:
        flash(str(e) if isinstance(e, RegraNegocio) else "Ingresso inválido.", "erro")
    return redirect(url_for("main.checkin", eid=eid, q=request.form.get("q", "")))
