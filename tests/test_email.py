import os
import unittest
from datetime import datetime
from unittest.mock import patch

from app import create_app
from app.mailer import EmailConfigurationError, send_registration_confirmation


class RegistrationEmailTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test"})
        self.event = {
            "titulo": "Encontro acadêmico",
            "data_inicio": datetime(2026, 12, 10, 14, 30),
            "local": "Auditório Central",
        }

    def test_requires_smtp_configuration(self):
        settings = {
            "SMTP_HOST": "",
            "SMTP_FROM": "",
            "SMTP_USER": "",
            "SMTP_PASSWORD": "",
        }
        with patch.dict(os.environ, settings), self.app.app_context():
            with self.assertRaises(EmailConfigurationError):
                send_registration_confirmation(
                    "pessoa@example.com", "Pessoa", self.event, "https://example.com/ingresso"
                )

    def test_sends_plain_and_html_confirmation_over_starttls(self):
        settings = {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "mailer@example.com",
            "SMTP_PASSWORD": "test-only",
            "SMTP_FROM": "mailer@example.com",
            "SMTP_STARTTLS": "1",
            "SMTP_USE_SSL": "0",
        }
        with patch.dict(os.environ, settings), patch("app.mailer.smtplib.SMTP") as smtp_factory:
            smtp = smtp_factory.return_value.__enter__.return_value
            with self.app.app_context():
                send_registration_confirmation(
                    "pessoa@example.com", "Pessoa", self.event, "https://example.com/ingresso"
                )

        smtp_factory.assert_called_once_with("smtp.example.com", 587, timeout=10.0)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("mailer@example.com", "test-only")
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "pessoa@example.com")
        self.assertIn("Inscrição confirmada", message["Subject"])
        self.assertIn("foi confirmada", message.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("Acessar meu ingresso", message.get_body(preferencelist=("html",)).get_content())


if __name__ == "__main__":
    unittest.main()
