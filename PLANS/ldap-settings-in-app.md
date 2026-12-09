<!--
SPDX-FileCopyrightText: Thomas Breitner

SPDX-License-Identifier: CC0-1.0
-->

# LDAP settings in the app: from `.env` into DLCDB

**Status:** batches 1 to 5 done; next: batch 6, the wrap-up. Started 2026-12-09, a second review merged the same day. This is a living document.

## The goal

Administrators set up LDAP in DLCDB itself, at runtime, like the HR sync. Nothing LDAP-related stays in `.env`. Every installation ships LDAP support; using it is the administrator's choice on the LDAP page.

Today the LDAP setup is 12 variables in `.env` (`AUTH_LDAP`, `LDAP_VARIANT`, `AUTH_LDAP_*`). `dlcdb/settings/base.py` turns them into django-auth-ldap settings when the process starts, so:

- only someone with access to the server can change them, and only with a restart;
- a typo shows only at someone's login (DECISIONS.md › Pitfalls: an empty group search empties every mirrored group, and the login still succeeds);
- the tests depend on the developer's `.env` and need a subprocess (`accounts/tests/test_ldap_settings.py`).

## How it can work

- **django-auth-ldap reads its settings through a property:** `LDAPBackend.settings` (`django_auth_ldap/backend.py`) builds an `LDAPSettings` from `django.conf.settings`. `EmailLDAPBackend` overrides it to build one from a DB singleton instead. The library stays unchanged.
- **Django creates a new backend object on every `authenticate()`, `get_user()` and permission check** (`load_backend`), so a change applies at the next login, in every worker, without a restart.
- **DLCDB already has the pattern:** `UdbSyncConfiguration` (`dataexchange/models.py`) is a singleton with a URL and a secret, and its page uses `theme.settings_page`.

Other projects: NetBox, Nautobot and GitLab keep auth in config files. AWX (Django; encrypted bind password, later "Authenticators"), Snipe-IT (with a test button) and Mattermost put it in the app. DLCDB is of the second kind: its settings hub already follows Snipe-IT.

## Decisions taken

- **The LDAP code lives in its own app, `dlcdb/ldapadapter`: our wrapper around python-ldap and django-auth-ldap.**
  - Nothing outside the app imports `ldap` or `django_auth_ldap`. Other apps ask through the functions in its `models.py` (`is_enabled`, `is_ldap_account`, `mirrored_group_ids`).
  - Dependencies run one way: `accounts` → `ldapadapter` → `core`.
  - The contract is the `__init__.py` docstring, like `core`'s, with no import test:
    - `models.py`, `backends.py` and `directory.py` import no DLCDB app except `dlcdb.core.models` (`SingletonBaseModel`, the encrypted field);
    - the user model comes through `get_user_model()`;
    - the UI (forms, views, templates, navigation) uses `theme`, `journal` and `core.utils`, like every app.
  - The app label and the model's place are fixed now: they would be expensive to move later (tables, migrations, the M2M table). A package keeps the label.
  - The groups list (batch 4) stays in `accounts`: it is a group screen with `accounts`' rules (lockout, rights), and it calls the app.
  - Named after its role, not after login: it also holds the group search and the Test, and later LDAP features. No module is named `ldap.py`. Our classes are `Ldap…`; the library's `LDAP…` names appear only inside the app.
  - Not in `accounts` (the plan until now): the libraries would spread through it, and an extraction would move a model between apps.
  - Not a separate package now: its API would be shaped by one project, and it would need releases, CI and translations of its own. Once a second project (Wagtail) wants it, the modules without UI move out and keep the label.
- **One LDAP settings page, superuser-only:** whoever edits it could point DLCDB at their own directory and log in as superuser, or collect the bind password. Not a group permission.
  - Fields: enabled, server URI, bind DN, bind password, variant (`msad`/`openldap`), users DN, groups DN, group filter, and the login, staff and superuser group DNs.
  - **No model permissions** (`default_permissions = ()`): one would be offered on the group page, and the page doesn't check it. Not in the admin.
  - **All fields are required while LDAP is on,** as in `.env` today: no anonymous bind, all three group DNs. Checked on save: the DNs parse (`ldap.dn.str2dn`), the URI is `ldap://` or `ldaps://` (no StartTLS, as today), and the group filter is in parentheses (django-auth-ldap wraps it in `(&…)`).
  - **The bind password is write-only, like the HR token:** an empty field keeps it. A changed server URI needs it typed again, at Save and at Test, so the stored password never goes to a server someone just typed in. The field has `autocomplete="new-password"`: browsers ignore `off` on password fields and fill in the administrator's own login.
  - **Switching LDAP off is refused to a user logged in through LDAP:** it would end their session, and they have no local password (DECISIONS.md › no locking oneself out). They log in with a local account first.
  - The save is journaled, naming the changed fields, never their values (`theme.settings_page`).
- **The secrets are encrypted in the DB: the bind password and the HR API token,** both write-only in their forms. Fernet from `cryptography` (a new core dependency); `MultiFernet` over `SECRET_KEY` and `SECRET_KEY_FALLBACKS` keeps key rotation working. Not plain text like the HR token today (a DB dump would leak them). Not one secret encrypted and the other not.
  - The keys come from Django's `salted_hmac` with a salt of their own, so they differ from every other use of `SECRET_KEY`.
  - A `TextField`: a 255-character secret becomes 420 characters.
  - An empty secret is stored empty. One that can't be decrypted (another `SECRET_KEY`) counts as not set and logs a warning (journal). The page asks for it again, nothing crashes, and a save drops it. Not a version prefix on the ciphertext: empty stays empty, and `MultiFernet` covers key rotation.
- **Nothing LDAP-related in `.env`, not even an off switch.** Local accounts are checked first, so `./manage.py changepassword` or `createsuperuser` is the way back in when the LDAP settings are broken.
- **No import of the old `.env` values:** administrators enter them on the page after the update. Not a data migration (pytest's test DB would import a developer's LDAP `.env`), not a management command (code for a one-time step). Not a system check that warns about leftover `AUTH_LDAP*` lines either, for the same reason: NEWS says to delete them.
- **`django-auth-ldap` is a core dependency; DLCDB without LDAP support is no longer offered.** The `ldap` extra and `requirements/prod-ldap.txt` go. Every installation builds `python-ldap` (PyPI has no wheels for it), so it needs `libldap2-dev libsasl2-dev python3-dev gcc`, also where LDAP is never used. Not the extra kept beside the page: an on/off switch for administrators would then also depend on what was installed.
- **The LDAP backend is always registered,** and does nothing while LDAP is off. Switching it off logs LDAP users out at once: `get_user` checks the switch, as removing `AUTH_LDAP=true` does today.
  - `get_user` reads only the switch: one query per request of an LDAP session (`filter(enabled=True).exists()`). Not `load()`: it is a `get_or_create`, and it decrypts. Not Django's cache: `LocMemCache` is per worker, so a switch-off would reach the other workers late.
  - `get_group_permissions` returns nothing. Django asks every backend at each failed `has_perm`, and the library reads its settings there: a query per check. DLCDB uses neither `FIND_GROUP_PERMS` nor `AUTHORIZE_ALL_USERS`.
  - Connection options are set in code:
    - `OPT_NETWORK_TIMEOUT` and `OPT_TIMEOUT`: a stalled server must not hold a worker;
    - `OPT_REFERRALS: 0`: Active Directory returns referrals at the domain root.
  - django-auth-ldap's warnings go to the journal: an unreachable server, a rejected bind account. A wrong user password logs at debug only.
- **The login gate stays:** the login, staff and superuser groups, by DN.
- **Mirrored groups are chosen on a list of the LDAP groups,** under Groups, from the group search. Mirroring stays django-auth-ldap's, by name (`MIRROR_GROUPS` becomes the names of the ticked groups).
  - **A tick** creates the DLCDB group with the LDAP group's name, or takes over an existing group of that name. Members join at their next login.
  - **An untick revokes:** the LDAP accounts (no usable password, as `_is_ldap_account`) leave the group at once; local accounts stay. It asks first, like the tenant matrix. It is refused if it would take away the editor's own `change_group` (`may_still_change_groups`).
  - **A mirrored group the search no longer finds** is marked "not found in LDAP".
  - **Rights:** creating groups and changing members (`add_group`, `change_group`, `change_customuser`), all three.
  - **With LDAP off, no group counts as mirrored,** as today; the ticks are kept for when it is switched on again.
  - **One place for the relation,** as with the tenant matrix: the group page shows the LDAP badge with name and members read-only, as today, and links to the list.
  - Not a name list on the LDAP page (typos), not ticks on the group page (a group must exist before it can be ticked), not an LDAP group DN per DLCDB group (own mirroring code beside the library's). Not auto-creating groups at login or on `post_migrate`: an auto-created group has no permissions and no tenants, so the administrator had to act anyway.

## The batches

### Batch 1: LDAP support always installed

- `pyproject.toml`: `django-auth-ldap` from the `ldap` extra (and from `dev`) into `dependencies`; the `ldap` extra goes.
- `Makefile`: no `prod-ldap.txt`; `container.txt` without `--extra ldap`; `requirements.txt` links to `prod.txt`. Delete `requirements/prod-ldap.txt`, regenerate the lock files without `--upgrade` (only the moved dependency changes).
- The GitHub workflows (`docs.yml`, `release.yml`) install the LDAP/SASL headers before `pip install -r requirements/prod.txt`; the release's wheel smoke test (`scripts/build_wheel.sh`) builds `python-ldap` too.
- Docs:
  - `docs/betrieb/setup.md`: no `[ldap]`, the build packages are always needed, one production lock file, "Try a release" with the `apt-get` line.
  - `docs/betrieb/development.md`: the lock file table, the constraints example, the release test variants. The `python:3.12-slim` variant now needs the `apt-get` line, and the LDAP variant goes.
- Code:
  - Drop the two `importorskip` and `test_auth_backends_import_without_django_auth_ldap` (`test_login.py`).
  - Drop the "only with the `ldap` extra" notes in `ldap_backends.py` and `settings/base.py`, and the comment in `container/Containerfile`.
  - `EmailLDAPBackend` stays in `accounts/ldap_backends.py` for now; batch 3 moves it.
- NEWS: LDAP support is always installed; drop `[ldap]` from the pip command (pip only warns about it), and `prod-ldap.txt` is gone.

### Batch 2: encrypted secrets

- An encrypting model field in `core` (`ldapadapter` and `dataexchange` both use it; besides `SingletonBaseModel`, it is the app's one link into `core`), a `TextField` with Fernet keys from `salted_hmac` over `SECRET_KEY` and `SECRET_KEY_FALLBACKS`. An unreadable value reads as empty and logs a warning through the `dlcdb` logger (journal).
- `dlcdb/settings/base.py` reads `SECRET_KEY_FALLBACKS` from `.env` (a list, empty by default).
- `UdbSyncConfiguration.api_token` uses the field. Its help text no longer says "stored in plain text". The migration runs in three steps:
  1. widen the column to text;
  2. encrypt the token in `RunPython`, reversible;
  3. switch to the new field.

  A historical model that already has the encrypting field would read the plain token as unreadable.
- The HR token's form field gets `autocomplete="new-password"`.
- `hr_sync` gets `@sensitive_post_parameters("api_token")`: error mails to `ADMINS` show the POST.
- The admin's `UdbSyncConfigurationForm` drops the token: `render_value=True` sends it to the browser.
- `cryptography` in `pyproject.toml`, the lock files regenerated without `--upgrade`.

### Batch 3: the LDAP settings page

- The app `dlcdb/ldapadapter`, in `INSTALLED_APPS` after `accounts`, with its contract in the `__init__.py` docstring.
- `EmailLDAPBackend` moves to `ldapadapter/backends.py` (`git mv`, with `test_ldap_backend.py`), and `AUTHENTICATION_BACKENDS` lists the new path. Sessions store that path, but the move costs nothing now: the update logs out every LDAP session anyway, since LDAP starts off.
- `LdapConfiguration`, a `SingletonBaseModel` in the app:
  - the fields above, with the bind password in the field from batch 2;
  - `default_permissions = ()`;
  - the checks above in `clean()`;
  - not registered in the admin.
- Its page (the app's views, template and `navigation.py`) goes under Settings › Users and access, through `theme.settings_page`.
  - For superusers only: everyone else gets `PermissionDenied`.
  - The view has `@sensitive_post_parameters("bind_password")`.
  - Everyone else sees it listed locked on the settings page. That needs a `superuser_only` key for nav entries (`theme.context_processors._nav_items`): a `required_permission` would be offered on the group page (`accounts/permissions.py`).
  - `_derived_by_shared_pages` (`accounts/tests/test_permissions.py`) counts only singletons that have a change permission.
- `EmailLDAPBackend`:
  - `settings` builds the `LDAPSettings` from the singleton, with the connection options above. It is cached on the backend object like the library's: a login reads it dozens of times.
  - `authenticate` returns `None` while LDAP is off or the bind password can't be read; `get_user` does while LDAP is off.
  - `get_group_permissions` always returns `set()`.
- `AUTHENTICATION_BACKENDS` always lists `EmailLDAPBackend`, after the local backend.
- `LOGGING`: the `django_auth_ldap` logger at WARNING into the journal.
- Gone:
  - the LDAP block in `dlcdb/settings/base.py`;
  - the LDAP lines in `core/templates/core/init/env.template`;
  - the subprocess tests in `test_ldap_settings.py`, replaced by plain tests in the app that build the settings from a saved singleton.
- Every reader of `settings.AUTH_LDAP_*` asks the app instead:
  - `is_ldap_mirrored` (`accounts/models.py`) and `_is_ldap_account` (`accounts/views_users.py`) move into the app's `models.py` as `mirrored_group_ids` and `is_ldap_account`;
  - `detail` (`views_users.py`), `GroupForm` and `NewUserForm` (`accounts/forms.py`) call them;
  - so do the tests that set the variables today: `test_users.py`, `test_groups.py`.
- The group list and the user page ask which groups are mirrored once, not per group (`views_groups.index`, `views_users.detail`).
- Until batch 4, nothing is mirrored, so batches 3 and 4 ship in one release.

### Batch 4: the LDAP groups list

- An `accounts` page reached from Settings › Groups and permissions (next to *New group*): a group screen with `accounts`' rules. It runs the group search (`ldapadapter/directory.py`) when it opens and shows one row per LDAP group:
  - the tick;
  - the DLCDB group, linked;
  - its member count;
  - whether it has tenants.
- The search asks only for the group type's name attribute (`attrlist`); otherwise every group's member list comes along.
- The ticked groups: an M2M from `LdapConfiguration` to `Group`, since `auth.Group` takes no field (`mirrored_groups`, already in batch 3's migration).
- A tick creates the group or takes over one of the same name. Its question names the members the group already has: local accounts stay, and can leave only after an untick, since a mirrored group's members are read-only.
- An untick removes the group from the M2M and its LDAP accounts from the group, unless it would take away the editor's own `change_group`.
- Both ask first, are journaled, and are instant toggles like the tenant matrix.
- The view needs all three rights: stack `htmx_permission_required`, which takes any one of its permissions.
- Names are taken exactly as LDAP returns them: mirroring compares them case-sensitively. Two groups with the same `cn` are one row and one DLCDB group. A name over 150 characters (`auth_group.name`) can't be ticked. The name travels in the POST, not the URL (`/`, `#`).
- Mirrored groups the search doesn't find get a row "not found in LDAP".
- LDAP unreachable: the page lists the mirrored groups from the DB with a notice.
- `SIZELIMIT_EXCEEDED` (Active Directory returns at most 1000 entries without paging): a notice to narrow the group filter.
- The connection is unbound in `finally`: warnings fail the tests.
- The group page gets the badge and a link to the list. A new group under LDAP (`GroupForm`) gets a hint that points to the list (batch 3 dropped the old one, which asked for the exact name).

### Batch 5: the Test button

- On the LDAP page, with the values in the form, before saving, also while LDAP is off (the first setup). HTMX posts into a result card, so the typed values stay in the form, the password among them.
- An empty password field means the stored one, unless the server URI changed (as at Save).
- Bind, then look up a user by email or account name (`ldapadapter/directory.py`), through `_LDAPUser` only: `populate_user` would save the user and mirror the groups. Show:
  - the DN;
  - whether the login gate lets them in;
  - the flags;
  - the LDAP groups the search finds and which of them are mirrored;
  - a missing `mail` (the login refuses the entry);
  - the DLCDB account it maps to (by `mail`): whether it still has a local password (it then logs in locally), and whether its account name is another account's username (that login fails).
- An empty user field: only the bind and the number of groups the search finds.
- Superuser only, `@sensitive_post_parameters("bind_password")`, the connection unbound in `finally`. Never shows the password.

### Batch 6: wrap-up

- **Docs:**
  - `docs/betrieb/setup.md`: the LDAP note becomes Settings › LDAP instead of `.env`. Key rotation: keep the old key in `SECRET_KEY_FALLBACKS` until both settings pages have been saved once, which re-encrypts.
  - `docs/guides/berechtigungen.md` › LDAP and its example: the page's labels instead of variable names.
  - The way back in with `changepassword`.
- **NEWS:**
  - LDAP is set up on Settings › LDAP.
  - Before the update, make sure a superuser can log in without LDAP (`createsuperuser`, `changepassword`): the update logs every LDAP user out, and LDAP superusers have no local password.
  - After the update, enter the `.env` values there and tick the groups `AUTH_LDAP_MIRROR_GROUPS` named; local accounts work meanwhile.
  - Delete the LDAP lines from `.env`: the bind password is still there in plain text.
  - Check the lines batches 2 to 4 added; the `SECRET_KEY_FALLBACKS` line names the LDAP settings too.
- **AGENTS.md:** propose to the user one line in › Architecture on `ldapadapter`'s contract, like `core`'s.
- **DECISIONS.md:** retire this plan. Add the app decision; its contract stays in the app's docstring.
  - Replace the bullets on the group search in `.env`, on mirrored names, on `AUTH_LDAP_MIRROR_GROUPS` as `True`, and on the tests reading the `.env`.
  - Drop the `post_migrate` follow-up.
  - Rename `AUTH_LDAP_GROUP_STAFF` in the LDAP follow-up.
  - Delete the plan.

## Open questions

Decide in the batch, ask when it is the user's call. None open.

## Pitfalls

- **Ticking takes effect at the next login, unticking at once** (permissions are read per request). A renamed LDAP group: untick, rename the DLCDB group, tick. Its members lose the group until their next login.
- **The update logs out every LDAP user,** LDAP superusers included, and until the values are entered, LDAP logins fail. Local accounts keep working.
- **A new `SECRET_KEY` without the old one in `SECRET_KEY_FALLBACKS`** makes both secrets unreadable: LDAP logins and the HR sync fail until the secrets are typed again. The same holds for a DB copied to another instance, and for dropping the old key before both pages have been saved again.
- **Django asks every backend at each failed `has_perm`,** on a new backend object each time. Whatever the LDAP backend reads there costs a query per check: hence `get_group_permissions` returns nothing.
- **Every installation compiles `python-ldap`:** without the LDAP/SASL headers and a compiler, `pip install` fails, also on a GitHub runner and in the `python:3.12-slim` release test.
- **django-auth-ldap demands a group search even for the gate and the flags** (`_LDAPUserGroups`), so the groups DN and filter are required while LDAP is on.

## Progress

- [x] **0.** This plan.
- [x] **1.** LDAP support always installed.
- [x] **2.** Encrypted secrets.
- [x] **3.** The LDAP settings page.
- [x] **4.** The LDAP groups list.
- [x] **5.** The Test button.
- [ ] **6.** Wrap-up.

## Decided during implementation

- **Batch 2:** the NEWS line on the encrypted HR token and `SECRET_KEY_FALLBACKS` came with the batch, not with batch 6; the field lives in `dlcdb/core/models/fields.py` (`EncryptedTextField`, with `encrypt`/`decrypt` for the migration). Its warning goes through the module's logger, a child of `dlcdb`. The admin excludes the token (`exclude`) instead of keeping a form for it. `.env`'s template names `SECRET_KEY_FALLBACKS`.

- **Batch 3:**
  - The M2M `mirrored_groups` is in the app's first migration, and `mirrored_group_ids` and the backend's `MIRROR_GROUPS` read it already: one migration for the new app, and the group tests tick a group instead of setting `AUTH_LDAP_MIRROR_GROUPS`. Nothing can be ticked in the UI until batch 4.
  - What no longer holds once mirroring goes by ticks went in batch 3: the hint asking a new group for the LDAP group's exact name, and the delete page's "LDAP creates the group again".
  - `theme.settings_page` takes `form_kwargs`: the LDAP form needs to know whether the editor logged in through LDAP (the session's backend path, `views.BACKEND`).
  - The page is `ldapadapter:configuration` at `/ldapadapter/`, titled "LDAP configuration" (the model's `verbose_name`), listed as "LDAP".
  - `authenticate` reads `filter(enabled=True).first()`, not `load()`: a failed local login doesn't create the row.
  - The server URI may list several servers separated by spaces, as libldap and the old `.env` allowed; each must be `ldap://` or `ldaps://`.
  - The connection timeouts are 5 s (connect) and 10 s (each operation); checked against a server that accepts and never answers: per-connection `OPT_TIMEOUT` ends the bind with `TIMEOUT`.
  - NEWS got its line with the batch, as in batch 2.
- **Batch 4:**
  - The list has no filter field: a narrow group filter (`(&(objectClass=group)(cn=dlcdb-*))`) keeps it short, and the `SIZELIMIT_EXCEEDED` notice asks for one. A field can follow if a directory needs it.
  - After a tick or an untick the page reloads (`HX-Refresh`) instead of swapping the row: it shows what the directory and the DB say, and the message confirms the change. Ticking is rare and deliberate; the tenant matrix's quick clicking isn't needed.
  - The list needs LDAP on. While it is off, the page says so and a tick is refused; the ticks are kept.
  - A tick doesn't search again to check the name: the three rights already allow creating a group and setting its members, and a name the search doesn't find shows as "not found in LDAP".
  - `directory.group_names` reads the names through django-auth-ldap's `LDAPSearch` and the group type's `group_name_from_info`, as mirroring does. Every failure (unreachable, bind rejected, unreadable bind password, size limit) is an `LdapSearchFailed` with the reason for the page, which then lists the mirrored groups.
  - The untick's lockout check applies only when the editor is one of the LDAP accounts that leave.
  - The tick question names the group's active accounts with a password; LDAP accounts already in it join or leave at their next login.
  - The links (the groups list, a mirrored group's members card, New group) show when LDAP is on and the user has all three rights (`views_ldap_groups.show_link`).
  - NEWS: the tick step joined batch 3's line, since both ship in one release.
- **Batch 5:**
  - The Test checks the form as if LDAP were on: a login needs every field. The fields to fix are listed in the result card; the form's own errors show at Save.
  - It is a small form of its own in the sidebar, so Enter in its user field tests instead of saving. It includes the settings form by its id (set in `detail_form_class`).
  - `directory.check` runs the group search first (the bind and the count), then `_LDAPUser` on a connection of its own; both are unbound. `group_names` takes the unsaved settings for it.
  - A user search that finds none or several entries shows as "no single entry"; the library journals a failed one.
  - The DLCDB account is named, not linked: `ldapadapter` doesn't link into `accounts`.
  - NEWS: "with a Test before saving" joined batch 3's line.

## Findings on the way
