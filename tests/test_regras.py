"""Testes das regras de negócio. Executar: python -m unittest -v   (usa SQLite temporário)."""
import hashlib
import hmac
import os
import tempfile
import threading
import unittest
from datetime import timedelta
from unittest.mock import patch

from app import create_app, db, services as sv
from app.services import RegraNegocio


def fmt(d):
    return d.strftime("%Y-%m-%dT%H:%M")


def form_evento(vagas=2, **kw):
    n = sv.agora()
    f = {"titulo": "Evento de teste", "descricao": "", "local": "Sala 1", "limite_vagas": str(vagas),
         "data_inicio": fmt(n + timedelta(hours=2)), "data_fim": fmt(n + timedelta(hours=6)),
         "inicio_inscricao": fmt(n - timedelta(days=1)), "fim_inscricao": fmt(n + timedelta(hours=1))}
    f.update(kw)
    return f


class Base(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.app = create_app({"DATABASE_URL": "sqlite:///" + self.path, "SECRET_KEY": "teste", "TESTING": True})
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.init_db()
        self.org = sv.cadastrar_usuario("Organizador", "org@t.edu", "senha1234")
        self.op = sv.cadastrar_usuario("Operador", "op@t.edu", "senha1234")
        self.eid = sv.criar_evento(self.org, form_evento())
        sv.adicionar_operador(self.eid, "op@t.edu")

    def tearDown(self):
        self.ctx.pop()
        os.remove(self.path)

    def aluno(self, n):
        return sv.cadastrar_usuario(f"Aluno {n}", f"a{n}@t.edu", "senha1234")

    def token(self, ing_id):
        return sv.token_do_ingresso(db.one("SELECT * FROM ingresso WHERE id=?", (ing_id,)))


class TestDatabaseMigrations(unittest.TestCase):
    def test_existing_user_table_gains_course_column(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        app = create_app({"DATABASE_URL": "sqlite:///" + path, "SECRET_KEY": "teste", "TESTING": True})
        ctx = app.app_context()
        try:
            ctx.push()
            db.execute(
                """CREATE TABLE usuario (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nome VARCHAR(120) NOT NULL,
                    email VARCHAR(150) NOT NULL UNIQUE,
                    senha_hash VARCHAR(255) NOT NULL,
                    matricula VARCHAR(30),
                    sem_senha BOOLEAN NOT NULL DEFAULT FALSE,
                    ativo BOOLEAN NOT NULL DEFAULT TRUE,
                    data_cadastro TIMESTAMP NOT NULL
                )"""
            )
            db.init_db()
            columns = {row["name"] for row in db.execute("PRAGMA table_info(usuario)").fetchall()}
            self.assertIn("curso", columns)
        finally:
            ctx.pop()
            os.remove(path)


class TestVercelDeployment(unittest.TestCase):
    def test_entrypoint_exports_flask_app_and_serves_public_static_assets(self):
        from index import app as vercel_app

        response = vercel_app.test_client().get("/static/css/base.css")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)

    def test_vercel_requires_persistent_postgres_database(self):
        with patch.dict(os.environ, {
            "VERCEL": "1",
            "SECRET_KEY": "test-key",
            "DATABASE_URL": "sqlite:///instance/checkin.db",
        }):
            with self.assertRaisesRegex(RuntimeError, "persistent PostgreSQL"):
                create_app()

    def test_vercel_requires_a_configured_secret_key(self):
        with patch.dict(os.environ, {
            "VERCEL": "1",
            "SECRET_KEY": "",
            "DATABASE_URL": "postgresql://db.example/checkin",
        }):
            with self.assertRaisesRegex(RuntimeError, "SECRET_KEY"):
                create_app()


class TestDatabaseUnavailable(unittest.TestCase):
    def test_postgres_connection_error_returns_degraded_503(self):
        with patch.dict(os.environ, {"VERCEL": ""}):
            app = create_app({
                "DATABASE_URL": "postgresql://db.example/checkin",
                "SECRET_KEY": "teste",
                "TESTING": True,
            })

        with patch(
            "app.db.psycopg2.connect",
            side_effect=db.psycopg2.OperationalError(
                'FATAL: password authentication failed for user "postgres"'
            ),
        ):
            response = app.test_client().get("/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["Retry-After"], "30")
        self.assertIn("Estamos reconectando.", response.get_data(as_text=True))
        self.assertNotIn("password authentication failed", response.get_data(as_text=True))


class TestInscricao(Base):
    def test_carga_horaria_opcional_criacao_edicao_e_validacao(self):
        self.assertIsNone(db.one("SELECT carga_horaria FROM evento WHERE id=?", (self.eid,))["carga_horaria"])
        eid = sv.criar_evento(self.org, form_evento(carga_horaria="8"))
        self.assertEqual(db.one("SELECT carga_horaria FROM evento WHERE id=?", (eid,))["carga_horaria"], 8)
        sv.editar_evento(eid, form_evento(carga_horaria="3"))
        self.assertEqual(db.one("SELECT carga_horaria FROM evento WHERE id=?", (eid,))["carga_horaria"], 3)
        for value in ("0", "-1", "1.5", "2147483648"):
            with self.subTest(value=value), self.assertRaises(RegraNegocio):
                sv.validar_evento(form_evento(carga_horaria=value))

    def test_rn03_inscricao_duplicada(self):
        u = self.aluno(1)
        sv.inscrever(u, self.eid)
        with self.assertRaisesRegex(RegraNegocio, "já está inscrito"):
            sv.inscrever(u, self.eid)

    def test_rn04_limite_de_vagas(self):
        sv.inscrever(self.aluno(1), self.eid)
        sv.inscrever(self.aluno(2), self.eid)
        with self.assertRaisesRegex(RegraNegocio, "esgotadas"):
            sv.inscrever(self.aluno(3), self.eid)

    def test_rn02_inscricoes_encerradas(self):
        n = sv.agora()
        eid = sv.criar_evento(self.org, form_evento(inicio_inscricao=fmt(n - timedelta(days=2)), fim_inscricao=fmt(n - timedelta(days=1))))
        with self.assertRaisesRegex(RegraNegocio, "encerradas"):
            sv.inscrever(self.aluno(1), eid)

    def test_rn05_um_ingresso_por_inscricao_e_cancelar_reinscrever(self):
        u = self.aluno(1)
        ing = sv.inscrever(u, self.eid)
        codigo_antigo = db.one("SELECT codigo_curto FROM ingresso WHERE id=?", (ing,))["codigo_curto"]
        ins = db.one("SELECT id FROM inscricao WHERE usuario_id=?", (u,))["id"]
        antigo = self.token(ing)
        sv.cancelar_inscricao(u, ins)
        self.assertEqual(sv.contar_inscritos(self.eid), 0)
        ing2 = sv.inscrever(u, self.eid)
        self.assertEqual(ing, ing2)
        self.assertNotEqual(antigo, self.token(ing2))  # token antigo deixa de valer
        self.assertNotEqual(codigo_antigo, db.one("SELECT codigo_curto FROM ingresso WHERE id=?", (ing2,))["codigo_curto"])
        with self.assertRaises(RegraNegocio):
            sv.checkin_por_token(self.eid, self.op, antigo)
        self.assertEqual(db.one("SELECT COUNT(*) AS n FROM ingresso")["n"], 1)

    def test_rn06_token_sem_dados_pessoais_e_hash_no_banco(self):
        ing = sv.inscrever(self.aluno(1), self.eid)
        t = self.token(ing)
        self.assertNotIn("a1@t.edu", t)
        row = db.one("SELECT token_hash FROM ingresso WHERE id=?", (ing,))
        self.assertNotEqual(row["token_hash"], t)
        self.assertEqual(len(t), 64)

    def test_inscricao_direta_cria_conta_sem_senha_e_codigo_curto(self):
        iid, token = sv.inscrever_direto(self.eid, "Pessoa Direta", "direta@t.edu", "M123", "Computação")
        u = db.one("SELECT * FROM usuario WHERE email='direta@t.edu'")
        ing = db.one("SELECT * FROM ingresso WHERE id=?", (iid,))
        self.assertTrue(u["sem_senha"])
        self.assertEqual(u["matricula"], "M123")
        self.assertEqual(u["curso"], "Computação")
        self.assertEqual(len(ing["codigo_curto"]), 8)
        self.assertEqual(len(token), 64)

    def test_inscricao_direta_exige_matricula(self):
        with self.assertRaisesRegex(RegraNegocio, "matrícula válida"):
            sv.inscrever_direto(self.eid, "Pessoa Direta", "direta@t.edu", "")
        self.assertIsNone(db.one("SELECT id FROM usuario WHERE email='direta@t.edu'"))

    def test_inscricao_direta_reaproveita_conta_sem_sobrescrever_dados(self):
        sv.inscrever_direto(self.eid, "Nome Original", "reuso@t.edu", "A1", "Curso original")
        outro_evento = sv.criar_evento(self.org, form_evento())
        sv.inscrever_direto(outro_evento, "Nome Alterado", "reuso@t.edu", "B2", "Outro curso")
        u = db.one("SELECT nome, matricula, curso FROM usuario WHERE email='reuso@t.edu'")
        self.assertEqual((u["nome"], u["matricula"], u["curso"]), ("Nome Original", "A1", "Curso original"))

    def test_inscricao_direta_nao_cria_usuario_quando_evento_fechado(self):
        n = sv.agora()
        futuro = sv.criar_evento(self.org, form_evento(inicio_inscricao=fmt(n - timedelta(days=2)), fim_inscricao=fmt(n - timedelta(days=1))))
        with self.assertRaisesRegex(RegraNegocio, "encerradas"):
            sv.inscrever_direto(futuro, "Visitante Teste", "orfao@t.edu", "M123")
        self.assertIsNone(db.one("SELECT id FROM usuario WHERE email='orfao@t.edu'"))

    def test_inscricao_direta_recusa_conta_com_senha(self):
        self.aluno(44)
        with self.assertRaisesRegex(RegraNegocio, "já tem conta. Entre"):
            sv.inscrever_direto(self.eid, "Aluno 44", "a44@t.edu", "M44")

    def test_inscricao_logada_salva_matricula_e_curso(self):
        uid = self.aluno(1)
        sv.inscrever(uid, self.eid, "M123", "Engenharia")
        user = db.one("SELECT matricula, curso FROM usuario WHERE id=?", (uid,))
        self.assertEqual((user["matricula"], user["curso"]), ("M123", "Engenharia"))

    def test_vagas_com_inscricoes_simultaneas(self):
        eid = sv.criar_evento(self.org, form_evento(vagas=1))
        usuarios = [self.aluno(i) for i in range(10, 16)]
        ok, falhas = [], []

        def tentar(u):
            with self.app.app_context():
                try:
                    sv.inscrever(u, eid)
                    ok.append(u)
                except RegraNegocio:
                    falhas.append(u)

        ts = [threading.Thread(target=tentar, args=(u,)) for u in usuarios]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(len(falhas), 5)


class TestCheckin(Base):
    def setUp(self):
        super().setUp()
        self.aluno_id = self.aluno(1)
        self.ing = sv.inscrever(self.aluno_id, self.eid)
        self.tok = self.token(self.ing)

    def test_checkin_ok_e_rn09_duplicidade(self):
        r = sv.checkin_por_token(self.eid, self.op, self.tok)
        self.assertEqual(r["nome"], "Aluno 1")
        with self.assertRaisesRegex(RegraNegocio, "já utilizado"):
            sv.checkin_por_token(self.eid, self.op, self.tok)
        self.assertEqual(db.one("SELECT COUNT(*) AS n FROM checkin")["n"], 1)
        tentativa = db.one("SELECT motivo FROM checkin_tentativa WHERE evento_id=?", (self.eid,))
        self.assertEqual(tentativa["motivo"], "Ingresso já utilizado")

    def test_checkin_por_codigo_curto(self):
        codigo = db.one("SELECT codigo_curto FROM ingresso WHERE id=?", (self.ing,))["codigo_curto"]
        r = sv.checkin_por_codigo(self.eid, self.op, codigo[:4] + "-" + codigo[4:].lower())
        self.assertEqual(r["nome"], "Aluno 1")

    def test_rn07_operador_nao_autorizado(self):
        outro = self.aluno(2)
        with self.assertRaisesRegex(RegraNegocio, "não está autorizado"):
            sv.checkin_por_token(self.eid, outro, self.tok)
        with self.assertRaisesRegex(RegraNegocio, "não está autorizado"):
            sv.checkin_manual(self.eid, self.aluno_id, self.ing)  # participante não opera

    def test_organizador_tambem_pode_operar(self):
        sv.checkin_por_token(self.eid, self.org, self.tok)

    def test_qr_invalido(self):
        with self.assertRaisesRegex(RegraNegocio, "inválido"):
            sv.checkin_por_token(self.eid, self.op, "x" * 64)
        tentativa = db.one("SELECT motivo FROM checkin_tentativa WHERE evento_id=?", (self.eid,))
        self.assertEqual(tentativa["motivo"], "QR não encontrado")

    def test_ingresso_de_outro_evento(self):
        outro = sv.criar_evento(self.org, form_evento())
        with self.assertRaisesRegex(RegraNegocio, "outro evento"):
            sv.checkin_por_token(outro, self.org, self.tok)
        tentativa = db.one("SELECT motivo FROM checkin_tentativa WHERE evento_id=?", (outro,))
        self.assertEqual(tentativa["motivo"], "Ingresso de outro evento")

    def test_rn10_ingresso_cancelado(self):
        ins = db.one("SELECT id FROM inscricao WHERE usuario_id=?", (self.aluno_id,))["id"]
        sv.cancelar_inscricao(self.aluno_id, ins)
        with self.assertRaisesRegex(RegraNegocio, "cancelado"):
            sv.checkin_por_token(self.eid, self.op, self.tok)
        tentativa = db.one("SELECT motivo FROM checkin_tentativa WHERE evento_id=?", (self.eid,))
        self.assertEqual(tentativa["motivo"], "Ingresso cancelado")

    def test_rn13_evento_cancelado_invalida_ingressos(self):
        sv.cancelar_evento(self.eid)
        with self.assertRaises(RegraNegocio):
            sv.checkin_por_token(self.eid, self.op, self.tok)
        self.assertEqual(db.one("SELECT status FROM ingresso WHERE id=?", (self.ing,))["status"], "cancelado")
        self.assertGreaterEqual(sv.nao_lidas(self.aluno_id), 1)

    def test_rn15_manual_segue_as_mesmas_regras(self):
        sv.checkin_manual(self.eid, self.op, self.ing)
        with self.assertRaisesRegex(RegraNegocio, "já utilizado"):
            sv.checkin_por_token(self.eid, self.op, self.tok)
        with self.assertRaisesRegex(RegraNegocio, "já utilizado"):
            sv.checkin_manual(self.eid, self.op, self.ing)

    def test_cancelar_apos_uso_e_bloqueado(self):
        sv.checkin_por_token(self.eid, self.op, self.tok)
        ins = db.one("SELECT id FROM inscricao WHERE usuario_id=?", (self.aluno_id,))["id"]
        with self.assertRaises(RegraNegocio):
            sv.cancelar_inscricao(self.aluno_id, ins)

    def test_checkin_simultaneo_so_um_vence(self):
        res = []

        def tentar():
            with self.app.app_context():
                try:
                    sv.checkin_por_token(self.eid, self.op, self.tok)
                    res.append("ok")
                except RegraNegocio:
                    res.append("falha")

        ts = [threading.Thread(target=tentar) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(res.count("ok"), 1)
        self.assertEqual(db.one("SELECT COUNT(*) AS n FROM checkin")["n"], 1)

    def test_estatisticas(self):
        sv.inscrever(self.aluno(2), self.eid)
        sv.checkin_por_token(self.eid, self.op, self.tok)
        with self.assertRaises(RegraNegocio):
            sv.checkin_por_token(self.eid, self.op, self.tok)
        s = sv.estatisticas(self.eid)
        self.assertEqual((s["inscritos"], s["presentes"], s["ausentes"], s["taxa_presenca"]), (2, 1, 1, 50.0))
        self.assertEqual(sum(x["total"] for x in s["por_hora"]), 1)
        self.assertEqual(s["ultimas"][0]["operador"], "Operador")
        self.assertEqual(s["ultimas"][0]["tipo"], "qrcode")
        self.assertEqual(s["recusas"], 1)
        self.assertEqual(s["ultimas_recusas"][0]["motivo"], "Ingresso já utilizado")


class TestHTTP(Base):
    """Fluxo pelo navegador simulado: CSRF, permissões e rotas."""

    def setUp(self):
        super().setUp()
        self.c = self.app.test_client()

    def csrf(self, client=None):
        client = client or self.c
        client.get("/login")
        with client.session_transaction() as s:
            return s["csrf"]

    def login(self, email, client=None):
        client = client or self.c
        r = client.post("/login", data={"email": email, "senha": "senha1234", "csrf_token": self.csrf(client)})
        self.assertEqual(r.status_code, 302)

    def test_post_sem_csrf_e_rejeitado(self):
        self.assertEqual(self.c.post("/login", data={"email": "x", "senha": "y"}).status_code, 400)

    def test_paginas_publicas(self):
        self.assertEqual(self.c.get("/").status_code, 200)
        self.assertEqual(self.c.get("/eventos").status_code, 200)
        self.assertEqual(self.c.get(f"/eventos/{self.eid}").status_code, 200)
        self.assertEqual(self.c.get("/eventos/9999").status_code, 404)

    def test_event_directory_searches_and_renders_event_controls(self):
        response = self.c.get("/eventos")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Evento de teste", html)
        self.assertIn('action="/eventos"', html)
        self.assertIn('data-event-sort', html)
        self.assertIn('data-event-filter="com_vagas"', html)

        empty = self.c.get("/eventos?q=nao-encontrado").get_data(as_text=True)
        self.assertIn("Nenhum evento encontrado", empty)
        self.assertNotIn('data-event-card', empty)

    def test_home_usa_proximo_evento_real(self):
        html = self.c.get("/").get_data(as_text=True)
        self.assertIn("Evento de teste", html)
        self.assertIn('href="/eventos"', html)
        self.assertIn('class="button button-secondary landing-explore-link" href="/eventos"', html)
        self.assertIn("Ordenar por", html)
        self.assertIn("Data mais próxima", html)
        self.assertIn('data-event-count-label', html)
        self.assertNotIn(">Ver evento</span>", html)
        self.assertNotIn("Ilustração abstrata · comunidade acadêmica", html)
        self.assertNotIn("DADOS ILUSTRATIVOS", html)
        self.assertNotIn("246", html)
        self.assertNotIn("na agenda", html)
        self.assertNotIn('href="/login"', html)
        self.assertNotIn('href="/cadastro"', html)

    def test_event_signup_form_requires_matricula_and_disables_autocomplete(self):
        html = self.c.get(f"/eventos/{self.eid}").get_data(as_text=True)
        self.assertIn('name="matricula" required maxlength="30" autocomplete="off"', html)
        self.assertIn('name="curso" maxlength="120" autocomplete="off"', html)
        self.assertIn('autocomplete="off"', html)

    def test_hero_shows_my_events_only_to_registered_user(self):
        user = self.aluno(88)
        self.login("a88@t.edu")
        self.assertNotIn("Meus eventos", self.c.get("/").get_data(as_text=True))
        sv.inscrever(user, self.eid)
        self.assertIn("Meus eventos", self.c.get("/").get_data(as_text=True))

    def test_contagem_checkin_exige_operador_e_reflete_presencas(self):
        url = f"/eventos/{self.eid}/checkin/contagem"
        self.assertEqual(self.c.get(url).status_code, 302)

        attendee_id = self.aluno(1)
        ingresso_id = sv.inscrever(attendee_id, self.eid)
        token = self.token(ingresso_id)
        participante = self.app.test_client()
        self.login("a1@t.edu", participante)
        self.assertEqual(participante.get(url).status_code, 403)

        operador = self.app.test_client()
        self.login("op@t.edu", operador)
        sv.checkin_por_token(self.eid, self.op, token)
        response = operador.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"presentes": 1, "inscritos": 1})
        page = operador.get(f"/eventos/{self.eid}/checkin")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="video"', page.get_data(as_text=True))
        self.assertIn(f"/eventos/{self.eid}/checkin/contagem", page.get_data(as_text=True))

    def test_detalhes_evento_mostram_informacoes_e_acesso_a_inscricao(self):
        response = self.c.get(f"/eventos/{self.eid}")
        html = response.get_data(as_text=True)
        self.assertIn("EVENTO / ABERTO", html)
        self.assertIn("Evento de teste", html)
        self.assertIn('class="text-link event-back-button" href="/eventos"', html)
        self.assertIn("<dt>Inscrições</dt>", html)
        self.assertIn("de 2 inscritos", html)
        self.assertIn('name="nome"', html)
        self.assertIn("Já tenho uma conta", html)

    def test_comprovante_publico_privado_e_verificacao(self):
        attendee = sv.cadastrar_usuario("Ana Silva", "ana@t.edu", "senha1234")
        iid = sv.inscrever(attendee, self.eid)
        sv.editar_evento(self.eid, form_evento(carga_horaria="6"))
        self.assertIsNone(sv.comprovante(iid, attendee))
        sv.checkin_por_token(self.eid, self.op, self.token(iid))
        comp = sv.comprovante(iid, attendee)
        checkin_id = db.one("SELECT id FROM checkin WHERE ingresso_id=?", (iid,))["id"]
        expected = hmac.new(
            self.app.config["SECRET_KEY"].encode(),
            f"comprovante:{checkin_id}".encode(),
            hashlib.sha256,
        ).hexdigest()[:10].upper()
        self.assertEqual(comp["codigo"], f"{checkin_id}-{expected}")
        self.assertEqual(comp["carga_horaria"], 6)
        self.assertIsNone(sv.comprovante(iid, self.aluno(2)))

        codigo = comp["codigo"]
        public = self.app.test_client()
        self.assertEqual(public.get("/verificar").status_code, 200)
        valid = public.get(f"/verificar/{codigo}")
        html = valid.get_data(as_text=True)
        self.assertEqual(valid.status_code, 200)
        self.assertIn("Ana S.", html)
        self.assertNotIn("Ana Silva", html)
        self.assertIn("Evento de teste", html)
        self.assertNotIn("ana@t.edu", html)
        self.assertIn("6 horas", self.c.get(f"/eventos/{self.eid}").get_data(as_text=True))
        final_char = "0" if expected[-1] != "0" else "1"
        invalid_signature = f"{checkin_id}-{expected[:-1]}{final_char}"
        self.assertIsNone(sv.verificar_comprovante(invalid_signature))
        invalid = public.get("/verificar/999-INVALIDO").get_data(as_text=True)
        self.assertIn("Não foi possível validar", invalid)
        self.assertNotIn("Ana Silva", invalid)
        unicode_invalid = public.get(f"/verificar/{checkin_id}-AAAAAAAAA%C3%89")
        self.assertEqual(unicode_invalid.status_code, 200)
        self.assertIn("Não foi possível validar", unicode_invalid.get_data(as_text=True))

        certificate = public.get(f"/i/{self.token(iid)}/comprovante")
        certificate_html = certificate.get_data(as_text=True)
        self.assertEqual(certificate.status_code, 200)
        self.assertEqual(certificate.headers["Cache-Control"], "private, no-store")
        self.assertEqual(certificate.headers["X-Robots-Tag"], "noindex")
        self.assertIn("6 horas", certificate_html)
        self.assertIn("Comprovante de presença emitido pelo sistema Check-in.eventos. Não substitui certificado institucional.", certificate_html)
        self.assertIn("Imprimir / salvar em PDF", certificate_html)
        self.assertIn(f"/i/{self.token(iid)}", certificate_html)
        self.assertEqual(public.get(f"/ingressos/{iid}/comprovante").status_code, 302)

        participant = self.app.test_client()
        self.login("ana@t.edu", participant)
        private = participant.get(f"/ingressos/{iid}/comprovante")
        self.assertEqual(private.status_code, 200)
        self.assertIn("private, no-store", private.headers["Cache-Control"])

    def test_encerrar_avisa_apenas_quem_entrou_com_link_publico(self):
        participante_presente = self.aluno(1)
        participante_ausente = self.aluno(2)
        iid = sv.inscrever(participante_presente, self.eid)
        sv.inscrever(participante_ausente, self.eid)
        sv.checkin_por_token(self.eid, self.op, self.token(iid))
        sv.encerrar_evento(self.eid)
        aviso = db.one(
            "SELECT mensagem, tipo FROM notificacao WHERE usuario_id=? AND evento_id=? AND tipo='comprovante_disponivel'",
            (participante_presente, self.eid),
        )
        self.assertEqual((aviso["mensagem"], aviso["tipo"]),
                         ("Seu comprovante de presença está disponível", "comprovante_disponivel"))
        self.assertIsNone(db.one(
            "SELECT id FROM notificacao WHERE usuario_id=? AND evento_id=? AND tipo='comprovante_disponivel'",
            (participante_ausente, self.eid),
        ))
        notificacoes = sv.notificacoes(participante_presente)
        self.assertEqual(notificacoes[0]["comprovante_token"], self.token(iid))
        self.assertEqual(self.c.get(f"/i/{notificacoes[0]['comprovante_token']}/comprovante").status_code, 200)

    def test_dashboard_e_resumo_final_exibem_novas_metricas(self):
        iid = sv.inscrever(self.aluno(1), self.eid)
        sv.inscrever(self.aluno(2), self.eid)
        sv.checkin_por_token(self.eid, self.op, self.token(iid))
        sv.encerrar_evento(self.eid)
        self.login("org@t.edu")
        dashboard = self.c.get(f"/eventos/{self.eid}/dashboard.json").get_json()
        self.assertEqual(dashboard["ultimas"][0]["nome"], "Aluno 1")
        self.assertEqual(dashboard["ultimas"][0]["operador"], "Operador")
        page = self.c.get(f"/eventos/{self.eid}")
        html = page.get_data(as_text=True)
        self.assertIn("Resumo final", html)
        self.assertIn("<dt>Inscritos</dt><dd class=\"mono\">2</dd>", html)
        self.assertIn("<dt>Presentes</dt><dd class=\"mono\">1</dd>", html)
        self.assertIn("<dt>Ausentes</dt><dd class=\"mono\">1</dd>", html)
        self.assertIn("Exportar CSV", html)

    def test_painel_mostra_status_ocupacao_presencas_e_atalhos(self):
        iid = sv.inscrever(self.aluno(1), self.eid)
        sv.checkin_por_token(self.eid, self.op, self.token(iid))
        self.login("org@t.edu")
        html = self.c.get("/painel").get_data(as_text=True)
        self.assertIn("ESPAÇO DO ORGANIZADOR", html)
        self.assertIn("Eventos organizados", html)
        self.assertIn("aberto", html)
        self.assertIn("Vagas preenchidas <strong>1/2</strong>", html)
        self.assertIn("Presentes <strong>1</strong>", html)
        for label in ("Dashboard", "Participantes", "Check-in"):
            self.assertIn(label, html)

    def test_painel_mostra_eventos_de_checkin_atribuidos(self):
        self.login("op@t.edu")
        html = self.c.get("/painel").get_data(as_text=True)
        self.assertIn("Check-ins atribuídos a você", html)
        self.assertIn("Evento de teste", html)
        self.assertIn(f'href="/eventos/{self.eid}/checkin"', html)

    def test_login_obrigatorio(self):
        self.assertEqual(self.c.get("/painel").status_code, 302)

    def test_painel_so_aparece_para_organizador_ou_operador(self):
        participante = self.app.test_client()
        self.aluno(1)
        self.login("a1@t.edu", participante)
        html = participante.get("/").get_data(as_text=True)
        self.assertNotIn('href="/painel"', html)
        self.assertIn('href="/meus-ingressos"', html)
        self.assertIn('href="/notificacoes"', html)

        for email in ("org@t.edu", "op@t.edu"):
            cliente = self.app.test_client()
            self.login(email, cliente)
            self.assertIn('href="/painel"', cliente.get("/").get_data(as_text=True))

    def test_login_errado(self):
        r = self.c.post("/login", data={"email": "org@t.edu", "senha": "errada!!", "csrf_token": self.csrf()}, follow_redirects=True)
        self.assertIn("incorretos", r.get_data(as_text=True))

    def test_participante_nao_acessa_painel_do_organizador(self):
        self.aluno(1)
        self.login("a1@t.edu")
        for rota in ("participantes", "dashboard", "dashboard.json", "operadores", "editar", "relatorio.csv", "checkin"):
            self.assertEqual(self.c.get(f"/eventos/{self.eid}/{rota}").status_code, 403, rota)

    def test_fluxo_completo(self):
        self.aluno(1)
        self.login("a1@t.edu")
        tk = self.csrf()
        r = self.c.post(f"/eventos/{self.eid}/inscrever", data={"csrf_token": tk, "matricula": "M001"})
        self.assertEqual(r.status_code, 302)
        iid = db.one("SELECT id FROM ingresso")["id"]
        legacy = self.c.get(f"/ingressos/{iid}")
        self.assertEqual(legacy.status_code, 302)
        self.assertTrue(legacy.headers["Location"].startswith("/i/"))
        self.assertEqual(self.c.get(legacy.headers["Location"]).status_code, 200)
        token = self.token(iid)
        op = self.app.test_client()
        self.login("op@t.edu", op)
        r = op.post(f"/eventos/{self.eid}/checkin/validar", json={"token": token}, headers={"X-CSRF-Token": self.csrf(op)})
        self.assertTrue(r.get_json()["ok"])
        r = op.post(f"/eventos/{self.eid}/checkin/validar", json={"token": token}, headers={"X-CSRF-Token": self.csrf(op)})
        self.assertEqual(r.status_code, 422)
        self.assertFalse(r.get_json()["ok"])

    def test_link_publico_embute_qr_e_tem_cabecalhos(self):
        iid = sv.inscrever(self.aluno(9), self.eid)
        public = self.app.test_client()
        self.assertEqual(public.get("/i/invalido").status_code, 404)
        response = public.get("/i/" + self.token(iid))
        self.assertEqual(response.status_code, 200)
        self.assertIn("private", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Robots-Tag"], "noindex")
        self.assertIn("data:image/png;base64,", response.get_data(as_text=True))

    def test_inscricao_direta_com_csrf_e_honeypot(self):
        data = {"csrf_token": self.csrf(), "nome": "Visitante Um", "email": "visita@t.edu", "matricula": "M007"}
        response = self.c.post(f"/eventos/{self.eid}/inscrever-direto", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].startswith("/i/"))
        spam = dict(data, email="bot@t.edu", website="preenchido")
        self.c.post(f"/eventos/{self.eid}/inscrever-direto", data=spam)
        self.assertEqual(db.one("SELECT COUNT(*) AS n FROM usuario WHERE email='bot@t.edu'")["n"], 0)

    def test_admin_requires_email_allowlist_and_can_manage_any_event(self):
        admin_client = self.app.test_client()
        self.login("op@t.edu", admin_client)
        with patch.dict(os.environ, {"ADMIN_EMAILS": "OP@T.EDU"}):
            self.assertEqual(admin_client.get("/admin").status_code, 200)
            self.assertEqual(admin_client.get(f"/eventos/{self.eid}/editar").status_code, 200)
            self.assertEqual(admin_client.get(f"/eventos/{self.eid}/participantes").status_code, 200)
            event_html = admin_client.get(f"/eventos/{self.eid}").get_data(as_text=True)
            self.assertIn('href="/admin"', event_html)
            self.assertIn("Voltar ao admin", event_html)
        with patch.dict(os.environ, {"ADMIN_EMAILS": ""}):
            self.assertEqual(admin_client.get("/admin").status_code, 403)
            self.assertEqual(admin_client.get(f"/eventos/{self.eid}/editar").status_code, 403)

    def test_um_aluno_nao_ve_ingresso_de_outro(self):
        self.aluno(1)
        self.aluno(2)
        ing = sv.inscrever(db.one("SELECT id FROM usuario WHERE email='a1@t.edu'")["id"], self.eid)
        self.login("a2@t.edu")
        self.assertEqual(self.c.get(f"/ingressos/{ing}").status_code, 404)

    def test_csv_do_organizador(self):
        iid = sv.inscrever(self.aluno(1), self.eid)
        db.execute("UPDATE usuario SET nome=? WHERE id=?", ("=Operador", self.op))
        sv.checkin_por_token(self.eid, self.op, self.token(iid))
        self.login("org@t.edu")
        r = self.c.get(f"/eventos/{self.eid}/relatorio.csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Aluno 1", r.get_data(as_text=True))
        self.assertIn("Operador", r.get_data(as_text=True).splitlines()[0])
        self.assertIn("'=Operador", r.get_data(as_text=True))
        self.assertEqual(self.c.get(f"/eventos/{self.eid}/dashboard.json").get_json()["inscritos"], 1)


if __name__ == "__main__":
    unittest.main()
