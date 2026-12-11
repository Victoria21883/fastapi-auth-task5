from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.mailer import ResetMailer


def test_smtp_message_and_starttls():
    settings = SimpleNamespace(smtp_host='smtp.example.com', smtp_port=587,
        smtp_starttls=True, smtp_username='smtp-user', smtp_password='smtp-secret',
        mail_from='no-reply@example.com')
    smtp = MagicMock()
    with patch('app.mailer.smtplib.SMTP') as connect:
        connect.return_value.__enter__.return_value = smtp
        ResetMailer(settings).send('alice@example.com', 'code-only-in-email')
    connect.assert_called_once_with('smtp.example.com',587,timeout=5)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with('smtp-user','smtp-secret')
    message = smtp.send_message.call_args.args[0]
    assert message['To'] == 'alice@example.com'
    assert 'code-only-in-email' in message.get_content()
    assert '10 минут' in message.get_content()


def test_mailpit_needs_no_credentials_or_starttls():
    settings = SimpleNamespace(smtp_host='mailpit', smtp_port=1025,
        smtp_starttls=False,smtp_username='',smtp_password='',mail_from='no-reply@example.test')
    with patch('app.mailer.smtplib.SMTP') as connect:
        smtp = connect.return_value.__enter__.return_value
        ResetMailer(settings).send('alice@example.com','code')
    smtp.starttls.assert_not_called()
    smtp.login.assert_not_called()
    smtp.send_message.assert_called_once()
