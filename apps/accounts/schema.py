# Describe cookie/Bearer authentication for generated OpenAPI documentation.
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class CookieJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.authentication.CookieJWTAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "cookie",
            "name": "hl_access",
            "description": "HttpOnly access cookie. Non-browser clients may use a Bearer access token.",
        }
