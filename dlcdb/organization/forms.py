# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django import forms
from django.conf import settings
from django.contrib.sites.models import Site
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from dlcdb.core.models import OrganizationalPosition, OrganizationalUnit
from dlcdb.theme.forms import add_bootstrap_classes
from dlcdb.theme.similar import SimilarNames, check_similar_names

from .models import Branding

# The logo fields take SVG only (validate_logo_image_file_extension); the file picker offers just those.
SVG_ONLY = forms.ClearableFileInput(attrs={"accept": ".svg"})


class BrandingForm(forms.ModelForm):
    # Django's Sites entry (SITE_ID), saved with the organization: links in mails
    # take its domain, the password reset mail also its name.
    site_domain = Site._meta.get_field("domain").formfield(
        help_text=_(
            "The host name links in mails point to, password reset links included, without https://: "
            "e.g. dlcdb.example.org. Only superusers change it. After a change, restart DLCDB and its task runner."
        )
    )
    site_name = Site._meta.get_field("name").formfield(help_text=_("Names this instance in the password reset mail."))

    class Meta:
        model = Branding
        fields = [
            "organization_name_en",
            "organization_name_de",
            "organization_abbr",
            "organization_url",
            "organization_street",
            "organization_zip_code",
            "organization_city",
            "organization_it_dept_name",
            "organization_it_dept_phone",
            "organization_it_dept_email",
            "organization_logo_black",
            "organization_figurative_mark",
            "room_plan",
            "documentation_url",
        ]
        widgets = {"organization_logo_black": SVG_ONLY, "organization_figurative_mark": SVG_ONLY}

    class Media:
        js = ["organization/js/contents.js"]

    def __init__(self, *args, can_change_site=False, **kwargs):
        super().__init__(*args, **kwargs)
        # From the database, not Django's cached copy: the page edits what is stored.
        self.site = Site.objects.get(pk=settings.SITE_ID)
        self.initial["site_domain"] = self.site.domain
        self.initial["site_name"] = self.site.name
        # Whoever sets the domain directs the password reset links. A disabled
        # field ignores what is posted.
        if not can_change_site:
            self.fields["site_domain"].disabled = self.fields["site_name"].disabled = True
        add_bootstrap_classes(self)

    def clean_site_domain(self):
        domain = self.cleaned_data["site_domain"]
        # Links put https:// before the domain and their path after it.
        if "/" in domain:
            raise ValidationError(_("Only the host name: no https:// and no path."))
        return domain

    def save(self, commit=True):
        if {"site_domain", "site_name"} & set(self.changed_data):
            self.site.domain = self.cleaned_data["site_domain"]
            self.site.name = self.cleaned_data["site_name"]
            self.site.save()
        return super().save(commit)


class NameForm(forms.ModelForm):
    """
    An organizational unit or a position: a name only, compared with the
    existing ones on add (theme.similar). Built per model below.
    """

    similar_names = SimilarNames(fields=("name",))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].help_text = _(
            "The HR API sync finds the entries it fills by their name: after a rename, its next run adds the old "
            "name again."
        )
        add_bootstrap_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        check_similar_names(self)
        return cleaned_data


OrganizationalUnitForm = forms.modelform_factory(OrganizationalUnit, form=NameForm, fields=["name"])
OrganizationalPositionForm = forms.modelform_factory(OrganizationalPosition, form=NameForm, fields=["name"])
