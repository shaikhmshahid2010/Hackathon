import getpass

import click
from flask.cli import with_appcontext

from app import db
from app.models import User


def register_cli(app):
    @app.cli.command("create-admin")
    @click.option("--email", default=None)
    @click.option("--password", default=None)
    @with_appcontext
    def create_admin(email, password):
        """Seed the first admin account. Usage: flask create-admin"""
        email = email or app.config.get("ADMIN_EMAIL")
        if not email:
            email = click.prompt("Admin email")

        existing = User.query.filter_by(email=email).first()
        if existing:
            click.echo(f"A user with email {email} already exists (role={existing.role}).")
            if existing.role != "admin":
                if click.confirm("Promote this user to admin?", default=True):
                    existing.role = "admin"
                    db.session.commit()
                    click.echo("Promoted to admin.")
            return

        password = password or app.config.get("ADMIN_PASSWORD")
        if not password:
            password = getpass.getpass("Admin password: ")

        if not password or len(password) < 8:
            click.echo("Password must be at least 8 characters. Aborting.")
            return

        admin = User(email=email, role="admin")
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Admin account created: {email}")
