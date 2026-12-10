import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from flask import current_app


class EmailConfigurationError(Exception):
    pass


class EmailDeliveryError(Exception):
    pass


def _enabled(value, default=False):
    if value is None:
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def send_registration_confirmation(recipient, name, event, ticket_url):
    host = os.environ.get("SMTP_HOST", "").strip()
    username = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    sender = os.environ.get("SMTP_FROM", "").strip() or username
    if not host or not sender:
        raise EmailConfigurationError("Configure SMTP_HOST e SMTP_FROM para habilitar o envio.")
    if bool(username) != bool(password):
        raise EmailConfigurationError("Configure SMTP_USER e SMTP_PASSWORD juntos.")
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
        timeout = float(os.environ.get("SMTP_TIMEOUT", "10"))
    except ValueError as exc:
        raise EmailConfigurationError("SMTP_PORT e SMTP_TIMEOUT devem ser valores numéricos.") from exc
    if not 1 <= port <= 65535 or timeout <= 0:
        raise EmailConfigurationError("SMTP_PORT ou SMTP_TIMEOUT fora do intervalo permitido.")

    starttls = _enabled(os.environ.get("SMTP_STARTTLS"), default=True)
    use_ssl = _enabled(os.environ.get("SMTP_USE_SSL"))
    if use_ssl and starttls:
        raise EmailConfigurationError("Use SMTP_STARTTLS=0 quando SMTP_USE_SSL=1.")

    event_date = event["data_inicio"].strftime("%d/%m/%Y às %H:%M")
    message = EmailMessage()
    message["Subject"] = f"Inscrição confirmada: {event['titulo']}"
    message["From"] = formataddr(("Check-in de Eventos", sender))
    message["To"] = recipient
    message.set_content(
        f"Olá, {name}!\n\n"
        f"Sua inscrição em {event['titulo']} foi confirmada.\n"
        f"Data: {event_date}\n"
        f"Local: {event['local']}\n\n"
        f"Acesse seu ingresso: {ticket_url}\n\n"
        "Até lá!\nEquipe Check-in de Eventos"
    )
    message.add_alternative(
        current_app.jinja_env.get_template("email_confirmacao.html").render(
            nome=name,
            evento=event["titulo"],
            data_evento=event_date,
            local=event["local"],
            url_ingresso=ticket_url,
        ),
        subtype="html",
    )

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(
                host, port, timeout=timeout, context=ssl.create_default_context()
            ) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as smtp:
                if starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError("O servidor SMTP recusou ou não concluiu o envio.") from exc
