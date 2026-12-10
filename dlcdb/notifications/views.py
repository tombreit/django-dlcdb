# SPDX-FileCopyrightText: 2026 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from dlcdb.core.models import Person
from dlcdb.theme.settings_page import settings_page

from .forms import EmailConfigurationForm, ReportSubscriptionForm
from .models import Subscription
from .reports import create_report_message
from .tasks import send_message


def _get_person(request):
    """
    The Person matching the logged-in user; there is no FK, only email.
    Matched case-insensitively against all Person email fields (mirrors
    the fields Person.get_email draws from).
    """
    email = (request.user.email or "").strip()
    if not email:
        return None
    return Person.objects.filter(
        Q(email__iexact=email)
        | Q(udb_person_email_internal_business__iexact=email)
        | Q(udb_person_email_private__iexact=email)
    ).first()


def _get_own_report_subscription(request, pk):
    return get_object_or_404(
        Subscription,
        pk=pk,
        subscriber=_get_person(request),
        event__in=Subscription.REPORT_EVENTS,
    )


def index(request):
    person = _get_person(request)

    form = None
    if person:
        instance = Subscription(subscriber=person)
        if request.method == "POST":
            form = ReportSubscriptionForm(request.POST, instance=instance)
            if form.is_valid():
                form.save()
                messages.success(request, _("Subscription added."))
                return redirect("notifications:index")
        else:
            form = ReportSubscriptionForm(instance=instance)

    subscriptions = (
        Subscription.objects.filter(subscriber=person).select_related("device").order_by("-subscribed_at")
        if person
        else Subscription.objects.none()
    )

    context = {
        "person": person,
        "subscriptions": subscriptions,
        "form": form,
    }
    return TemplateResponse(request, "notifications/index.html", context)


@require_POST
def delete(request, pk):
    subscription = _get_own_report_subscription(request, pk)
    subscription.delete()
    messages.success(request, _("Subscription deleted."))
    return redirect("notifications:index")


@require_POST
def trigger(request, pk):
    """Create and immediately send a report, without shifting the reporting window."""
    subscription = _get_own_report_subscription(request, pk)
    message = create_report_message(subscription, update_window=False)
    if message and send_message.call_local(message.id):
        messages.success(request, _("Report has been sent via email."))
    else:
        messages.warning(request, _("No report sent."))
    return redirect("notifications:index")


@require_POST
def toggle(request, pk):
    subscription = _get_own_report_subscription(request, pk)
    subscription.is_active = not subscription.is_active
    subscription.save()
    if subscription.is_active:
        messages.success(request, _("Subscription activated."))
    else:
        messages.success(request, _("Subscription deactivated."))
    return redirect("notifications:index")


# Keeps the password out of error reports.
@sensitive_post_parameters("password")
def email_configuration(request):
    """Settings › Email, for superusers only: see ``EmailConfiguration``."""
    _superusers_only(request)
    return settings_page(
        request,
        EmailConfigurationForm,
        icon="bi-envelope-at",
        template="notifications/email_configuration.html",
        context={"admins": settings.ADMINS},
    )


@require_POST
def send_test_email(request):
    """The test mail on Settings › Email: Django's ``sendtestemail`` to the user, through the saved server."""
    _superusers_only(request)
    try:
        call_command("sendtestemail", request.user.email)
    # SMTP, connection and TLS errors are all OSErrors.
    except OSError as error:
        messages.error(request, _("The test mail failed: %(error)s") % {"error": error})
    else:
        messages.success(request, _("Test mail sent to %(email)s.") % {"email": request.user.email})
    return redirect("notifications:email_configuration")


def _superusers_only(request):
    if not request.user.is_superuser:
        raise PermissionDenied(_("Only superusers may open the email settings."))
