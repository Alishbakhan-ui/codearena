from django.contrib.admin.apps import AdminConfig


class CodeArenaAdminConfig(AdminConfig):
    """Use our locked-down admin site instead of Django's default one."""

    default_site = "config.admin.CodeArenaAdminSite"
