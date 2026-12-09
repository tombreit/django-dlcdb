# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""The LDAP settings, and what the other apps ask about LDAP."""

import ldap.dn
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from dlcdb.core.models.abstracts import SingletonBaseModel
from dlcdb.core.models.fields import EncryptedTextField


class LdapConfiguration(SingletonBaseModel):
    """
    Settings › LDAP: where the directory is, how DLCDB reads it, and which LDAP
    groups let users in and make them staff or superusers. While LDAP is on, every
    field is required, the bind password too: no anonymous bind.

    Superusers only, and no model permissions (a permission would be offered on the
    group pages): whoever changes it could point DLCDB at their own directory and
    log in as a superuser, or collect the bind password.
    """

    class Variant(models.TextChoices):
        ACTIVE_DIRECTORY = "msad", _("Active Directory")
        OPENLDAP = "openldap", _("OpenLDAP (Univention, for example)")

    enabled = models.BooleanField(
        default=False,
        verbose_name=_("Enabled"),
        help_text=_("Off: only local accounts log in, and whoever logged in through LDAP is logged out."),
    )
    server_uri = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Server URI"),
        help_text=_("ldaps://dc.example.org, or ldap://… unencrypted; several servers separated by spaces."),
    )
    bind_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Bind DN"),
        help_text=_("The account DLCDB searches the directory with."),
    )
    bind_password = EncryptedTextField(max_length=255, blank=True, verbose_name=_("Bind password"))
    variant = models.CharField(
        max_length=10,
        choices=Variant,
        default=Variant.ACTIVE_DIRECTORY,
        verbose_name=_("Directory type"),
        help_text=_(
            "Users log in with their email address or their account name: sAMAccountName in Active "
            "Directory, uid in OpenLDAP. Univention: OpenLDAP on ports 7389/7636, Active Directory on "
            "389/636 when Samba AD runs on the server."
        ),
    )
    users_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Users DN"),
        help_text=_("Where the user accounts are, e.g. cn=Users,dc=example,dc=org."),
    )
    groups_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Groups DN"),
        help_text=_("Where the groups are: in Active Directory usually the users DN, in Univention cn=groups,…"),
    )
    group_filter = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Group filter"),
        help_text=_(
            "Which entries there are groups: (objectClass=group) in Active Directory, (objectClass=posixGroup) in Univention."
        ),
    )
    login_group_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Login group"),
        help_text=_("The DN of the LDAP group whose members may log in."),
    )
    staff_group_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Staff group"),
        help_text=_("The DN of the LDAP group whose members get the Staff flag (the Django admin) and may log in."),
    )
    superuser_group_dn = models.CharField(
        max_length=1024,
        blank=True,
        verbose_name=_("Superuser group"),
        help_text=_("The DN of the LDAP group whose members are superusers and may log in."),
    )
    # LDAP sets the members of these groups at each login, by name.
    mirrored_groups = models.ManyToManyField(
        "auth.Group", blank=True, related_name="+", verbose_name=_("Mirrored groups")
    )

    DN_FIELDS = ["bind_dn", "users_dn", "groups_dn", "login_group_dn", "staff_group_dn", "superuser_group_dn"]
    REQUIRED_WHILE_ON = ["server_uri", *DN_FIELDS, "bind_password", "group_filter"]

    class Meta:
        verbose_name = _("LDAP configuration")
        verbose_name_plural = _("LDAP configuration")
        default_permissions = ()

    def __str__(self):
        return "LDAP configuration"

    def clean(self):
        super().clean()
        errors = {}
        if self.server_uri and not all(map(_is_server_uri, self.server_uri.split())):
            errors["server_uri"] = _("Enter ldaps://… or ldap://….")
        for name in self.DN_FIELDS:
            if getattr(self, name) and not ldap.dn.is_dn(getattr(self, name)):
                errors[name] = _("Enter a DN, e.g. cn=dlcdb,dc=example,dc=org.")
        # django-auth-ldap wraps the filter in (&…).
        if self.group_filter and not (self.group_filter.startswith("(") and self.group_filter.endswith(")")):
            errors["group_filter"] = _("Enter the filter in parentheses, e.g. (objectClass=group).")
        if self.enabled:
            for name in self.REQUIRED_WHILE_ON:
                if not getattr(self, name):
                    errors.setdefault(name, _("Required while LDAP is on."))
        if errors:
            raise ValidationError(errors)


def _is_server_uri(uri):
    """
    ldaps:// or ldap:// (no StartTLS: ldap:// is unencrypted), and a URI python-ldap
    can parse (it doesn't connect for that): the Test and the LDAP groups list can't catch it.
    """
    if not uri.lower().startswith(("ldap://", "ldaps://")):
        return False
    try:
        ldap.initialize(uri)
    except ldap.LDAPError:
        return False
    return True


def is_enabled():
    return LdapConfiguration.objects.filter(enabled=True).exists()


def is_ldap_account(user):
    """
    With LDAP, an account without a password logs in through LDAP. It gets none:
    a password would let it in past LDAP (``EmailLDAPBackend`` removes one at an LDAP login).
    """
    return not user.has_usable_password() and is_enabled()


def mirrored_group_ids():
    """The groups whose members LDAP sets at each login: the ticked ones, while LDAP is on."""
    ticks = LdapConfiguration.mirrored_groups.through.objects.filter(ldapconfiguration__enabled=True)
    return set(ticks.values_list("group_id", flat=True))


def set_mirrored(group, mirrored):
    """Tick or untick ``group`` on the LDAP groups list: whether LDAP sets its members."""
    ticks = LdapConfiguration.load().mirrored_groups
    if mirrored:
        ticks.add(group)
    else:
        ticks.remove(group)
