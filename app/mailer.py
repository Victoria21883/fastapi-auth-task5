import smtplib
import ssl
from email.message import EmailMessage


class ResetMailer:
    """Mailpit locally; configurable SMTP for an actual deployment."""
    def __init__(self, settings):
        self.settings = settings

    def send(self, recipient: str, code: str):
        settings = self.settings
        message = EmailMessage()
        message['From'] = settings.mail_from
        message['To'] = recipient
        message['Subject'] = 'Сброс пароля · FastAPI Task 4'
        message.set_content(
            'Получен запрос на сброс пароля.\n\n'
            f'Ваш одноразовый код:\n{code}\n\n'
            'Код действует 10 минут и принимается только один раз.\n'
            'Передайте его в поле code запроса POST /api/auth/password/reset/confirm.\n'
            'Если вы не запрашивали сброс, проигнорируйте письмо.\n')
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
