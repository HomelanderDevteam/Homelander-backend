# Describe cookie/Bearer authentication for generated OpenAPI documentation.
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class CookieJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.authentication.CookieJWTAuthentication"
    # The authenticator accepts either mechanism; Swagger must not imply cookies are mandatory.
    name = ["bearerAuth", "cookieAuth"]

    def get_security_requirement(self, auto_schema):
        return [{"bearerAuth": []}, {"cookieAuth": []}]

    def get_security_definition(self, auto_schema):
        return [{
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Paste an access token only, without the Bearer prefix. Obtain it using Postman/native login without Origin. Never use a refresh token here.",
        }, {
            "type": "apiKey",
            "in": "cookie",
            "name": "hl_access",
            "description": "HttpOnly access cookie. Non-browser clients may use a Bearer access token.",
        }]
