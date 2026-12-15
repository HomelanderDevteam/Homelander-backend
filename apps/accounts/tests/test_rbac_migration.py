"""Prove that the deployed email schema upgrades with existing user data intact."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class RBACMigrationTests(TransactionTestCase):
    # Verify that upgrade preserves email proof and maps existing staff flags.
    def test_upgrade_preserves_email_proof_and_maps_existing_staff_flags(self):
        previous = [("accounts", "0005_user_email_verified")]
        executor = MigrationExecutor(connection)
        # Restore every installed feature after the historical-account migration exercise.
        latest = executor.loader.graph.leaf_nodes()
        executor.migrate(previous)
        try:
            old_apps = executor.loader.project_state(previous).apps
            old_user = old_apps.get_model("accounts", "User")
            verified = old_user.objects.create(email="verified@example.com", first_name="A", last_name="B", email_verified=True)
            unverified = old_user.objects.create(email="unverified@example.com", first_name="C", last_name="D", email_verified=False)
            staff = old_user.objects.create(email="staff@example.com", first_name="E", last_name="F", is_staff=True)
            root = old_user.objects.create(email="root@example.com", first_name="G", last_name="H", is_staff=True, is_superuser=True)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new_apps = executor.loader.project_state(latest).apps
            new_user = new_apps.get_model("accounts", "User")
            self.assertTrue(new_user.objects.get(pk=verified.pk).email_verified)
            self.assertFalse(new_user.objects.get(pk=unverified.pk).email_verified)
            self.assertEqual(new_user.objects.get(pk=staff.pk).role, "ADMIN")
            self.assertEqual(new_user.objects.get(pk=root.pk).role, "SUPER_ADMIN")
            self.assertEqual(new_user.objects.values("user_id").distinct().count(), 4)
            self.assertEqual(new_apps.get_model("accounts", "RoleIdSequence").objects.get(role="USER").next_value, 3)
        finally:
            # Restore the latest schema even if an assertion fails, so later tests are isolated.
            MigrationExecutor(connection).migrate(latest)
