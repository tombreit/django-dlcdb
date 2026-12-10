<!--
SPDX-FileCopyrightText: Thomas Breitner

SPDX-License-Identifier: CC0-1.0
-->

# NEWS

*Latest news top*

* `DLCDB_BASE_URL` is gone, delete it from `.env`: the docs link into the instance that serves them, mails use the web address of *Settings › Organization*
* *Settings › Organization* sets the web address (Django's *Sites* entry) that links in mails point to, superusers only; a hint warns superusers while it is `example.com`
* ⚡ The mail server (host, port, STARTTLS or SSL/TLS, login) is set on *Settings › Email* (superusers only, with a test mail), no longer in `.env`: enter the values there after the update, until then mail goes to `localhost:25`. Delete `EMAIL_BACKEND`, `EMAIL_HOST` and `EMAIL_PORT` from `.env`; `DEFAULT_FROM_EMAIL`, `EMAIL_SUBJECT_PREFIX` and `ADMINS` stay there
* Local accounts reset a forgotten password by mail, from *Forgot your password?* on the login page; LDAP accounts get no mail. The link uses the web address of *Settings › Organization*
* Journal: user, group and settings changes are *Success*; *Journal › Clean up* removes by age only *Info* entries (runs in which nothing changed), after a preview of what goes
* Imports and bulk decommissionings keep their log only in the journal: an import's page lists every attempt
* HR sync: every run is in the journal, unchanged ones as *Info*, a series of identical runs as its first and latest entry; *Settings › HR sync runs* and the permission `dataexchange.view_udbsyncrun` are gone, the HR sync page lists the latest runs from the journal
* ⚡ LDAP is set up on *Settings › LDAP* (superusers only, with a Test before saving), no longer in `.env`. Before the update, make sure a superuser can log in without LDAP (`createsuperuser`, `changepassword`): the update logs out every LDAP user, and LDAP logins fail until the values are entered there. Then tick the groups `AUTH_LDAP_MIRROR_GROUPS` named on *Settings › Groups and permissions › LDAP groups*, and delete the LDAP lines from `.env`, which hold the bind password in plain text
* The HR API token and the LDAP bind password are stored encrypted with `SECRET_KEY`: to change `SECRET_KEY`, put the old one into `SECRET_KEY_FALLBACKS` in `.env` until the HR API sync and the LDAP settings have each been saved once
* LDAP support is always installed: pip builds `python-ldap` on every installation, which needs `libldap-dev libsasl2-dev python3-dev gcc`; drop `[ldap]` from the pip command, and use `requirements/prod.txt` instead of `prod-ldap.txt`
* Groups: tenants are assigned only in the tenant matrix (*Settings › Tenants*); a group's page and the admin's tenant form list them
* LDAP: *Groups DN* and *Group filter* on *Settings › LDAP* say where the groups to mirror are. Active Directory: the users DN and `(objectClass=group)`, as before; Univention: `cn=groups,…` and `(objectClass=posixGroup)`, which makes mirroring work there
* LDAP: an account logs in through LDAP or with a DLCDB password, not both: its first login through LDAP removes the DLCDB password, and the user page sets none for an account without one
* Login with the email address or the username, also with LDAP (Active Directory: `sAMAccountName`, Univention: `uid`); usernames no longer follow the email
* QR codes are drawn when a page shows them, no longer stored: delete `data/media/qrcode/` on every instance; `generate_qrcodes` is gone. The room page links the room's QR code printout, and the inventory scanner ignores foreign QR codes instead of raising an alert
* Lending regulations are managed under *Settings › Lending regulations*, without the Staff flag, and the lending profile form can add one; a regulation a profile requires can't be deleted. `core.add_link` and `core.change_link` upload files anyone can download: give them to administrators only
* Lending profiles have their own list under *Settings › Lending profiles*, with search and their field history; *Settings › Lending configuration* keeps the overdue reminders
* Units and positions have their own lists, with search and sorting, under *Settings › Organizational units* and *› Positions*; a delete page that refuses names what still uses the entry
* Smallstuff catalogue: the things that can be handed out are managed under *Settings › Smallstuff catalogue*, without the Staff flag; a thing that was ever handed out can't be deleted, only renamed
* Decommissioned devices: the device list and the device page show where a removed device went, the search and the CSV export include it; *Master data › Removed records* is gone, use *Devices* with the state *Removed*
* Records: attachments (pictures, documents) are added on the record page, also to records saved long before; needs `core.add_attachment`
* Users and groups are managed in the frontend, under *Settings › Users* and *Settings › Groups and permissions*: a group's page lists only the permissions DLCDB checks, labelled and ordered like the menus, with its members and tenants; group profiles (*Daily work*, *Administration*) tick a starting set of permissions; users are created, get a new password and are deactivated there. The Staff and Superuser flags stay in the Django admin, and the docs no longer list permissions
* Tenants: the tenant page links a field history of name, contact email and groups, the ticks in the matrix included
* Settings: the gear opens one page that lists all settings by group, with a search box and a *Show all* switch
* For staff, the settings page also lists what is still only in the Django admin (users, groups, lending regulations, smallstuff catalogue, notification messages, reports, room reconcile, record editing, record attachments, HR sync runs, admin history); menu entries into the admin no longer show without the Staff flag
* Bulk import, bulk decommissioning, inventories and the SAP comparison are under *Settings › Data and tools*; the admin's *Processes* menu is gone
* Persons get a photo, positions and an organizational unit without an HR system: set on the person page, units and positions managed under *Settings › Organization* (formerly *Branding*); the person list filters by position and room. The HR sync fills the same fields
* Lending slip templates: `person.udb_person_image`, `person.udb_contract_organizational_positions` and `person.udb_contract_organization_unit` are gone; use `person.photo`, `person.organizational_positions.all|join:", "` and `person.organizational_unit`
* Lending profiles (under Settings › Lending configuration) and the HR API sync configuration are edited without the Staff flag: give `lending.add_lendingprofile`, `lending.change_lendingprofile` and `dataexchange.change_udbsyncconfiguration` to administrators only; slip templates are template code, and the HR token goes to whatever URL is set
* Overdue lendings are always highlighted in the lending list; the setting to turn that off is gone
* Lists, detail pages and save messages link the rooms, persons, tenants and master data they name; the device page's state card shows the state as its title and "New state" as a full-width button
* A new lending starts in the borrower's room, otherwise in the device's current room
* A person can be assigned to a room, by hand on the person page or by the HR sync; the person list shows the room, the room list counts a room's persons, the room page lists them. The HR sync maps the room HR names by a rule set under *HR API sync configuration* (e.g. `Gü-235-02` → `G235`), reports rooms DLCDB lacks, and keeps the room plan link as the room's website
* Rooms: *Rename rooms* gives many rooms a new number with one regular expression (e.g. `235` → `G235`), after a preview
* Add pages refuse a name that already exists in another spelling (procom, pro-com, Procom) and list similar ones while typing
* Form selects of master data, rooms and persons get buttons to open the selected entry or add a new one, which comes back preselected
* Device QR codes, record attachments and import files are served only to users who see their tenant
* Uploaded files require a permission of the pages that show them; person photos, for example, need a persons, device or lending permission
* Uploaded files under `/media/` require a login (regulation files on lent sheets stay public); remove `Alias /media` and its `<Directory>` block from the Apache configuration, or Apache keeps serving them publicly
* The API schema and its Swagger UI require a login; clients fetching the schema need their API token
* Not locatable, Remove, Restore and Recover run in the frontend, on the device page and in the inventory search, and need only their transition permission, no Staff flag; the admin opens the same screens and no longer adds ordered, room-assignment, not-locatable or removed records
* Search and filter bar: smaller, one strip of search, filters and sort
* Listings now support filtering by tenant (given the current user has multiple tenants)
* Room detail page lists the room's stock changes: when each device arrived or left, and who recorded it
* Docs moved to GitHub Pages: https://tombreit.github.io/django-dlcdb/; existing instances update the documentation URL under Branding
* Pip installation: each GitHub release carries a wheel with frontend assets, docs and collected static files; `python -m dlcdb dlcdb_init` creates the instance directory's `.env` (with a fresh secret key), `manage.py`, `wsgi.py` and a README, so the instance runs with `./manage.py` like any Django project
* Dashboard: a Journal tile counts the critical, error and warning entries of the last 30 days
* SQLite runs in WAL mode with an immediate write lock, a 20 s busy timeout and larger caches; deployments stop the task runner during `migrate`, and the huey container waits until `serve` has applied all migrations; the task runner writes a compacted, copyable `data/db/db.sqlite3.snapshot` every night at 00:30 UTC for file-based backups
* Journal: a cleanup page (Settings › Journal › Clean up) removes repeated HR sync and error entries, keeping the first and the latest, and entries older than a chosen age
* Journal: every HR sync run that created, changed or failed something gets a journal entry; unchanged runs do not; the stored runs are copied over
* Journal: deactivating and activating persons, devices, rooms and device types, device note changes on licences and deactivated users are journaled; earlier ones are copied from the admin history
* Journal: every sent notification mail and every newly failed one gets a journal entry; existing sent and failed mails are copied over
* Journal: every bulk decommissioning run gets a journal entry naming who ran it; existing decommissioning logs are copied over
* Journal: every stored import outcome (written, failed, dry run with bad rows) gets a journal entry naming who ran it; existing import logs are copied over
* Journal: logged warnings and errors, unhandled exceptions in views and failed background tasks show up in the journal; a repeat at most once per hour
* Journal: new page Settings › Journal, one read-only list of logged events, filterable by source, event, minimum level and text; needs `journal.view_journalentry`
* Person detail page lists the person's lendings, licences and smallstuff, current and past, with links to device, lending and record
* Tenants: new page Settings › Tenants to manage tenants and which groups see them, with history
* Tenants: users see the devices of all tenants their groups belong to, superusers too: give their group access to every tenant
* Every device and import needs a tenant; a hint leads to assigning the existing ones
* Devices can be copied in the frontend via "Save as new" on the detail page
* Import history in the frontend: a read-only list of all device imports with status and log; the device list can be filtered by import file
* Frontend permissions consolidated onto Django's default `view`/`add`/`change` permissions of the model each view touches. The license module now needs `core.view_licencerecord`; assign this permission to the groups that should keep access (likewise `smallstuff.view_assignedthing` and `smallstuff.add_assignedthing` for Kleinkram)
* Device state transitions are gated by dedicated `core.transition_can_*_device` permissions (Core | record); migration 0073 grants them to every group and user that held the corresponding `add_*record`/`change_lentrecord` permission, which no longer control transitions. `transition_can_restore_device` and `transition_can_recover_device` are granted to nobody
* Device search now also matches the device note
* The compiled German catalog (`django.mo`) is committed, so deployments no longer need to run `compilemessages`
* Global search on the dashboard: one term across devices, persons, rooms, lendings, licenses and smallstuff, linking to the frontend detail views; the term lives in the URL, so a search is shareable and bookmarkable
* Lending: "Return" is its own screen now, with the return date prefilled; the lending edit form can no longer end a lending
* New device attribute: "URL", an optional link to e.g. a device's own management web interface
* The device list and the lendings list frontend apps can now be exported as CSV, covering every device the active search and filters match (not just the current page).
* The device CSV export changed shape: the machine and backup encryption keys are no longer exported, nor are the qrcode path, internal ids. Timestamps are rendered in local time instead of UTC.
* All notifications (device events and periodic record reports) are now managed as *Subscriptions* in the `notifications` app; existing notification rules must be re-created in the admin. The `reporting` app only generates the report artifacts (xlsx)
* Renamed `.env` variables: `REPORTING_NOTIFY_OVERDUE_LENDERS` → `NOTIFICATIONS_NOTIFY_OVERDUE_LENDERS`, `REPORTING_NOTIFY_OVERDUE_LENDERS_TO_IT` → `NOTIFICATIONS_NOTIFY_OVERDUE_LENDERS_TO_IT`
* Dedicated `dataexchange` app with a rewritten CSV-based importer that now also supports `LENT` records
* New license management module
* Documentation served via WhiteNoise from `/docs/`, no custom webserver configs necessary for the `/docs/` endpoint
* Lending: TOS or regulations could be added to the lent sheet
* New room attribute: "website", an optional link to external space management systems
* Some tests!
* (WIP) Speed up inventorization mode by more efficient database queries
* Inventorization mode with a sleek htmx-powered interface, device listings, ability to request a room plan (if available, see `Organization > Branding`)
* Bulk relocate admin action for devices could now set new tenant and/or new device type
* Staticfiles now served via whitenoise from the Django app itself. Separate webserver configs (nginx, apache etc.) are not needed anymore for /static
* (WIP) Importer now handles record creation for more than INROOM records and could be triggered by management command `import_csv` or via bulk importer admin interface
* Device types and rooms with notes and has_note badge display in admin listings and dasboard buttons
* DLDB startup now possible without an `.env` file.
* Branding refactored to be handled in Django admin instead of the previous .env file
* Docs now on gitlab pages: https://dlcdb.pages.gwdg.de/django-dlcdb/
* Requirements now build from `setup.cfg`. See `docs/betrieb/setup.rst`
* ⚡ Refactored some parts of DLCDB. Start your instance from a clean checkout!
* ⚡ Defaults to `dev` requirements (`requirements.txt`). Use a dedicated requirements file for production, e.g. `requirements/requirement-prod-ldap.txt`)
* New mandatory `.env` variable: `DJANGO_DEBUG`
* Some setup hints implemented via Django messages framework, warns for:
  * Devices without record
  * No `is_auto_return_room` room
  * No  `is_external` room
* Enable/disable usage of LDAP authentification via new `.env` variable `AUTH_LDAP`
