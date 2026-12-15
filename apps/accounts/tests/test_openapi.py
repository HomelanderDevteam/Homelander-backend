"""The team contract must describe every implemented API operation and both auth modes."""
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from django.urls import URLResolver, get_resolver
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.validation import validate_schema


class OpenAPIContractTests(SimpleTestCase):
    def test_live_contract_covers_runtime_routes_and_authentication_rules(self):
        # SimpleTestCase forbids database access: documentation generation must read no account records.
        schema = SchemaGenerator().get_schema(request=None, public=True)
        validate_schema(schema)

        def visit(patterns, prefix=""):
            for pattern in patterns:
                route = prefix + str(pattern.pattern)
                if isinstance(pattern, URLResolver):
                    yield from visit(pattern.url_patterns, route)
                elif route.startswith("api/") and route not in ["api/schema/", "api/docs/", "api/redoc/"]:
                    cls = getattr(pattern.callback, "cls", None)
                    if cls is not None:
                        path = "/" + re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", route)
                        # drf-spectacular intentionally presents Django's pk parameters as id.
                        path = path.replace("{pk}", "{id}")
                        for method in ["get", "post", "patch", "put", "delete"]:
                            if hasattr(cls, method):
                                yield path, method

        for path, method in visit(get_resolver().url_patterns):
            self.assertTrue(path in schema["paths"], f"Missing schema route: {method.upper()} {path}")
            self.assertIn(method, schema["paths"][path], (path, method))
        secured = schema["paths"]["/api/v1/auth/me/"]["get"]
        self.assertIn({"bearerAuth": []}, secured["security"])
        self.assertIn({"cookieAuth": []}, secured["security"])
        self.assertFalse(any(schema["paths"]["/api/v1/properties/"]["get"].get("security", [])))
        self.assertIn("503", schema["paths"]["/api/health/"]["get"]["responses"])
        login = schema["paths"]["/api/v1/auth/login/"]["post"]
        self.assertTrue({"200", "400", "401", "403", "429"}.issubset(login["responses"]))
        self.assertIn("examples", login["requestBody"]["content"]["application/json"])
        self.assertIn("oneOf", schema["components"]["schemas"]["KYCStatusResponse"])

    def test_exports_are_valid_reproducible_and_detect_staleness(self):
        # Keep temporary outputs inside the workspace; no real tokens or user data are generated.
        parent = Path(settings.BASE_DIR) / "private_media"
        parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=parent) as directory:
            self.assertTrue(Path(directory).resolve().is_relative_to(parent.resolve()))
            call_command("export_openapi", output_dir=directory, verbosity=0)
            schema = json.loads((Path(directory) / "openapi.json").read_text(encoding="utf-8"))
            validate_schema(schema)
            self.assertEqual(schema["servers"][0]["url"], "http://127.0.0.1:8000")
            self.assertTrue((Path(directory) / "openapi.yaml").exists())
            call_command("export_openapi", output_dir=directory, check=True, verbosity=0)
            (Path(directory) / "openapi.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(CommandError):
                call_command("export_openapi", output_dir=directory, check=True, verbosity=0)

    def test_server_url_cannot_embed_credentials_or_an_api_path(self):
        # Sharing a contract must not accidentally publish credentials through its server URL.
        for server in ["https://user:secret@example.com", "https://example.com/api/v1", "file:///tmp/api", "https://example.com?token=secret"]:
            with self.assertRaises(CommandError):
                call_command("export_openapi", server=server)

    def test_documentation_ignores_expired_authorization_headers(self):
        # Teams must be able to reopen the docs after a previous login session expires.
        self.assertEqual(self.client.get("/api/docs/", HTTP_AUTHORIZATION="Bearer expired").status_code, 200)
        self.assertEqual(self.client.get("/api/schema/?format=json", HTTP_AUTHORIZATION="Bearer expired").status_code, 200)
