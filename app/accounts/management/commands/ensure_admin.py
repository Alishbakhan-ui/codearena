import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User

PLACEHOLDER_PASSWORD = "change-me"  # The value in .env.example.


class Command(BaseCommand):
    help = "Create the admin account from ADMIN_EMAIL and ADMIN_PASSWORD. Safe to run more than once."

    def handle(self, *args, **options):
        email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("ADMIN_PASSWORD", "")

        if not email:
            raise CommandError("ADMIN_EMAIL is empty. Set it in your .env file.")
        if not password:
            raise CommandError("ADMIN_PASSWORD is empty. Set it in your .env file.")
        if password == PLACEHOLDER_PASSWORD:
            raise CommandError("ADMIN_PASSWORD is still the placeholder from .env.example. Choose a real password.")

        if User.objects.filter(email=email).exists():
            self.stdout.write(f"A user with email {email} already exists. Nothing to do.")
            return

        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError("ADMIN_PASSWORD is too weak: " + " ".join(error.messages))

        # create_superuser sets role=admin, is_staff, is_superuser and is_email_verified.
        User.objects.create_superuser(email=email, password=password)
        self.stdout.write(self.style.SUCCESS(f"Created admin {email}."))
