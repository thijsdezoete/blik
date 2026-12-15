import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django_ratelimit.decorators import ratelimit
from accounts.invitation_views import no_seat_text
from accounts.models import UserProfile, OrganizationInvitation, PasswordResetToken
from accounts.people import PlanFull, make_reviewee
from accounts.services import create_user_with_email_as_username
from accounts.forms import ForgotPasswordForm, FreeSignupForm, ResetPasswordForm
from core.email import send_email_changed_email, send_password_changed_email

logger = logging.getLogger(__name__)


def _send_security_notice(sender, user, *args):
    """Send a security notice. A mail failure is logged and never undoes the change."""
    try:
        sender(user, *args)
    except Exception:
        logger.exception('Security notice %s for user %s failed', sender.__name__, user.pk)


@method_decorator(ratelimit(key='ip', rate='5/m', block=True), name='post')
class RateLimitedLoginView(LoginView):
    template_name = 'accounts/login.html'
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        from subscriptions.utils import billing_enabled
        return {**super().get_context_data(**kwargs), 'free_signup_enabled': billing_enabled()}


@require_http_methods(["GET", "POST"])
@ratelimit(key='ip', rate='5/h', method='POST', block=True)
def register_view(request):
    """Free signup on the hosted service: an organization with one review-cycle credit.

    The sign-in details go by email, so the address is proven before it is used, and the page says the same
    thing whether or not the address already has an account.
    """
    from django.db import IntegrityError
    from subscriptions.fulfilment import free_signup
    from subscriptions.utils import billing_enabled

    if request.user.is_authenticated:
        return redirect('admin_dashboard')
    if not billing_enabled():
        messages.warning(request, _('Please use the signup page to create an account.'))
        return redirect('login')

    form = FreeSignupForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        email = form.cleaned_data['email'].strip().lower()
        try:
            account = free_signup(email, '')
        except IntegrityError:
            account = None  # The same email or inbox signed up at the same moment: it is taken now.
        try:
            if account:
                from core.email import send_welcome_email
                send_welcome_email(account.user, account.organization, password=account.password)
            else:
                _send_existing_account_email(email)
        except Exception:
            logger.exception('Free signup email failed')
        messages.success(request, _('Check your email. We sent your sign-in details to %(email)s.') % {'email': email})
        return redirect('login')
    return render(request, 'accounts/free_signup.html', {'form': form})


def _send_existing_account_email(email):
    from django.template.loader import render_to_string
    from django.utils import translation
    from core.email import send_email
    from core.url import get_absolute_url
    from core.languages import user_language

    active = User.objects.filter(is_active=True).exclude(email='')
    user = active.filter(email__iexact=email).first() or active.filter(username__iexact=email).first()
    # No user: a variant of an address that already had its free credit. Notify the typed address,
    # in the language of the request.
    with translation.override(user_language(user) if user else translation.get_language()):
        send_email(
            subject=_('You already have a Blik360 account'),
            message=render_to_string('emails/existing_account_signup.txt', {
                'email': email, 'site_url': get_absolute_url('login'),
            }),
            recipient_list=[user.email if user else email],
        )


@require_http_methods(["GET", "POST"])
@ratelimit(key='ip', rate='10/h', method='POST', block=True)
def signup_view(request):
    """
    Signup view for invited users.
    Creates account and links to organization from invitation.
    """
    from django.contrib.auth.models import User

    # Check if there's an invitation in session
    invitation_token = request.session.get('invitation_token')
    invitation_email = request.session.get('invitation_email')

    if not invitation_token:
        messages.error(request, _('Invalid signup link. Please use your invitation email.'))
        return redirect('login')

    # Get the invitation
    try:
        invitation = OrganizationInvitation.objects.get(token=invitation_token)
        if not invitation.is_valid():
            messages.error(request, _('This invitation has expired.'))
            return redirect('login')
    except OrganizationInvitation.DoesNotExist:
        messages.error(request, _('Invalid invitation.'))
        return redirect('login')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password1 = request.POST.get('password1')
        password2 = request.POST.get('password2')

        # Validate
        if email != invitation.email.lower():
            messages.error(request, _('You must use the invited email: %(email)s') % {'email': invitation.email})
            return render(request, 'accounts/register.html', {
                'organization': invitation.organization,
                'invitation_email': invitation.email
            })

        if password1 != password2:
            messages.error(request, _('Passwords do not match.'))
            return render(request, 'accounts/register.html', {
                'organization': invitation.organization,
                'invitation_email': invitation.email
            })

        # Use Django's built-in password validators
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        try:
            validate_password(password1, user=None)
        except ValidationError as e:
            for error in e.messages:
                messages.error(request, error)
            return render(request, 'accounts/register.html', {
                'organization': invitation.organization,
                'invitation_email': invitation.email
            })

        # Create user using centralized function. Without a seat in the plan there is no account either.
        try:
            with transaction.atomic():
                user, generated_password = create_user_with_email_as_username(email=email, password=password1)
                make_reviewee(invitation.organization, email=email)
                UserProfile.objects.create(
                    user=user,
                    organization=invitation.organization,
                    can_create_cycles_for_others=invitation.organization.default_users_can_create_cycles
                )
        except ValueError as e:
            messages.error(request, str(e))
            return redirect('login')
        except PlanFull:
            messages.error(request, no_seat_text(invitation.organization))
            return redirect('login')

        # Assign organization member permissions (Django permission system)
        from accounts.permissions import assign_organization_member
        assign_organization_member(
            user,
            can_create_cycles_for_others=invitation.organization.default_users_can_create_cycles
        )

        # Mark invitation as accepted
        invitation.accepted_at = timezone.now()
        invitation.save()

        # Send welcome email
        try:
            from core.email import send_welcome_email
            send_welcome_email(user, invitation.organization, invited_by=invitation.invited_by)
        except Exception as e:
            logger.exception("Failed to send welcome email to %s", user.email)

        # Clear session
        del request.session['invitation_token']
        del request.session['invitation_email']

        # Log the user in
        from django.contrib.auth import login
        # Specify the backend explicitly since we have multiple auth backends
        user.backend = 'django.contrib.auth.backends.ModelBackend'
        login(request, user)

        messages.success(request, _('Welcome to %(organization)s!') % {'organization': invitation.organization.name})
        return redirect('admin_dashboard')

    # GET request - show form
    return render(request, 'accounts/register.html', {
        'organization': invitation.organization,
        'invitation_email': invitation.email
    })


@require_http_methods(["GET", "POST"])
@ratelimit(key='ip', rate='5/h', method='POST', block=True)
def forgot_password_view(request):
    """Handle forgot password requests."""
    if request.user.is_authenticated:
        return redirect('admin_dashboard')

    if request.method == 'POST':
        form = ForgotPasswordForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email'].lower()

            # Try to find user by email
            try:
                user = User.objects.get(email=email)
                # Create password reset token
                token = PasswordResetToken.objects.create(user=user)

                # Send reset email
                try:
                    from core.email import send_password_reset_email
                    send_password_reset_email(user, token)
                except Exception as e:
                    logger.exception("Failed to send password reset email to %s", email)
            except User.DoesNotExist:
                # Don't reveal if email exists - security best practice
                pass

            # Always show success message to prevent email enumeration
            messages.success(
                request,
                _("If an account with that email exists, we've sent password reset instructions.")
            )
            return redirect('login')
    else:
        form = ForgotPasswordForm()

    return render(request, 'accounts/forgot_password.html', {'form': form})


@require_http_methods(["GET", "POST"])
def reset_password_view(request, token):
    """Handle password reset with token."""
    if request.user.is_authenticated:
        return redirect('admin_dashboard')

    # Validate token
    try:
        reset_token = PasswordResetToken.objects.get(token=token)
    except PasswordResetToken.DoesNotExist:
        messages.error(request, _('Invalid or expired password reset link.'))
        return redirect('login')

    if not reset_token.is_valid():
        messages.error(request, _('This password reset link has expired. Please request a new one.'))
        return redirect('forgot_password')

    if request.method == 'POST':
        form = ResetPasswordForm(request.POST)
        if form.is_valid():
            # Update user password
            user = reset_token.user
            user.set_password(form.cleaned_data['password1'])
            user.save()

            # Mark token as used
            reset_token.used_at = timezone.now()
            reset_token.save()

            _send_security_notice(send_password_changed_email, user)

            messages.success(request, _('Your password has been reset successfully. Please log in.'))
            return redirect('login')
        else:
            # Show form errors
            for error in form.non_field_errors():
                messages.error(request, error)
    else:
        form = ResetPasswordForm()

    return render(request, 'accounts/reset_password.html', {'form': form, 'token': token})


@login_required
@require_http_methods(["GET", "POST"])
def profile_view(request):
    """User profile view with editing capabilities and cycle reports."""
    from django.db.models import Count, Exists, OuterRef, Q
    from django.contrib.auth import update_session_auth_hash
    from accounts.forms import ProfileEditForm, ProfilePasswordForm
    from reviews.models import ReviewCycle, ReviewerToken
    from reviews.groups import SELF, groups_for
    from reports.models import Report
    from reports.services import get_report_summary

    try:
        profile = request.user.profile
    except UserProfile.DoesNotExist:
        messages.error(request, _('Profile not found. Please contact support.'))
        return redirect('admin_dashboard')

    # Both forms post here; the submit button name tells them apart
    form = ProfileEditForm(instance=request.user)
    password_form = ProfilePasswordForm(request.user)
    if request.method == 'POST' and 'change_password' in request.POST:
        password_form = ProfilePasswordForm(request.user, request.POST)
        if password_form.is_valid():
            user = password_form.save()
            # Keep this session logged in; other sessions are logged out
            update_session_auth_hash(request, user)
            _send_security_notice(send_password_changed_email, user)
            messages.success(request, _('Your password has been changed.'))
            return redirect('profile')
    elif request.method == 'POST':
        # The form changes request.user while it validates, so keep the old address first
        old_email = request.user.email
        form = ProfileEditForm(request.POST, instance=request.user)
        if form.is_valid():
            user = form.save()
            if old_email and user.email.lower() != old_email.lower():
                _send_security_notice(send_email_changed_email, user, old_email)
            messages.success(request, _('Your profile has been updated successfully.'))
            return redirect('profile')

    # Get user's review cycles - both as reviewee and as creator
    organization = profile.organization

    # Get cycles for the current user as reviewee
    # Response counts for progress, and whether the self-assessment is done so
    # the page only offers the self-assessment link while it is still open
    # (each visit to that link hands out a new token).
    user_cycles = ReviewCycle.objects.filter(
        reviewee__email__iexact=request.user.email,
        reviewee__organization=organization
    ).select_related('reviewee', 'questionnaire', 'created_by').prefetch_related('groups').annotate(
        token_count=Count('tokens'),
        completed_count=Count('tokens', filter=Q(tokens__completed_at__isnull=False)),
        self_done=Exists(ReviewerToken.objects.filter(
            cycle=OuterRef('pk'), category=SELF, completed_at__isnull=False)),
    ).order_by('-created_at')

    # Attach report data to each cycle
    cycles_with_reports = []
    for cycle in user_cycles:
        self_token = cycle.get_invitation_token(SELF)
        cycle_data = {
            'cycle': cycle,
            'groups': groups_for(cycle),
            'report': None,
            'summary': None,
            'has_report': False,
            'self_open': bool(cycle.collects(SELF) and self_token and not cycle.self_done),
            'self_token': self_token,
        }

        try:
            report = Report.objects.get(cycle=cycle)
            cycle_data['report'] = report
            cycle_data['summary'] = get_report_summary(report)
            cycle_data['has_report'] = True
        except Report.DoesNotExist:
            pass

        cycles_with_reports.append(cycle_data)

    context = {
        'user': request.user,
        'profile': profile,
        'organization': organization,
        'form': form,
        'password_form': password_form,
        'cycles_with_reports': cycles_with_reports,
    }
    return render(request, 'accounts/profile.html', context)
