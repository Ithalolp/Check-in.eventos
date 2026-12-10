import os
import secrets
from datetime import datetime

from flask import Flask, abort, g, render_template, request, session

try:  # lê o arquivo .env também com `python run.py`
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from . import db, services


def create_app(config=None):
    static_folder = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "public", "static"))
    app = Flask(__name__, instance_relative_config=True, static_folder=static_folder)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-inseguro-troque-em-producao"),
        DATABASE_URL=os.environ.get("DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "checkin.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1" or os.environ.get("VERCEL") == "1",
    )
    if config:
        app.config.update(config)
    if os.environ.get("VERCEL") == "1":
        if not os.environ.get("SECRET_KEY"):
            raise RuntimeError("Configure SECRET_KEY in the Vercel project environment variables.")
        if not app.config["DATABASE_URL"].startswith(("postgres://", "postgresql://")):
            raise RuntimeError("Configure a persistent PostgreSQL DATABASE_URL in Vercel; SQLite is not supported there.")

    app.teardown_appcontext(db.close_conn)

    @app.errorhandler(db.DatabaseUnavailable)
    def database_unavailable(_error):
        g.user = None
        response = render_template("erro_banco.html")
        return response, 503, {"Retry-After": "30"}

    @app.before_request
    def carregar_sessao():
        if request.endpoint == "static":
            return
        g.user = None
        uid = session.get("uid")
        if uid:
            u = db.one("SELECT id, nome, email, matricula, curso, ativo FROM usuario WHERE id=?", (uid,))
            if u and u["ativo"]:
                g.user = u
            else:
                session.clear()
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            enviado = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not secrets.compare_digest(enviado.encode(), session["csrf"].encode()):
                abort(400)

    @app.after_request
    def cabecalhos(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(self)"
        return resp

    @app.context_processor
    def contexto():
        user = getattr(g, "user", None)
        n = services.nao_lidas(user["id"]) if user else 0
        mostrar_painel = services.tem_acesso_painel(user["id"]) if user else False
        mostrar_admin = services.is_admin_email(user["email"]) if user else False
        return {
            "csrf_token": session.get("csrf", ""),
            "nao_lidas": n,
            "mostrar_painel": mostrar_painel,
            "mostrar_admin": mostrar_admin,
        }

    @app.template_filter("dt")
    def fmt_dt(v):
        return v.strftime("%d/%m/%Y %H:%M") if isinstance(v, datetime) else (v or "")

    @app.template_filter("dt_input")
    def fmt_dt_input(v):
        return v.strftime("%Y-%m-%dT%H:%M") if isinstance(v, datetime) else (v or "")

    for code, msg in ((400, "Requisição inválida ou sessão expirada. Recarregue a página."),
                      (403, "Você não tem permissão para acessar esta página."),
                      (404, "Página não encontrada.")):
        app.register_error_handler(code, lambda e, c=code, m=msg: (render_template("erro.html", codigo=c, mensagem=m), c))

    from .views import bp
    app.register_blueprint(bp)

    from .cli import registrar
    registrar(app)
    return app
