"""
URL configuration for blik project.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from . import views, admin_views, campaign_views, email_text_views, group_views, seo_views, superuser_views
from productreviews import api_views as review_api
from subscriptions import views as subscription_views
from accounts.models import Reviewee
from questionnaires.models import Questionnaire

# Error handlers
handler404 = 'blik.views.handler404'
handler500 = 'blik.views.handler500'

urlpatterns = [
    path('', views.home, name='home'),
    path('health/', views.health_check, name='health_check'),
    path('sitemap.xml', seo_views.sitemap, name='sitemap'),
    path('robots.txt', seo_views.robots, name='robots'),
    path('i18n/js/', views.JavaScriptCatalog.as_view(), name='javascript-catalog'),
    path('i18n/setlang/', views.set_language, name='set_language'),
    path('admin/', admin.site.urls),

    # Superuser tools
    path('superuser/create-org/', superuser_views.create_organization, name='superuser_create_organization'),

    # Admin dashboard
    path('dashboard/', admin_views.dashboard, name='admin_dashboard'),
    path('dashboard/skip-org-chart/', admin_views.dashboard_skip_org_chart, name='dashboard_skip_org_chart'),
    path('dashboard/settings/', admin_views.settings_view, name='settings'),
    path('dashboard/emails/', email_text_views.email_texts_page, name='email_texts'),
    path('dashboard/emails/preview/', email_text_views.email_text_preview, name='email_text_preview'),
    path('dashboard/settings/reviewer-groups/add/', group_views.reviewer_group_add, name='reviewer_group_add'),
    path('dashboard/settings/reviewer-groups/<str:code>/change/', group_views.reviewer_group_change, name='reviewer_group_change'),
    path('dashboard/settings/reviewer-groups/<str:code>/delete/', group_views.reviewer_group_delete, name='reviewer_group_delete'),
    path('dashboard/settings/reviewer-groups/reorder/', group_views.reviewer_groups_reorder, name='reviewer_groups_reorder'),
    path('dashboard/billing/', subscription_views.billing, name='billing'),
    path('dashboard/billing/plan/<str:plan_type>/', subscription_views.change_plan_view, name='billing_change_plan'),
    path('dashboard/settings/api-tokens/create/', admin_views.create_api_token, name='create_api_token'),
    path('dashboard/settings/api-tokens/<int:token_id>/update/', admin_views.update_api_token, name='update_api_token'),
    path('dashboard/settings/api-tokens/<int:token_id>/delete/', admin_views.delete_api_token, name='delete_api_token'),
    path('dashboard/settings/webhooks/create/', admin_views.create_webhook, name='create_webhook'),
    path('dashboard/settings/webhooks/<int:webhook_id>/update/', admin_views.update_webhook, name='update_webhook'),
    path('dashboard/settings/webhooks/<int:webhook_id>/delete/', admin_views.delete_webhook, name='delete_webhook'),
    path('dashboard/team/', admin_views.team_list, name='team_list'),
    path('dashboard/team/update-permissions/', admin_views.update_user_permissions, name='update_user_permissions'),
    path('dashboard/team/gdpr/', admin_views.gdpr_management, name='gdpr_management'),
    path('dashboard/team/gdpr/user/<int:user_id>/delete/', admin_views.gdpr_delete_user_view, name='gdpr_delete_user'),
    path('dashboard/team/gdpr/reviewee/<uuid:reviewee_uuid>/delete/', admin_views.gdpr_delete_reviewee_view, name='gdpr_delete_reviewee'),
    path('dashboard/reviewees/', admin_views.reviewee_list, name='reviewee_list'),
    path('dashboard/reviewees/create/', admin_views.reviewee_create, name='reviewee_create'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/', admin_views.reviewee_detail, name='reviewee_detail'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/chart-relation/', admin_views.reviewee_chart_relation, name='reviewee_chart_relation'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/make-reviewee/', admin_views.reviewee_make, name='reviewee_make'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/only-reviewer/', admin_views.reviewee_only_reviewer, name='reviewee_only_reviewer'),
    path('dashboard/reviewees/quick-create/', admin_views.reviewee_quick_create, name='reviewee_quick_create'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/edit/', admin_views.reviewee_edit, name='reviewee_edit'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/delete/', admin_views.reviewee_delete, name='reviewee_delete'),
    path('dashboard/reviewees/<uuid:reviewee_uuid>/quick-cycle/', admin_views.quick_cycle_create, name='quick_cycle_create'),
    path('dashboard/questionnaires/', admin_views.questionnaire_list, name='questionnaire_list'),
    path('dashboard/questionnaires/create/', admin_views.questionnaire_create, name='questionnaire_create'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/edit/', admin_views.questionnaire_edit, name='questionnaire_edit'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/delete/', admin_views.questionnaire_delete, name='questionnaire_delete'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/restore/', admin_views.questionnaire_restore, name='questionnaire_restore'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/preview/', admin_views.questionnaire_preview, name='questionnaire_preview'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/translate/<str:language>/', admin_views.questionnaire_translate, name='questionnaire_translate'),
    path('dashboard/questionnaires/<uuid:questionnaire_uuid>/sample-report/', admin_views.questionnaire_sample_report, name='questionnaire_sample_report'),
    # Org chart
    path('dashboard/org-chart/', admin_views.org_chart, name='org_chart'),
    path('dashboard/org-chart/place/', admin_views.org_chart_place, name='org_chart_place'),
    path('dashboard/org-chart/import/template/', admin_views.org_chart_csv_template, name='org_chart_csv_template'),
    path('dashboard/org-chart/import/', admin_views.org_chart_import, name='org_chart_import'),
    path('dashboard/org-chart/import/columns/', admin_views.org_chart_import_map, name='org_chart_import_map'),
    path('dashboard/org-chart/units/create/', admin_views.org_chart_unit_create, name='org_chart_unit_create'),
    path('dashboard/org-chart/units/<uuid:unit_uuid>/update/', admin_views.org_chart_unit_update, name='org_chart_unit_update'),
    path('dashboard/org-chart/units/<uuid:unit_uuid>/delete/', admin_views.org_chart_unit_delete, name='org_chart_unit_delete'),
    path('dashboard/org-chart/units/<uuid:unit_uuid>/set-parent/', admin_views.org_chart_unit_set_parent, name='org_chart_unit_set_parent'),
    path('dashboard/org-chart/memberships/create/', admin_views.org_chart_membership_create, name='org_chart_membership_create'),
    path('dashboard/org-chart/memberships/<int:membership_id>/delete/', admin_views.org_chart_membership_delete, name='org_chart_membership_delete'),

    path('dashboard/campaigns/', campaign_views.campaign_list, name='campaign_list'),
    path('dashboard/campaigns/create/', campaign_views.campaign_create, name='campaign_create'),
    path(
        'dashboard/campaigns/<int:campaign_id>/launch/',
        campaign_views.campaign_launch_view,
        name='campaign_launch',
    ),

    path(
        'dashboard/campaigns/<int:campaign_id>/participants/review/',
        campaign_views.campaign_review_participants,
        name='campaign_review_participants',
    ),

    path(
        'dashboard/campaigns/<int:campaign_id>/participants/add/',
        campaign_views.campaign_add_participants,
        name='campaign_add_participants',
    ),
    path(
        'dashboard/campaigns/<int:campaign_id>/participants/remove/',
        campaign_views.campaign_remove_participant,
        name='campaign_remove_participant',
    ),

    path(
        'dashboard/campaigns/<int:campaign_id>/',
        campaign_views.campaign_detail,
        name='campaign_detail',
    ),
    path(
        'dashboard/campaigns/<int:campaign_id>/assign/',
        campaign_views.campaign_assign_cycle,
        name='campaign_assign_cycle',
    ),
    path(
        'dashboard/campaigns/<int:campaign_id>/cycles/<int:cycle_id>/remove/',
        campaign_views.campaign_remove_cycle,
        name='campaign_remove_cycle',
    ),

    path('dashboard/campaigns/<int:campaign_id>/edit/', campaign_views.campaign_edit, name='campaign_edit'),
    path('dashboard/campaigns/<int:campaign_id>/archive/', campaign_views.campaign_archive, name='campaign_archive'),
    path('dashboard/cycles/', admin_views.review_cycle_list, name='review_cycle_list'),
    path('dashboard/cycles/create/', admin_views.review_cycle_create, name='review_cycle_create'),
    path('dashboard/cycles/create/bulk-preview/', admin_views.review_cycle_bulk_preview, name='review_cycle_bulk_preview'),
    path('dashboard/cycles/derive-reviewers/', admin_views.derive_reviewers_for_cycle, name='derive_reviewers_for_cycle'),
    path('dashboard/cycles/bulk/send-invitations/', admin_views.bulk_send_invitations, name='bulk_send_invitations'),
    path('dashboard/cycles/<uuid:cycle_uuid>/', admin_views.review_cycle_detail, name='review_cycle_detail'),
    path('dashboard/cycles/<uuid:cycle_uuid>/invitations/', admin_views.manage_invitations, name='manage_invitations'),
    path('dashboard/cycles/<uuid:cycle_uuid>/invitations/assign/', admin_views.assign_invitations, name='assign_invitations'),
    path('dashboard/cycles/<uuid:cycle_uuid>/invitations/send/', admin_views.send_invitations, name='send_invitations'),
    path('dashboard/cycles/<uuid:cycle_uuid>/links/send/', admin_views.send_reviewee_links, name='send_reviewee_links'),
    path('dashboard/cycles/<uuid:cycle_uuid>/generate-report/', admin_views.generate_report_view, name='generate_report'),
    path('dashboard/cycles/<uuid:cycle_uuid>/close/', admin_views.close_cycle, name='close_cycle'),
    path('dashboard/cycles/<uuid:cycle_uuid>/send-reminder/', admin_views.send_reminder_form, name='send_reminder_form'),
    path('dashboard/cycles/<uuid:cycle_uuid>/send-reminder/send/', admin_views.send_reminder, name='send_reminder'),
    path('dashboard/cycles/<uuid:cycle_uuid>/reminder/<int:token_id>/', admin_views.send_individual_reminder, name='send_individual_reminder'),
    path('dashboard/cycles/<uuid:cycle_uuid>/remove-reviewer/<int:token_id>/', admin_views.remove_reviewer_token, name='remove_reviewer_token'),
    path('dashboard/cycles/<uuid:cycle_uuid>/send-report-email/', admin_views.send_report_email, name='send_report_email'),
    path('dashboard/cycles/<uuid:cycle_uuid>/report-email/', admin_views.set_report_email, name='set_report_email'),
    path('dashboard/product-reviews/', admin_views.product_review_list, name='product_review_list'),
    path('dashboard/product-reviews/create/', admin_views.product_review_create, name='product_review_create'),
    path('dashboard/product-reviews/quick-submit/', admin_views.quick_product_review, name='quick_product_review'),
    path('dashboard/product-reviews/<int:review_id>/', admin_views.product_review_detail, name='product_review_detail'),
    path('dashboard/product-reviews/<int:review_id>/edit/', admin_views.product_review_edit, name='product_review_edit'),
    path('dashboard/product-reviews/<int:review_id>/delete/', admin_views.product_review_delete, name='product_review_delete'),
    path('dashboard/product-reviews/<int:review_id>/approve/', admin_views.product_review_approve, name='product_review_approve'),
    path('dashboard/product-reviews/<int:review_id>/reject/', admin_views.product_review_reject, name='product_review_reject'),

    # Other apps
    path('setup/', include('core.urls')),
    path('accounts/', include('accounts.urls')),
    path('account/', include('blik.account_urls')),
    path('', include('reviews.urls')),
    path('', include('reports.urls')),
    path('landing/', include('landing.urls')),
    path('api/', include('subscriptions.urls')),

    # REST API v1
    path('api/v1/', include(('api.urls', 'api'), namespace='api')),

    # Public API for landing pages
    path('api/reviews/aggregate', review_api.aggregate_reviews_api, name='api_reviews_aggregate'),
]

# Old integer-id URLs (bookmarks) redirect to the UUID URLs. Only pages that
# answer GET; the POST-only actions are reached from forms, never bookmarks.
urlpatterns += [
    path(f'dashboard/{prefix}/<int:pk>/{suffix}/', admin_views.legacy_id_redirect,
         {'model': model, 'url_name': url_name})
    for prefix, model, suffix, url_name in [
        ('questionnaires', Questionnaire, 'edit', 'questionnaire_edit'),
        ('questionnaires', Questionnaire, 'delete', 'questionnaire_delete'),
        ('questionnaires', Questionnaire, 'preview', 'questionnaire_preview'),
        ('questionnaires', Questionnaire, 'sample-report', 'questionnaire_sample_report'),
        ('reviewees', Reviewee, 'edit', 'reviewee_edit'),
        ('reviewees', Reviewee, 'delete', 'reviewee_delete'),
    ]
]

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
