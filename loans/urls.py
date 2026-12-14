from django.urls import path
from . import views

app_name = "loans"

urlpatterns = [
    path("",                         views.loan_list,       name="list"),
    path("calculator/preview/",      views.loan_calculator_preview, name="calculator_preview"),
    path("calculator/pdf/",          views.loan_calculator_pdf, name="calculator_pdf"),
    path("apply/",                   views.loan_apply_step1,    name="apply"),
    path("apply/client-search/",      views.client_search_htmx,  name="client_search"),
    path("apply/<uuid:client_id>/",  views.loan_apply_step2,name="apply_step2"),
    path("apply/<uuid:client_id>/schedule-pdf/", views.schedule_preview_pdf, name="apply_schedule_pdf"),
    path("apply/<uuid:client_id>/step3/", views.loan_apply_step3, name="apply_step3"),
    path("apply/<uuid:client_id>/review/", views.loan_apply_review, name="apply_review"),
    path("<uuid:pk>/",               views.loan_detail,     name="detail"),
    path("<uuid:pk>/edit/",          views.loan_edit,       name="edit"),
    path("<uuid:pk>/approve/",       views.loan_approve,    name="approve"),
    path("<uuid:pk>/query/",         views.loan_query,      name="query"),
    path("<uuid:pk>/reject/",        views.loan_reject,     name="reject"),
    path("<uuid:pk>/penalty-rules/", views.loan_penalty_rules, name="penalty_rules"),
    path("<uuid:pk>/write-off/",     views.loan_write_off,  name="write_off"),
    path("<uuid:pk>/reinstate/",     views.loan_reinstate,  name="reinstate"),
    path("recall/<uuid:loan_id>/",   views.loan_recall,     name="recall"),
    path("<uuid:pk>/download/",      views.loan_schedule_download, name="schedule_download"),
    path("<uuid:pk>/print/",          views.loan_schedule_print,    name="schedule_print"),
    path("schedule-preview/",        views.schedule_preview,name="schedule_preview"),
    path("<uuid:pk>/reschedule/",     views.loan_reschedule, name="reschedule"),
    path("schedule/<int:pk>/extend/", views.schedule_extend, name="schedule_extend"),
    path("<uuid:pk>/renew/",          views.loan_renew,     name="renew"),
    path("<uuid:pk>/regenerate-schedule/", views.loan_regenerate_schedule, name="regenerate_schedule"),
    path("<uuid:pk>/regenerate-schedule/undo/", views.loan_undo_regenerate_schedule, name="undo_regenerate_schedule"),
    path("<uuid:pk>/delete-draft/",  views.loan_draft_delete, name="draft_delete"),
    path("<uuid:pk>/void/",          views.loan_void,         name="void"),
    path("<uuid:pk>/unvoid/",        views.loan_unvoid,       name="unvoid"),
    path("<uuid:pk>/delete/",        views.loan_delete,       name="delete"),
    path("search/",                  views.loan_search,    name="search"),
    path("guarantors/quick/",        views.guarantor_quick_create, name="guarantor_quick_create"),
    # Loan products (CEO config)
    path("products/",                views.loan_product_list,   name="products"),
    path("products/new/",           views.loan_product_create, name="products_create"),
    path("products/<int:pk>/edit/", views.loan_product_edit,   name="products_edit"),
]