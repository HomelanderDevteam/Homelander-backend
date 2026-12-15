"""Export the same full contract served by /api/schema/ for team sharing and version control."""
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import URLValidator
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.renderers import OpenApiJsonRenderer, OpenApiYamlRenderer
from drf_spectacular.validation import validate_schema


class Command(BaseCommand):
    help = "Validate and export docs/openapi.yaml and docs/openapi.json for the whole API."

    def add_arguments(self, parser):
        # An explicit origin makes imported contracts usable outside the hosted Swagger page.
        parser.add_argument("--server", default="http://127.0.0.1:8000", help="API origin, without /api/v1 or credentials.")
        parser.add_argument("--output-dir", default=str(settings.BASE_DIR / "docs"))
        parser.add_argument("--check", action="store_true", help="Fail if checked-in exports differ; write nothing.")

    def handle(self, *args, **options):
        server = options["server"].rstrip("/")
        try:
            URLValidator(schemes=["http", "https"])(server)
        except ValidationError as exc:
            raise CommandError("--server must be an HTTP(S) API origin.") from exc
        parsed = urlsplit(server)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            raise CommandError("Use only the API origin: no credentials, query, fragment, or path.")
        schema = SchemaGenerator().get_schema(request=None, public=True)
        # Live docs use their own host; the exported artifact needs an explicit target origin.
        schema["servers"] = [{"url": server, "description": "Team API target; change this to your own local/deployed API origin."}]
        validate_schema(schema)
        files = {
            "openapi.yaml": OpenApiYamlRenderer().render(schema),
            "openapi.json": OpenApiJsonRenderer().render(schema, renderer_context={"indent": 2}),
        }
        output = Path(options["output_dir"])
        if options["check"]:
            stale = [name for name, content in files.items() if not (output / name).exists() or (output / name).read_bytes() != content]
            if stale:
                raise CommandError("OpenAPI exports are missing/stale: " + ", ".join(stale) + ". Run export_openapi to regenerate.")
        else:
            output.mkdir(parents=True, exist_ok=True)
            for name, content in files.items():
                (output / name).write_bytes(content)
        operations = sum(method in ["get", "post", "patch", "put", "delete"] for item in schema["paths"].values() for method in item)
        self.stdout.write(self.style.SUCCESS(f"Validated {len(schema['paths'])} paths / {operations} operations. "
                                            + ("Exports are current." if options["check"] else f"Exported YAML and JSON to {output}.")))
