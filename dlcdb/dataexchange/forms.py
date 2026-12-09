# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django import forms
from django.contrib import messages
from django.utils.translation import gettext_lazy as _

from dlcdb.tenants.shortcuts import limit_tenant_field
from dlcdb.theme.forms import add_bootstrap_classes

from .importer import IMPORT_ERRORS, import_error_message, run_device_import
from .models import ImporterList, UdbSyncConfiguration
from .remover import set_removed_record


def _show_report(request, report):
    # Dry-run reports never carry the "error" level (hard errors raise instead).
    # Stay silent when the dry-run is fully clean — the real import's toast in
    # save_model() is the single source of truth for a successful run. Only surface
    # the dry-run when it has warnings (e.g. skipped rows) worth seeing pre-commit.
    if report.level == "success":
        return
    level = report.level if report.level != "error" else "warning"
    getattr(messages, level)(request, report.short_html())


class ImporterAdminForm(forms.ModelForm):
    def clean(self):
        cleaned_data = super().clean()
        file = cleaned_data.get("file")
        tenant = cleaned_data.get("tenant")
        import_format = cleaned_data.get("import_format")

        try:
            report_dryrun = run_device_import(
                file=file,
                tenant=tenant,
                import_format=import_format,
                user=self.request.user,
                write=False,
            )
        except IMPORT_ERRORS as error:
            self.add_error(None, import_error_message(error))
        else:
            _show_report(self.request, report_dryrun)


class DeviceImportForm(forms.ModelForm):
    """
    Frontend upload form for the two-step device import (dry run, then confirm).

    ``import_format`` is intentionally not a form field: the frontend only
    supports the internal CSV format, so the model default applies. SAP imports
    stay admin-only.
    """

    class Meta:
        model = ImporterList
        fields = ["file", "note", "tenant"]
        widgets = {
            "file": forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request

        # The model help_text is the full column list as admin-oriented HTML;
        # the frontend page explains the columns itself.
        self.fields["file"].help_text = _("CSV file in the internal format (UTF-8).")
        self.fields["note"].label = _("Note")

        limit_tenant_field(self.fields["tenant"], request.tenants)

        # Bootstrap 5 control styling, mirroring the frontend DeviceForm.
        for field in self.fields.values():
            if isinstance(field.widget, forms.Select):
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs["class"] = "form-control"

        # Bootstrap 5 server-side validation styling: a bound field that failed
        # validation renders in the invalid state (red border + icon).
        if self.is_bound:
            for name in self.errors:
                field = self.fields.get(name)
                if field is None:
                    continue  # non-field ("__all__") errors
                css = field.widget.attrs.get("class", "")
                field.widget.attrs["class"] = f"{css} is-invalid".strip()


class RemoverListAdminForm(forms.ModelForm):
    def clean(self):
        cleaned_data = super().clean()
        file = cleaned_data.get("file")
        username = self.request.user.username

        # Fail loudly: any error raised by set_removed_record propagates.
        report_dryrun = set_removed_record(file, tenants=self.request.tenants, username=username, write=False)
        _show_report(self.request, report_dryrun)


class HrSyncConfigurationForm(forms.ModelForm):
    """
    Settings › HR API sync configuration. The token is never sent to the browser:
    a stored token shows as a placeholder of dots, a typed token replaces it, an
    empty field keeps it, and "Remove token" clears it. A changed URL doesn't
    keep it: whoever changes where the sync goes has to know the token sent
    there, or the stored one would go to any URL typed in.
    """

    # The same length whatever the token's: the dots say only that one is stored.
    TOKEN_MASK = "•" * 12

    remove_api_token = forms.BooleanField(label=_("Remove token"), required=False)

    class Meta:
        model = UdbSyncConfiguration
        fields = ["enabled", "url", "api_token", "room_number_pattern", "room_number_replacement"]
        widgets = {
            # Browsers ignore "off" on password fields and fill in the user's own login.
            "api_token": forms.PasswordInput(attrs={"autocomplete": "new-password"}),
            "room_number_pattern": forms.TextInput(attrs={"class": "font-monospace"}),
            "room_number_replacement": forms.TextInput(attrs={"class": "font-monospace"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # An empty token field means "keep", so it starts empty and only a typed
        # token counts as a change (for the journal entry too).
        self.initial["api_token"] = ""
        token = self.fields["api_token"]
        if self.instance.api_token:
            token.widget.attrs["placeholder"] = self.TOKEN_MASK
            token.help_text = f"{token.help_text} {_('A token is stored; leave the field as it is to keep it.')}"
        else:
            del self.fields["remove_api_token"]
        add_bootstrap_classes(self)
        if "remove_api_token" in self.fields:
            # A toggle button in the token's input group (_hr_sync_fields.html), not a checkbox.
            self.fields["remove_api_token"].widget.attrs["class"] = "btn-check"

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("remove_api_token"):
            cleaned_data["api_token"] = ""
        elif not cleaned_data.get("api_token"):
            if self.instance.api_token and "url" in self.changed_data:
                self.add_error("api_token", _("The URL changed: enter the token again, or remove it."))
            else:
                cleaned_data["api_token"] = self.instance.api_token
        return cleaned_data
