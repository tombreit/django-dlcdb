# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
TODO: Get rid of our custom delete() and hard_delete() methods.
"""

from django.contrib import admin, messages
from django.contrib.admin.options import ActionLocation
from django.contrib.admin.utils import unquote
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group as DjangoGroup
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from dlcdb.journal.models import JournalEntry
from dlcdb.ldapadapter.models import mirrored_group_ids

from .forms import CustomUserCreationForm
from .models import CustomUser


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    model = CustomUser
    list_display = UserAdmin.list_display + ("is_active", "last_login")
    change_form_template = "accounts/customuser/change_form.html"
    actions = ["deactivate"]

    add_form = CustomUserCreationForm
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "username", "usable_password", "password1", "password2")}),
    )

    def get_actions(self, request, action_location=ActionLocation.CHANGE_LIST):
        actions = super().get_actions(request, action_location)
        # "Delete selected" would only deactivate (CustomUserQuerySet.delete())
        # while reporting a deletion; "deactivate" says what happens.
        actions.pop("delete_selected", None)
        return actions

    def change_view(self, request, object_id, form_url="", extra_context=None):
        # Same for the standard "Delete" link: the form offers the "Active"
        # checkbox to deactivate and "Delete permanently" to delete.
        extra_context = {**(extra_context or {}), "show_delete": False}
        return super().change_view(request, object_id, form_url, extra_context)

    @admin.action(description=_("Deactivate selected users"), permissions=["change"])
    def deactivate(self, request, queryset):
        """
        Inactive users can no longer log in, but keep their audit trail. With
        LDAP, the next login re-activates users who are still in the LDAP group.
        """
        if queryset.filter(pk=request.user.pk).exists():
            # An inactive user loses their session: no locking oneself out.
            self.message_user(request, _("You cannot deactivate your own account."), messages.WARNING)

        users = list(queryset.filter(is_active=True).exclude(pk=request.user.pk))
        for user in users:
            user.is_active = False
            user.save(update_fields=["is_active"])
            self.log_change(request, user, _("Deactivated."))
            JournalEntry.objects.log(
                source="accounts.admin",
                event="deactivated",
                summary=f"Deactivated user: {user}",
                user=request.user,
                subject=user,
            )

        if users:
            self.message_user(
                request,
                ngettext("%(count)d user deactivated.", "%(count)d users deactivated.", len(users))
                % {"count": len(users)},
                messages.SUCCESS,
            )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "<path:object_id>/hard-delete/",
                self.admin_site.admin_view(self.hard_delete_view),
                name="accounts_customuser_hard_delete",
            ),
        ]
        return custom_urls + urls

    def hard_delete_view(self, request, object_id, extra_context=None):
        """
        Reuse Django's delete view but call hard_delete instead of delete
        """
        # Most of this is taken directly from ModelAdmin.delete_view
        opts = self.model._meta

        obj = self.get_object(request, unquote(object_id))
        if not self.has_delete_permission(request, obj):
            raise PermissionDenied

        # The actual override: handle POST request to do hard delete
        if request.method == "POST":
            obj_display = str(obj)
            obj.hard_delete()  # This is the key difference - use hard_delete
            self.message_user(
                request,
                _('The %(name)s "%(obj)s" was permanently deleted.')
                % {
                    "name": opts.verbose_name,
                    "obj": obj_display,
                },
                level=messages.SUCCESS,
            )

            return HttpResponseRedirect(reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist"))

        # For displaying related objects, reuse Django's delete_view
        # This will show the same confirmation page as regular delete
        extra_context = extra_context or {}
        extra_context["title"] = _("Permanently delete %s") % opts.verbose_name

        # Extra context to customize the template
        extra_context["is_hard_delete"] = True

        # Return the regular delete view for confirmation page
        return super().delete_view(request, object_id, extra_context)

    class Media:
        js = ("accounts/js/defaultsorting.js",)


# Move the Django upstream "Group" admin in our "Account" admin section


class Group(DjangoGroup):
    """Instead of trying to get new user under existing `Aunthentication and Authorization`
    banner, create a proxy group model under our Accounts app label.
    Refer to: https://github.com/tmm/django-username-email/blob/master/cuser/admin.py
    """

    class Meta:
        verbose_name = _("group")
        verbose_name_plural = _("groups")
        proxy = True


admin.site.unregister(DjangoGroup)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin):
    def get_readonly_fields(self, request, obj=None):
        # LDAP finds a mirrored group by its name, as on the group page (GroupForm).
        if obj is not None and obj.pk in mirrored_group_ids():
            return ("name",)
        return super().get_readonly_fields(request, obj)
