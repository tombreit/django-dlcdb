<!--
SPDX-FileCopyrightText: Thomas Breitner

SPDX-License-Identifier: CC0-1.0
-->

# LDAP groups: one way from LDAP into DLCDB

**Status:** batch 4 done (LDAP or a password, not both); Univention postponed; next: batch 5, the wrap-up. Started 2026-12-08. This is a living document.

## The goal

Who may do what in DLCDB should follow from one short rule, with LDAP or without:

> A user's **groups** decide everything: what they may do (the groups' permissions) and which devices they see (the groups' tenants).
> With LDAP, LDAP decides at each login who may log in and who is in the mirrored groups. DLCDB decides what each group may do and see.

Without LDAP, DLCDB already works like that. With LDAP it takes more rules, and some of them contradict each other. Each batch below either removes a rule or makes the one rule hold where it doesn't yet. The batches go from easy to hard, one commit each. Three of them need a decision from you first.

## How it works today

### Without LDAP: users, groups, permissions, tenants

- A **user** is a member of **groups** (`user.groups`).
- A group has **permissions** (`Group.permissions`): the menus, pages and device state changes its members may use. Django's `ModelBackend` answers `has_perm()` from them.
- A group is ticked for **tenants** (`Tenant.groups`): its members see those tenants' devices. `CurrentTenantMiddleware` stores them as `request.tenants`, and every view filters by them.
- Two **flags** on the user stand apart from the groups:
  - *Superuser* (`is_superuser`) has every permission, without any group. A superuser still sees devices only through their groups' tenants.
  - *Staff* (`is_staff`) may open the Django admin.
- Groups are edited in two places: the group page (permissions, members, tenants) and the tenant matrix (which group sees which tenant).

This part is simple, and this plan doesn't change it.

### What LDAP adds (`AUTH_LDAP=true`)

At login DLCDB tries the local password first (`EmailModelBackend`), then LDAP (`EmailLDAPBackend`). LDAP then acts in four ways (`dlcdb/settings/base.py`, the LDAP block):

| | Setting | What LDAP decides | When |
|---|---|---|---|
| 1 | **Login gate:** `AUTH_LDAP_REQUIRE_GROUP`, `AUTH_LDAP_GROUP_STAFF`, `AUTH_LDAP_GROUP_SUPERUSERS` (full DNs) | who may log in at all | at each login |
| 2 | **Flags:** `AUTH_LDAP_USER_FLAGS_BY_GROUP` | the flags Active, Staff and Superuser | at each login |
| 3 | **Mirroring:** `AUTH_LDAP_MIRROR_GROUPS` (group names) | the members of these DLCDB groups. DLCDB creates a missing one at the first member's login | at each login |
| 4 | **`AUTH_LDAP_FIND_GROUP_PERMS`** | extra permissions: those of every DLCDB group named like one of the user's LDAP groups, mirrored or not, and without its tenants | on every request |

Mechanisms 1 to 3 fit the goal. Mechanism 4 is a second way to permissions beside the groups, and the source of most surprises.

### An example: Alice, today

In LDAP, Alice is in `dlcdb` (the gate group), `dlcdb-inventory` and `helpdesk`. `dlcdb` and `dlcdb-inventory` are mirrored, `helpdesk` isn't. DLCDB has the groups `dlcdb`, `dlcdb-inventory` (inventory permissions, tenant A) and `helpdesk` (lending permissions, tenant B).

- **Login:**
  - LDAP finds her by email or account name, and the gate lets her in.
  - She becomes Active, without Staff or Superuser.
  - Mirroring makes her a DLCDB member of `dlcdb` and `dlcdb-inventory`.
- **Every request:**
  - She sees tenant A's devices, through `dlcdb-inventory`.
  - She gets the permissions of `dlcdb` and `dlcdb-inventory` twice: once from her DLCDB memberships, and once from LDAP (mechanism 4).
  - Mechanism 4 also gives her the lending permissions of `helpdesk`, because a DLCDB group of that name exists. She doesn't get its tenant B, so she may lend but sees no device of B. The `helpdesk` page doesn't list her, and her user page doesn't show those permissions.
- **She leaves the inventory team** and IT removes her from the LDAP group: her DLCDB membership, and with it tenant A and the permissions, stays until she logs in again. Sessions last up to two weeks.
- **An administrator deactivates her in DLCDB:**
  - Her session goes on: the LDAP backend doesn't check Active when it loads a session.
  - Through mechanism 4 she keeps her groups' permissions.
  - Her next login makes her Active again. The user page says so.
- **An administrator sets a local password for her:** she can log in with either password. With the local one, LDAP isn't asked at all, so there is no gate, no flags and no mirroring. Removing her from LDAP no longer stops that login. The password page says "the user can then log in with either password".
- **On a Univention server instead of Active Directory:** mirroring probably finds no groups at all (postponed, see below), which takes her out of `dlcdb` and `dlcdb-inventory` at every login. She can still log in, but has no permissions and sees no devices.

## Where we want to end up: Alice, afterwards

- **Login:** as today.
- **Every request:**
  - She sees tenant A and has the permissions of `dlcdb` and `dlcdb-inventory`, from her DLCDB memberships only. Her user page and the group pages show exactly that.
  - `helpdesk` gives her nothing. If it should, it gets mirrored: she then shows as its member and gets its tenant B too.
- **She leaves the inventory team:** it takes effect at her next login, for permissions and devices together.
- **Deactivated in DLCDB:** she is logged out at once (batch 2). Her next login activates her again while she is in the LDAP group: LDAP owns Active (batch 3).
- **Local password:** the user page offers none to Alice's account (batch 4). One set earlier, or in the Django admin, goes with the next login through LDAP.
- **Univention:** as with Active Directory, once the postponed work is done.

| An operator's question | Today | Afterwards |
|---|---|---|
| Where do a user's permissions come from? | DLCDB groups, plus every DLCDB group named like one of their LDAP groups, checked live | Their DLCDB groups |
| Where do their devices come from? | Their DLCDB groups' tenants | Unchanged |
| When does an LDAP group change take effect? | Partly at once (mechanism 4), partly at the next login | At the next login |
| What does *Deactivate* do to an LDAP user? | Nothing they notice until their next login, which re-activates them | Logs them out at once; only LDAP locks them out |
| Can an LDAP user get around LDAP? | Yes, with a local password | No: an account logs in through LDAP or with a password, not both |
| Does mirroring work on Univention? | Probably not | Postponed |

## The batches

### Batch 1: drop the second way to permissions (easy)

- **Today:** `AUTH_LDAP_FIND_GROUP_PERMS = True` turns on mechanism 4. On every request that asks for a permission the user's groups don't grant, DLCDB asks LDAP for the user's groups. It then grants the permissions of every DLCDB group with one of those names.
  - For mirrored groups this repeats what the DLCDB membership already grants.
  - For groups that aren't mirrored it grants permissions without the tenants, invisibly.
  - It ignores Active.
- **Change:**
  - Delete `AUTH_LDAP_FIND_GROUP_PERMS = True` in `dlcdb/settings/base.py`; the library's default is `False`.
  - Also delete `AUTH_LDAP_CACHE_TIMEOUT = 0`: it is the default too, and only mattered for these per-request lookups.
  - Keep `AUTH_LDAP_ALWAYS_UPDATE_USER = True`. It is a default as well, but it states that the flags and names are refreshed at each login, which the docs rely on.
  - Add a comment above `AUTH_LDAP_MIRROR_GROUPS`: LDAP groups count only as these mirrored DLCDB groups.
- **Simpler because:** permissions and devices come from the same place, the DLCDB groups. The group page and the user page show the whole truth, and an LDAP change takes effect at one moment, the next login. DLCDB also stops querying LDAP on every request.
- **What you notice:** nothing, as long as every LDAP group that matters is mirrored. Someone newly added to a mirrored LDAP group gets the permissions at their next login instead of their next click, together with the devices.
- **Check before deploying:** in production's `./manage.py shell`, list the groups that aren't mirrored:
  `Group.objects.exclude(name__in=settings.AUTH_LDAP_MIRROR_GROUPS).values_list("name", flat=True)`.
  A group named like an LDAP group in that list gave its LDAP members its permissions until now. Add it to `AUTH_LDAP_MIRROR_GROUPS`, or they lose them. The superusers' group is harmless: superusers have every permission anyway.
  Done 2026-12-08: production has no group outside the mirror list, so nobody loses a permission.
- **Files:** `dlcdb/settings/base.py` only. No NEWS line and no docs change: nothing changes for the users.

### Batch 2: deactivating logs an LDAP user out (easy)

- **Today:** Django loads the user of a session through the backend they logged in with. `ModelBackend.get_user` returns nothing for a deactivated user, so a local account is logged out at its next click. `LDAPBackend.get_user` doesn't check Active, so an LDAP account stays logged in. Since batch 1 it has no permissions any more, but it still sees the dashboard: its tiles and charts count its tenants' devices without asking for a permission.
- **Change:** `EmailLDAPBackend.get_user` returns `None` for an inactive user, like `ModelBackend`. That is three lines, plus a test in `dlcdb/accounts/tests/test_ldap_backend.py`. `get_user` opens no LDAP connection, so the test needs no LDAP server.
- **Simpler because:** *Deactivate* means "logged out now" for every account, local or LDAP.
- **What you notice:** a deactivated LDAP user's next click lands on the login page. Their next login still makes them Active again, because LDAP owns Active (batch 3).
- **Files:** `dlcdb/accounts/ldap_backends.py` and its test. No NEWS line: it is a fix.

### Batch 3: who owns "active" (decided: LDAP)

- **Today:** mechanism 2 also sets Active at each login (`"is_active"` in `AUTH_LDAP_USER_FLAGS_BY_GROUP`). Since the gate already turns away everyone outside the LDAP groups, this mapping only does one thing: it re-activates accounts that someone deactivated in DLCDB.
- **Decided 2026-12-08: LDAP owns Active, while LDAP is in use.**
  - Offboarding happens in LDAP.
  - DLCDB's *Deactivate* logs an LDAP user out at once (batch 2). Their next login activates them again while they are in the LDAP group.
  - Without LDAP, DLCDB owns Active, as before.
- **Change:** no code. The mapping stays, with a comment in `dlcdb/settings/base.py`. The hint under *Deactivate* on the user page and `docs/guides/berechtigungen.md` › LDAP now say that deactivating only logs an LDAP user out, and that only LDAP locks them out.
- **Simpler because:** there is one place where an LDAP user's access is granted and withdrawn, the directory, and DLCDB says so where an administrator deactivates someone.
- **Files:** `dlcdb/settings/base.py`, `dlcdb/accounts/templates/accounts/users/detail.html` (a new msgid, translated by you), `docs/guides/berechtigungen.md`. No NEWS line: nothing changes for the users.

### Batch 4: an account logs in through LDAP or with a password, not both (decided: a)

- **Today:** nothing marks an account as LDAP or local.
  - An account that LDAP created has no usable password. An administrator can give it one on the user page, and the password page says "the user can then log in with either password".
  - A login with the local password skips LDAP entirely: no gate, no flags, no mirroring.
  - Taking someone out of LDAP therefore doesn't lock them out of DLCDB.
- **Decided 2026-12-08: (a).** With LDAP in use, an account is local exactly while it has a password.
  - A login through LDAP removes a local password (`EmailLDAPBackend.authenticate_ldap_user`). Only a usable one: every `set_unusable_password()` changes the session hash and logs out the user's other sessions.
  - The user page offers no password for an account without one, and the password page refuses it. The password page's hint says that the first login through LDAP removes the password.
  - A local emergency account that logs in through LDAP once loses its password.
  - Not (b), the user page alone: passwords set until now would keep working past LDAP. Not (c): the gap would stay.
- **Simpler because:** each account is one kind. An LDAP account is offboarded in LDAP, a local one with *Deactivate*.
- **Files:** `dlcdb/accounts/ldap_backends.py`, `dlcdb/accounts/views_users.py`, the user page, the password page (a changed msgid, translated by you), tests, `docs/guides/berechtigungen.md` › LDAP, a NEWS line.

### Batch 5: wrap-up

- Rewrite `docs/guides/berechtigungen.md` › LDAP around the rule:
  - the rule first, then the settings;
  - changes take effect at the next login;
  - superusers see devices only through a group with tenants. If they should, mirror the superusers' LDAP group by its name and tick its tenants.
- Move what still holds into `DECISIONS.md`, and replace the pitfall "LDAP sets a mirrored group's members and finds it by name" if it is covered there.
- Carry what is still postponed (Univention) into `DECISIONS.md` › Open follow-ups.
- Delete this plan.

## Postponed

### Mirroring on Univention

Postponed 2026-12-08: one client runs Univention, and it is handled later. Batches 1 to 3 didn't change what the group search finds, so that client is where it was. If this is still open at the wrap-up, it moves to `DECISIONS.md` › Open follow-ups.

- **Today:** the group search (`AUTH_LDAP_GROUP_SEARCH`) is `(objectClass=group)` under `AUTH_LDAP_USERS_DN` for both LDAP variants. That fits Active Directory. Univention groups are usually `posixGroup` objects under `cn=groups`, so there the search probably finds nothing.
  - Mirroring then takes the user out of every mirrored group at each login.
  - The gate and the flags still work, because they read a group by its DN and don't search. The login succeeds, and the failure stays quiet.
  - Not yet checked against a Univention server.
- **First:** an `ldapsearch` of one group on the Univention server, with its DN, `objectClass` and `memberUid`.
- **Change:**
  - A group filter per variant, `(objectClass=posixGroup)` for `openldap`.
  - A group base: possibly a new `AUTH_LDAP_GROUPS_DN` that defaults to `AUTH_LDAP_USERS_DN`, so Active Directory installations stay as they are.
  - A settings test next to `test_the_ldap_variant_picks_the_group_type_and_the_account_name`.
- **Simpler because:** the rule holds on both directories, and operators need no Univention-specific knowledge.
- **Needs from you:** the sample, from the Univention client.

## Later, outside this plan

Ideas for the same goal that this plan doesn't take on:

- **The Staff flag only opens the Django admin.** Once the admin is gone, the flag and `AUTH_LDAP_GROUP_STAFF` can go too: one flag and one LDAP setting less.
- **The Superuser flag is the one exception to the rule:** every permission without a group, but devices still through groups. LDAP administrators could instead get a mirrored group with the permissions they need, and the flag would stay with `createsuperuser` accounts. This is blocked as long as some admin functions are superuser-only, such as hard deletes and deactivating master data.

## Decisions

- **Permissions only through DLCDB group membership, like tenants:** no `AUTH_LDAP_FIND_GROUP_PERMS` (batch 1). An LDAP change takes effect at the next login. Removals already did, because the old membership kept granting until then. Not the live lookup: it granted permissions without tenants, the user page couldn't show them, it ignored Active, and it queried LDAP on every request.
- **With LDAP in use, LDAP owns Active** (batch 3): a login activates an account that was deactivated in DLCDB, and DLCDB's *Deactivate* logs an LDAP user out at once (batch 2). Not a deactivation that sticks (dropping `"is_active"` from `AUTH_LDAP_USER_FLAGS_BY_GROUP`): access would then be granted and withdrawn in two places, and a returning user would need reactivating in DLCDB by hand.
- **With LDAP in use, an account logs in through LDAP or with a password, not both** (batch 4): a login through LDAP removes a local password, and the user page offers none to an account without one. An account with a password is local: LDAP doesn't lock it out, *Deactivate* does. Not the user page alone: passwords set until then would keep working past LDAP.

## Open questions

None at the moment.

## Pitfalls

- With `AUTH_LDAP_MIRROR_GROUPS` as a list, mirroring removes the user from every listed group that LDAP doesn't return. An empty group search (wrong filter or wrong base) empties them all, and the login still succeeds.
- A working gate says nothing about the group search: the gate reads a group by its DN, while mirroring searches `AUTH_LDAP_GROUP_SEARCH`.
- Local passwords are checked first (`AUTHENTICATION_BACKENDS`): a DLCDB password that is also the LDAP password logs in locally every time, so no login through LDAP removes it. The user page shows such an account with *Password: Set*.

## Progress

- [x] **0.** This plan.
- [x] **1.** Drop `AUTH_LDAP_FIND_GROUP_PERMS`.
- [x] **2.** Deactivating logs an LDAP user out.
- [x] **3.** LDAP owns Active (decided).
- [x] **4.** LDAP or a password, not both (decided: a).
- [ ] **5.** Wrap-up.
- Postponed: mirroring on Univention.

## Findings on the way

- **The Django admin still sets a password on an LDAP account** (batch 4). A later login through LDAP with another password removes it again. Left as is: the admin is being phased out, and `DECISIONS.md` › Open follow-ups already lists its user form.
- **LDAP first in `AUTHENTICATION_BACKENDS`** would close the pitfall of a DLCDB password that is also the LDAP password. Its cost: an LDAP round trip before every local login, and a wait for the timeout while LDAP is down, which is when the emergency account is needed. Not done.
- **The tests read the developer's `.env`:** with `AUTH_LDAP=true` there, they run with LDAP on, elsewhere with it off. A test that depends on it pins `AUTH_LDAP_SERVER_URI` with `override_settings` (batch 4).
