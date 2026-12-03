from django.contrib import admin
from django.contrib import messages
from django.utils.translation import gettext as _, gettext_lazy

from questionnaires.models import Question
from .models import CycleGroup, ReviewerGroup, ReviewCycle, ReviewerToken, Response


class CycleGroupInline(admin.TabularInline):
    model = CycleGroup
    extra = 0
    can_delete = False
    fields = ['code', 'name', 'kind', 'collected', 'invitation_token']
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ReviewerGroup)
class ReviewerGroupAdmin(admin.ModelAdmin):
    list_display = ['organization', 'code', 'name', 'kind', 'position', 'is_on']
    list_select_related = ['organization']


class ReviewerTokenInline(admin.TabularInline):
    model = ReviewerToken
    extra = 1
    readonly_fields = ['token', 'completed_at']
    fields = ['category', 'token', 'completed_at']


def send_feedback_invitations(modeladmin, request, queryset):
    """Admin action to send feedback invitation emails"""
    from notifications.utils import send_feedback_invitation

    sent_count = 0
    error_count = 0

    for token in queryset:
        # For MVP, we'll need admin to manually specify email or we skip
        # In production, you'd have a reviewer email field
        try:
            # This is a placeholder - admin would need to manually send
            # or we'd need to add email field to ReviewerToken
            messages.warning(
                request,
                _('Token %(token)s generated. Copy feedback URL and send to reviewer manually: %(url)s')
                % {'token': token.token, 'url': f"http://localhost:8000/feedback/{token.token}/"}
            )
            sent_count += 1
        except Exception as e:
            error_count += 1
            messages.error(request, _('Error with token %(token)s: %(error)s') % {'token': token.token, 'error': str(e)})

    if sent_count > 0:
        messages.success(request, _('Generated %(count)s feedback URLs. Copy and send manually.') % {'count': sent_count})

send_feedback_invitations.short_description = gettext_lazy('Generate feedback URLs for selected tokens')


@admin.register(ReviewCycle)
class ReviewCycleAdmin(admin.ModelAdmin):
    list_display = ['reviewee', 'questionnaire', 'status', 'created_by', 'created_at', 'view_report_link']
    list_filter = ['status', 'created_at']
    search_fields = ['reviewee__name', 'reviewee__email']
    list_select_related = ['reviewee', 'questionnaire', 'created_by']
    inlines = [ReviewerTokenInline, CycleGroupInline]
    readonly_fields = ['created_at', 'updated_at']

    def view_report_link(self, obj):
        from django.utils.html import format_html
        from django.urls import reverse
        url = reverse('reports:view_report', args=[obj.id])
        return format_html('<a href="{}" target="_blank">{}</a>', url, _('View Report'))
    view_report_link.short_description = gettext_lazy('Report')


@admin.register(ReviewerToken)
class ReviewerTokenAdmin(admin.ModelAdmin):
    list_display = ['cycle', 'category', 'token', 'completed_at', 'created_at']
    list_filter = ['category', 'completed_at', 'created_at']
    search_fields = ['token', 'cycle__reviewee__name']
    list_select_related = ['cycle', 'cycle__reviewee']
    readonly_fields = ['token', 'created_at', 'updated_at']
    actions = [send_feedback_invitations]


@admin.register(Response)
class ResponseAdmin(admin.ModelAdmin):
    list_display = ['cycle', 'question_short', 'category', 'created_at']
    list_filter = ['category', 'created_at']
    search_fields = ['cycle__reviewee__name', 'question__question_text']
    list_select_related = ['cycle', 'cycle__reviewee', 'question', 'token']
    readonly_fields = ['created_at', 'updated_at']

    @admin.display(description=gettext_lazy('Question'), ordering='question__question_text')
    def question_short(self, obj: Response):
        return obj.question.short_text
