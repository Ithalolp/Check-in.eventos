from datetime import timedelta

import click

from . import db, services as sv


def registrar(app):
    @app.cli.command("init-db")
    def init_db_cmd():
        """Cria as tabelas (seguro executar mais de uma vez)."""
        db.init_db()
        click.echo("Banco inicializado.")

    @app.cli.command("seed")
    def seed_cmd():
        """Dados de DEMONSTRAÇÃO (não use em produção)."""
        db.init_db()
        senha = "Demo@12345"
        try:
            org = sv.cadastrar_usuario("Organizador Demo", "organizador@demo.edu", senha)
            op = sv.cadastrar_usuario("Operador Demo", "operador@demo.edu", senha)
        except sv.RegraNegocio as e:
            click.echo(f"Seed já aplicado ({e}).")
            return
        n = sv.agora()
        f = lambda d: d.strftime("%Y-%m-%dT%H:%M")
        eid = sv.criar_evento(org, {
            "titulo": "Semana Acadêmica de Computação (exemplo)", "descricao": "Evento fictício para demonstração.",
            "local": "Auditório Central", "limite_vagas": "50",
            "data_inicio": f(n + timedelta(days=2)), "data_fim": f(n + timedelta(days=2, hours=8)),
            "inicio_inscricao": f(n - timedelta(days=1)), "fim_inscricao": f(n + timedelta(days=2))})
        sv.inscrever_direto(eid, "Participante Demo", "aluno@demo.edu", "2026001")
        sv.adicionar_operador(eid, "operador@demo.edu")
        click.echo("Criados: organizador@demo.edu e operador@demo.edu (senha Demo@12345); aluno@demo.edu (inscrição sem senha).")
