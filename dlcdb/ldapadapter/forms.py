# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django import forms
from django.utils.translation import gettext_lazy as _

from dlcdb.theme.forms import add_bootstrap_classes

from .models import LdapConfiguration


class LdapConfigurationForm(forms.ModelForm):
    """
    Settings › LDAP. The bind password never goes to the browser, like the HR
    token: a stored one shows as dots, an empty field keeps it. A changed server
    URI needs it typed again, so the stored password never goes to a server
    someone just typed in.

    ``via_ldap``: the editor logged in through LDAP. Switching LDAP off would log
    them out, and they have no local password to log in again with.
    """

    # The same length whatever the password's: the dots say only that one is stored.
    PASSWORD_MASK = "•" * 12

    class Meta:
        model = LdapConfiguration
        fields = [
            "enabled",
            "server_uri",
            "bind_dn",
            "bind_password",
            "variant",
            "users_dn",
            "groups_dn",
            "group_filter",
            "login_group_dn",
            "staff_group_dn",
            "superuser_group_dn",
        ]
        widgets = {
            # Browsers ignore "off" on password fields and fill in the user's own login.
            "bind_password": forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        }

    def __init__(self, *args, via_ldap=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.via_ldap = via_ldap
        # An empty field means "keep", so it starts empty and only a typed
        # password counts as a change (for the journal entry too).
        self.initial["bind_password"] = ""
        if self.instance.bind_password:
            self.fields["bind_password"].widget.attrs["placeholder"] = self.PASSWORD_MASK
            self.fields["bind_password"].help_text = _("A password is stored; leave the field as it is to keep it.")
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("bind_password"):
            if self.instance.bind_password and "server_uri" in self.changed_data:
                self.add_error("bind_password", _("The server URI changed: enter the password again."))
            else:
                cleaned_data["bind_password"] = self.instance.bind_password
        if self.via_ldap and self.instance.enabled and not cleaned_data.get("enabled"):
            self.add_error(
                "enabled",
                _(
                    "You logged in through LDAP: switching it off would log you out, and your account has no "
                    "local password. Log in with a local account first."
                ),
            )
        return cleaned_data
