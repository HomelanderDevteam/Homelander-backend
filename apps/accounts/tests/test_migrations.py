"""Legacy data must block the email constraint without deleting accounts."""
import importlib
from unittest.mock import Mock

from django.test import SimpleTestCase


# Regression checks for EmailMigrationTests using isolated test fixtures.
class EmailMigrationTests(SimpleTestCase):
    # Verify that missing emails stop upgrade and clean data can proceed.
    def test_missing_emails_stop_upgrade_and_clean_data_can_proceed(self):
        migration = importlib.import_module(
            "apps.accounts.migrations.0004_alter_user_email_alter_user_phone_number"
        )
        apps = Mock()
        editor = Mock()
        editor.connection.alias = "default"
        users = apps.get_model.return_value.objects.using.return_value
        users.filter.return_value.exists.return_value = True
        with self.assertRaisesRegex(RuntimeError, "Email migration blocked"):
            migration.require_existing_emails(apps, editor)
        users.filter.return_value.exists.return_value = False
        migration.require_existing_emails(apps, editor)
        users.delete.assert_not_called()
