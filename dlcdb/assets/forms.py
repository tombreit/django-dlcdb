# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from dlcdb.core.models import Attachment, Device, DeviceType, Manufacturer, Record, Room, Supplier
from dlcdb.tenants.shortcuts import limit_tenant_field
from dlcdb.theme.forms import add_bootstrap_classes
from dlcdb.theme.related import add_related_links
from dlcdb.theme.similar import COMPANY_NOISE_WORDS, SimilarNames, check_similar_names
from dlcdb.theme.widgets import DevicePickerMultiField, IconPickerWidget, TomSelectWidget


class RelocateForm(forms.Form):
    """
    Relocate form: move one or more devices to a single target room. ``devices``
    is the multi-select device picker (each chosen device contributes its own
    hidden input, see ``theme/js/picker.js``); ``new_room`` is a single-select
    picker. The form only validates that real devices and a non-deleted room were
    chosen.

    The caller passes ``device_queryset`` (tenant-scoped) so validation rejects a
    device pk from another tenant instead of relocating it. Assigning that
    queryset also re-wires the widget, so selected cards re-render after a
    validation error with no extra plumbing.
    """

    devices = DevicePickerMultiField(
        source="move",
        queryset=Device.objects.none(),
        placeholder=_("Search by EDV/Inv. no., manufacturer, serial…"),
        error_messages={"required": _("Please select at least one device to move.")},
    )
    new_room = forms.ModelChoiceField(
        queryset=Room.objects.filter(deleted_at__isnull=True),
        widget=forms.HiddenInput,
        error_messages={"required": _("Please select a target room.")},
    )

    def __init__(self, *args, device_queryset=None, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        if device_queryset is not None:
            self.fields["devices"].queryset = device_queryset
        if request is not None:
            # Let the widget gate the selected card's admin link on the user's perm.
            self.fields["devices"].widget.user = request.user


# The forms of the state changes the device page performs itself (see
# ``views.devices.TRANSITION_FORMS``). Their fields are those of the matching admin
# add-forms, built from the Record fields so the labels match, and their
# cleaned data are the keyword arguments of the ``lifecycle.transition_*`` function.


class TransitionNoteForm(forms.Form):
    """A state change that records just a note: Missing, Restore."""

    note = Record._meta.get_field("note").formfield(widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)


class RemoveForm(TransitionNoteForm):
    """Decommissioning; attachments are added on the record page once it is saved."""

    note = None
    disposition_state = Record._meta.get_field("disposition_state").formfield()
    removed_info = Record._meta.get_field("removed_info").formfield(widget=forms.Textarea(attrs={"rows": 3}))


class RecoverForm(TransitionNoteForm):
    """A decommissioned device back into a room."""

    room = forms.ModelChoiceField(
        queryset=Room.objects.filter(deleted_at__isnull=True).order_by("number"),
        label=Record._meta.get_field("room").verbose_name,
        widget=TomSelectWidget(),
    )
    field_order = ["room", "note"]


class AttachmentForm(forms.ModelForm):
    """One file for a stored record, added on the record page."""

    class Meta:
        model = Attachment
        fields = ["title", "file"]
        # The model fields have no verbose_name.
        labels = {"title": _("Title"), "file": _("File")}
        # The form is swapped into the record page; htmx focuses autofocus after a swap.
        widgets = {"title": forms.TextInput(attrs={"autofocus": True})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)


class DeviceForm(forms.ModelForm):
    """The editable operational fields of a device.

    Audit, import and UUID values intentionally remain model data rather than
    form fields: they explain where a device came from, but are not ordinary
    operator input.
    """

    class Meta:
        model = Device
        fields = [
            "edv_id",
            "sap_id",
            "device_type",
            "is_lentable",
            "is_licence",
            "tenant",
            "manufacturer",
            "series",
            "serial_number",
            "note",
            "supplier",
            "order_number",
            "cost_centre",
            "purchase_date",
            "warranty_expiration_date",
            "contract_start_date",
            "contract_expiration_date",
            "contract_termination_date",
            "procurement_note",
            "contact_person_internal",
            "url",
            "nick_name",
            "mac_address",
            "extra_mac_addresses",
            "machine_encryption_key",
            "backup_encryption_key",
        ]
        widgets = {
            # Codes read or typed character by character are set in Plex Mono,
            # whose zero is dotted: 0 and O, 1 and l stay apart.
            "edv_id": forms.TextInput(attrs={"class": "font-monospace"}),
            "sap_id": forms.TextInput(attrs={"class": "font-monospace"}),
            "serial_number": forms.TextInput(attrs={"class": "font-monospace"}),
            "mac_address": forms.TextInput(attrs={"class": "font-monospace"}),
            # FK selects over small reference tables that benefit from
            # type-to-filter. TomSelectWidget carries the searchable-select
            # contract; theme.js enhances it client-side (same mechanism the
            # licenses/lending/inventory apps use). The large Person relation is
            # handled separately by the HTMX live-search picker (see
            # contact_person_internal below).
            "device_type": TomSelectWidget(),
            "manufacturer": TomSelectWidget(),
            "supplier": TomSelectWidget(),
            # An <input type="date"> is ISO-only, whatever the locale; without
            # `format` it renders empty and saves empty (test_native_date_widgets).
            "purchase_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "warranty_expiration_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "contract_start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "contract_expiration_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "contract_termination_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            # Grows with its text from three lines up: field-sizing ignores rows,
            # which browsers without it still use. Three lines plus .form-control's
            # padding and border.
            "note": forms.Textarea(
                attrs={
                    "rows": 3,
                    "style": "field-sizing: content; min-height: calc(3lh + .75rem + 2 * var(--bs-border-width))",
                }
            ),
            "procurement_note": forms.Textarea(attrs={"rows": 3}),
            # Rendered as a hidden field driven by the live-search person picker
            # (theme/includes/_picker.html); a full <select> of every Person is
            # what made the detail page slow. Mirrors the admin autocomplete.
            "contact_person_internal": forms.HiddenInput(),
            "extra_mac_addresses": forms.Textarea(attrs={"rows": 2, "class": "font-monospace"}),
            "machine_encryption_key": forms.Textarea(attrs={"rows": 3, "class": "font-monospace"}),
            "backup_encryption_key": forms.Textarea(attrs={"rows": 3, "class": "font-monospace"}),
        }

    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)

        limit_tenant_field(self.fields["tenant"], request.tenants)

        # Device type, manufacturer and supplier get buttons to open or add one.
        add_related_links(self, request)
        add_bootstrap_classes(self)

    def clean_is_lentable(self):
        is_lentable = self.cleaned_data["is_lentable"]
        active_record = getattr(self.instance, "active_record", None)
        if (
            self.instance.pk
            and active_record
            and active_record.record_type == Record.LENT
            and is_lentable != self.instance.is_lentable
        ):
            raise ValidationError(_("Loanability cannot be changed while this device is lent."))
        return is_lentable


class DeviceTypeForm(forms.ModelForm):
    # Compared with the existing device types on add (theme.similar). Not the
    # prefix: licence types share theirs.
    similar_names = SimilarNames(fields=("name",))

    class Meta:
        model = DeviceType
        fields = ["name", "prefix", "icon", "note"]
        widgets = {
            "prefix": forms.TextInput(attrs={"class": "font-monospace"}),
            "icon": IconPickerWidget(),
            "note": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        check_similar_names(self)
        return cleaned_data


class ManufacturerForm(forms.ModelForm):
    # Compared with the existing manufacturers on add (theme.similar).
    similar_names = SimilarNames(fields=("name",), noise_words=COMPANY_NOISE_WORDS)

    class Meta:
        model = Manufacturer
        fields = ["name", "note"]
        widgets = {
            "note": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model allows a NULL name (legacy data); a nameless manufacturer
        # renders as "None" everywhere, so the frontend requires one.
        self.fields["name"].required = True
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        check_similar_names(self)
        return cleaned_data


class SupplierForm(forms.ModelForm):
    # Compared with the existing suppliers on add (theme.similar).
    similar_names = SimilarNames(fields=("name",), noise_words=COMPANY_NOISE_WORDS)

    class Meta:
        model = Supplier
        fields = ["name", "contact", "note"]
        widgets = {
            "contact": forms.Textarea(attrs={"rows": 3}),
            "note": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Same reasoning as ManufacturerForm: no nameless suppliers.
        self.fields["name"].required = True
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        check_similar_names(self)
        return cleaned_data
