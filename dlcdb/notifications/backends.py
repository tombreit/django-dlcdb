# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.core.mail.backends import smtp

from .models import EmailConfiguration

# Seconds. Django waits without limit: a dead server would hold a web worker or the task runner.
TIMEOUT = 10


class EmailBackend(smtp.EmailBackend):
    """
    The default mailer (``MAILERS``): Django's SMTP backend with the server of
    Settings › Email. Django creates a backend for every mail, so a change applies
    at the next one, in every process. Keyword arguments win, as with Django's own.
    """

    def __init__(self, **kwargs):
        config = EmailConfiguration.load()
        options = {
            "host": config.host,
            "port": config.port,
            "username": config.username,
            "password": config.password,
            "use_tls": config.use_tls,
            "use_ssl": config.use_ssl,
            "timeout": TIMEOUT,
        }
        super().__init__(**(options | kwargs))
