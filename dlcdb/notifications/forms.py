# SPDX-FileCopyrightText: 2026 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from crispy_forms.helper import FormHelper
from crispy_forms.layout import Column, Layout, Row
from django import forms
from django.conf import settings
from django.db.models.fields import BLANK_CHOICE_DASH
from django.utils.translation import gettext_lazy as _

from dlcdb.theme.forms import add_bootstrap_classes

from .intervals import INTERVAL_DETAILS, NotificationInterval
from .models import EmailConfiguration, Subscription


class ReportSubscriptionForm(forms.ModelForm):
    """
    User-facing form for report subscriptions. The subscriber is never a form
    field: the view passes an unsaved Subscription(subscriber=person) instance
    so the model clean() (uniqueness etc.) sees it during validation.
    """

    class Meta:
        model = Subscription
        fields = ["event", "condition", "interval", "notify_no_updates"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["event"].choices = BLANK_CHOICE_DASH + [(e.value, e.label) for e in Subscription.REPORT_EVENTS]

        # LICENCE_EXPIRES is only used by license subscriptions.
        self.fields["condition"].choices = [
            (value, label)
            for value, label in self.fields["condition"].choices
            if value != Subscription.ConditionChoices.LICENCE_EXPIRES
        ]

        # Mirror the intervals the model clean() accepts for report
        # subscriptions (evaluated at request time, not import time, so
        # DEBUG overrides in tests take effect).
        excluded_intervals = {NotificationInterval.POINT_IN_TIME}
        if not settings.DEBUG:
            excluded_intervals |= {NotificationInterval.IMMEDIATELY, NotificationInterval.HOURLY}
        self.fields["interval"].choices = [
            (interval.value, INTERVAL_DETAILS[interval]["display_name"])
            for interval in NotificationInterval
            if interval not in excluded_intervals
        ]

        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Row(
                Column("event", css_class="col-md-3"),
                Column("condition", css_class="col-md-3"),
                Column("interval", css_class="col-md-3"),
                Column("notify_no_updates", css_class="col-md-3 align-self-center"),
            ),
        )


class EmailConfigurationForm(forms.ModelForm):
    """
    Settings › Email. The password never goes to the browser, as on Settings › LDAP:
    a stored one shows as dots, an empty field keeps it. A changed host needs it typed
    again, so the stored password never goes to a server someone just typed in.
    """

    # The same length whatever the password's: the dots say only that one is stored.
    PASSWORD_MASK = "•" * 12

    class Meta:
        model = EmailConfiguration
        fields = ["host", "port", "use_tls", "use_ssl", "username", "password"]
        widgets = {
            # Browsers ignore "off" on password fields and fill in the user's own login.
            "password": forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # An empty field means "keep", so it starts empty and only a typed
        # password counts as a change (for the journal entry too).
        self.initial["password"] = ""
        if self.instance.password:
            self.fields["password"].widget.attrs["placeholder"] = self.PASSWORD_MASK
            self.fields["password"].help_text = _("A password is stored; leave the field as it is to keep it.")
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("password"):
            if self.instance.password and "host" in self.changed_data:
                self.add_error("password", _("The host changed: enter the password again."))
            else:
                cleaned_data["password"] = self.instance.password
        return cleaned_data
