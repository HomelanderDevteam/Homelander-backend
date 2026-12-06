#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


# Select development settings by default and delegate CLI commands to Django.
def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Is your virtual environment activated?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
