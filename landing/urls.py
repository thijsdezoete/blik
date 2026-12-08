from django.urls import path
from . import views
from blik import seo_views

app_name = 'landing'

urlpatterns = [
    path('', views.index, name='index'),
    path('hr-managers/', views.hr_managers, name='hr_managers'),
    path('signup/', views.signup, name='signup'),
    path('developers/', views.developers, name='developers'),
    path('open-source/', views.open_source, name='open_source'),
    path('dreyfus-model/', views.dreyfus_model, name='dreyfus_model'),
    path('agency-levels/', views.agency_levels, name='agency_levels'),
    path('performance-matrix/', views.performance_matrix, name='performance_matrix'),
    path('portfolio-strategy/', views.portfolio_strategy, name='portfolio_strategy'),
    path('eu-tech/', views.eu_tech, name='eu_tech'),
    path('privacy/', views.privacy, name='privacy'),
    path('privacy-policy/', views.privacy_policy, name='privacy_policy'),
    path('terms/', views.terms, name='terms'),
    path('sub-processors/', views.subprocessors, name='subprocessors'),
    path('dpa/', views.dpa_request, name='dpa'),
    path('vs-lattice/', views.vs_lattice, name='vs_lattice'),
    path('vs-culture-amp/', views.vs_culture_amp, name='vs_culture_amp'),
    path('vs-15five/', views.vs_15five, name='vs_15five'),
    path('vs-orangehrm/', views.vs_orangehrm, name='vs_orangehrm'),
    path('vs-odoo/', views.vs_odoo, name='vs_odoo'),
    path('vs-engagedly/', views.vs_engagedly, name='vs_engagedly'),
    path('vs-small-improvements/', views.vs_small_improvements, name='vs_small_improvements'),
    path('why-blik/', views.why_blik, name='why_blik'),
    path('people-analytics/', views.people_analytics, name='people_analytics'),
    path('pricing/', views.pricing, name='pricing'),
    path('one-time-360-review/', views.one_time_360_review, name='one_time_360_review'),
    path('faq/', views.faq, name='faq'),
    path('compare/', views.compare, name='compare'),
    path('compare/<slug:slug>/', views.compare_tool, name='compare_tool'),
    path('alternatives/', views.alternatives, name='alternatives'),
    path('free-360-feedback-tools/', views.free_360_tools, name='free_360_tools'),
    path('roi-calculator/', views.roi_calculator, name='roi_calculator'),
    path('about/', views.about, name='about'),
    path('how-it-works-hr/', views.how_it_works, {'audience': 'hr'}, name='how_it_works_hr'),
    path('how-it-works-developers/', views.how_it_works, {'audience': 'developers'}, name='how_it_works_developers'),
    path('og-image.png', views.og_image, name='og_image'),
    path('sample-report.pdf', views.sample_report, name='sample_report'),
    path('robots.txt', seo_views.robots, name='robots'),
    path('sitemap.xml', seo_views.sitemap, name='sitemap'),

    # Growth hack: Developer Skills Assessment
    path('dreyfus-assessment/', views.dreyfus_assessment_start, name='dreyfus_assessment_start'),
    path('dreyfus-assessment/submit/', views.dreyfus_assessment_submit, name='dreyfus_assessment_submit'),
    path('dreyfus-assessment/capture-email/', views.dreyfus_capture_email, name='dreyfus_capture_email'),
]
