<!--
SPDX-FileCopyrightText: Thomas Breitner

SPDX-License-Identifier: CC0-1.0
-->

# Email settings in the app: the SMTP server from `.env` into DLCDB

**Status:** batch 3 done (password reset for local accounts); next: batch 4, wrap-up. Started 2026-12-10 on the branch `email-settings`. This is a living document.

## The goal

Superusers set up the SMTP server in DLCDB itself, at runtime, as they do LDAP. Local accounts can reset a forgotten password by mail. Rule for the whole plan: stay as close to Django 6.1's own defaults, classes and patterns as possible; reinvent nothing.

Today `.env` fills `MAILERS["default"]` (`dlcdb/settings/base.py`) with `EMAIL_BACKEND` (default: console), `EMAIL_HOST` and `EMAIL_PORT`. There is no user, password or TLS, so authenticated SMTP is impossible, and a change needs server access and a restart.

Everything that mails goes through `mailers.default`: the notification outbox (`notifications/channels.py`; a failed mail is journaled once and retried at its next interval), `verify_lendings`, the error mails (`AdminEmailHandler` → `mail_admins`) and Django's password reset (public routes that nothing links to yet). So all of it follows whatever backend `MAILERS` names.

Other projects: Zulip, NetBox, paperless-ngx, Healthchecks and Weblate keep SMTP in config files; Sentry, Plane, pretix, authentik and Saleor offer it in the UI, with a test send; PostHog moved it back to env vars (2026-12). None sends `ADMINS` error mails through SMTP settings stored in the DB. DLCDB's case for the UI is the LDAP one: superusers aren't server operators, secrets are already encrypted, and Django 6.1 builds a new backend for every send, so no cache can go stale.

## Decisions taken

- **Only what Django 6.1 treats as mailer `OPTIONS` moves to the page:** the SMTP backend's `host`, `port`, `username`, `password`, `use_tls` and `use_ssl`. `EMAIL_BACKEND`, `EMAIL_HOST` and `EMAIL_PORT` leave `.env`.
  - `DEFAULT_FROM_EMAIL`, `EMAIL_SUBJECT_PREFIX` and `ADMINS` stay in `.env`: they aren't mailer options, Django reads them itself when it builds a message (`EmailMessage`, `mail_admins`). Not on the page: that would mean overriding Django (a backend that rewrites sender and subject).
  - `ADMINS` is the server operator's, like `ALLOWED_HOSTS` (user's decision).
- **`EmailConfiguration`, a `SingletonBaseModel` in `notifications`,** the app of the outbox and the mail channel.
  - Fields named as the SMTP backend's arguments, with Django's defaults (`localhost`, `25`): an instance that hasn't been set up behaves like plain Django.
  - `clean()` refuses `use_tls` together with `use_ssl`; the SMTP backend would raise.
  - The password is an `EncryptedTextField`, write-only as in `ldapadapter/forms.py`: an empty field keeps it, a changed host needs it typed again, `autocomplete="new-password"`.
  - `default_permissions = ()`, not in the admin.
- **The page *Settings › Email*:** `theme.settings_page` (journals the changed field names, never values), superusers only (`superuser_only`, group `integrations`), `@sensitive_post_parameters("password")`. Superusers only, because whoever sets the server reads every mail, reset links included. A line names the `ADMINS` from `.env`.
- **The backend, `notifications.backends.EmailBackend(smtp.EmailBackend)`:** its `__init__` loads the singleton and passes its values to `super().__init__()`; explicit keyword arguments win (Django's mailer migration guide). A fixed `timeout` of 10 s: Django's default is none, and a dead server would hold a worker. Nothing else: no on/off switch, no cache, sender and subject as Django sets them.
  - `MAILERS["default"]` is the console backend while `DEBUG`: a production DB copied to a laptop mails nobody.
- **Error mails keep Django's path** (`AdminEmailHandler` → `mail_admins` → `mailers.default`): if SMTP or the DB is down while an error is reported, the mail fails with the request, as DECISIONS.md already accepts for SMTP. `sendtestemail --admins` and `/_500/` keep working.
- **A *Send a test mail to me* button** runs Django's `sendtestemail` (`call_command`) to the user's address with the saved settings; success or the error as a message. Not a Test of unsaved values like LDAP's (an htmx partial and the password rule twice).
- **No import of the `.env` values,** as for LDAP: NEWS says to enter them on the page and delete the lines.
- **Password reset with Django's own views and URLs** (already included through `django.contrib.auth.urls`): a *Forgot your password?* link on the login page; the four pages in DLCDB's look in `dlcdb/templates/registration/`, the mail's subject and body Django's own. Local accounts only, without code of ours: `PasswordResetForm.get_users` mails only active users with a usable password, and LDAP accounts have none. The done page tells directory accounts to change their password there.

## The batches

### Batch 1: the SMTP server on *Settings › Email*

- `notifications`: the model and its migration, the form, the view and URL, a template extending `theme/_settings_base.html`, the `navigation.py` entry, `backends.py`.
- `dlcdb/settings/base.py`: `MAILERS` as above; no more `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`.
- `core/templates/core/init/env.template`: those three lines go; the `SECRET_KEY_FALLBACKS` comment names the email settings too.
- Tests: under `override_settings(MAILERS=…)` the backend carries the saved values (SMTP connects only on `open()`, no network); `use_tls` with `use_ssl`; the write-only password and the changed host; superusers only.

### Batch 2: the test mail

- A POST view that calls `sendtestemail` for `request.user.email`, a button on the page.
- Tests: the mail in `mail.outbox`; an exception becomes an error message.

### Batch 3: password reset for local accounts

- The link on the login page, the four templates.
- Tests: a local account gets the mail and its link sets a new password; an account without a usable password (LDAP) and an inactive one get none.

### Batch 4: wrap-up

- Docs: `docs/betrieb/setup.md` (Error mails → *Settings › Email*; `ADMINS`, `DEFAULT_FROM_EMAIL`, `EMAIL_SUBJECT_PREFIX` stay in `.env`; Secret key: the SMTP password is encrypted too), `docs/guides/berechtigungen.md` (reset by mail for local accounts).
- NEWS: the SMTP server is set on *Settings › Email* (enter the values after the update, delete `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT` from `.env`); local accounts reset their password by mail.
- DECISIONS.md: retire this plan. Replace the bullet "Passwords are set by an administrator, without mail", add the SMTP password to the encrypted secrets, trim the users follow-up (reset links). Delete the plan.

Batches 1 and 2 ship together. Until the values are entered after the update, mail goes to `localhost:25`; notifications that fail meanwhile are retried.

## Pitfalls

- **A DB copied to another instance without `DEBUG` carries the SMTP settings:** through a relay that admits by IP, without a password, a staging copy mails real people. Change the host there. A different `SECRET_KEY` makes the stored password unreadable (counts as not set).
- **The test runner swaps every `MAILERS` backend for locmem:** the backend's own tests override `MAILERS`.
- **Sends inside a request wait up to the timeout on a dead server:** the ad-hoc trigger, *Send now*, the password reset.
- **Reset links use the Site domain and `request.is_secure()`,** as in Django: a wrong Site domain, or a TLS proxy without `SECURE_PROXY_SSL_HEADER`, gives wrong links. The other mail links depend on the Site domain already.
- **Django doesn't rate-limit reset requests:** a known address can be flooded. A follow-up.

## Progress

- [x] **0.** This plan, the branch.
- [x] **1.** The SMTP server on *Settings › Email*.
- [x] **2.** The test mail.
- [x] **3.** Password reset for local accounts.
- [ ] **4.** Wrap-up.

## Findings on the way

- **Batch 3:** the reset link takes Django's Site domain, which only the Django admin edits (*Sites*) and which no doc mentions: a fresh instance links to `example.com`. The other mail links (reports, devices) share it. `DLCDB_BASE_URL` in `.env` is read but used nowhere. Follow-up: one source for the instance's address.
- **Batch 3:** the pages reuse Django's own sentences, so they come translated; new are only "Forgot your password?" and the LDAP sentence on the done page.
