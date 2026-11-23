"""Provision the pipeline's first administrator from a trusted local shell."""

import argparse
from getpass import getpass

from fastapi import HTTPException

from modeling.auth import build_auth_service


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True, help="Administrator email address")
    parser.add_argument("--name", default="", help="Administrator display name")
    args = parser.parse_args(argv)

    password = getpass("New administrator password: ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match")

    try:
        user = build_auth_service().create_initial_admin(args.email, password, args.name)
    except (HTTPException, ValueError, RuntimeError) as error:
        parser.error(str(getattr(error, "detail", error)))
    print(f"Provisioned pipeline administrator {user.email}.")


if __name__ == "__main__":
    main()
