"""Custom `flask` CLI commands."""
import click
from flask import current_app
from flask.cli import with_appcontext

from platform_app.core.extensions import db


def register_cli(app):
    app.cli.add_command(seed)
    app.cli.add_command(create_user)
    app.cli.add_command(jobs_cli)
    app.cli.add_command(worker)
    app.cli.add_command(apps_cmd)
    app.cli.add_command(workspaces_cli)
    app.cli.add_command(invites_cli)
    app.cli.add_command(service_accounts_cli)
    app.cli.add_command(tokens_cli)
    from platform_app.core.data.cli import data_cli
    app.cli.add_command(data_cli)
    from platform_app.core.alerts.cli import alerts_cli
    app.cli.add_command(alerts_cli)
    from platform_app.core.generator import new_feature
    app.cli.add_command(new_feature)
    from platform_app.core.app_generator import new_app
    app.cli.add_command(new_app)
    from platform_app.core.backup import register_cli as register_backup
    register_backup(app)
    from platform_app.core.starter import starter_data_cmd
    app.cli.add_command(starter_data_cmd)
    from platform_app.core.imports import import_cmd
    app.cli.add_command(import_cmd)
    app.cli.add_command(set_password_cmd)


@click.command("seed")
@with_appcontext
def seed():
    """Ensure the default workspace, run every app's seed() and create the dev owner (non-production)."""
    from platform_app.core import registry
    from platform_app.core.models import User
    from platform_app.core.workspaces import ensure_default_workspace, membership, set_membership

    ws = ensure_default_workspace()
    # Dev charts: fake series + observations (no network). Skip in production.
    if current_app.config["ENV_NAME"] != "production":
        from platform_app.core.data.fake_seed import ensure_fake_series
        ensure_fake_series(commit=False)
    for pkg in registry.app_packages(registry.enabled_names()):  # enabled apps' seed() hooks
        if hasattr(pkg, "seed"):
            pkg.seed()
    email = current_app.config["DEV_OWNER_EMAIL"]
    pw = current_app.config.get("DEV_OWNER_PASSWORD")
    if current_app.config["ENV_NAME"] == "production" or not pw:
        click.echo("Skipping dev owner (production or DEV_OWNER_PASSWORD unset). "
                   "Use `flask create-user EMAIL --role owner`.")
    else:
        u = db.session.execute(db.select(User).filter_by(email=email)).scalar()
        if u is None:
            u = User(email=email, name="Dev Owner", role="owner")
            u.set_password(pw)
            db.session.add(u)
            click.echo(f"Created dev owner {email} / {pw}")
        else:
            click.echo(f"Dev owner {email} already exists")
        m = membership(u, ws) if u.id else None
        if m is None or m.role != "owner":
            set_membership(u, ws, "owner")
            click.echo(f"Dev owner is owner of workspace {ws.slug!r}")
    db.session.commit()
    if current_app.config["ENV_NAME"] != "production":
        # BLS CPI from fixtures (no network), then example watchlist/rules and one evaluation so
        # the demo inbox has an alert (in-app only). After the main commit and the dev owner so
        # connector budget writes are not blocked by the open fake-series transaction, and the
        # owner gets the notification.
        from platform_app.core.alerts.evaluator import evaluate_alerts
        from platform_app.core.alerts.seed import seed_demo
        from platform_app.core.data.bls_demo_seed import ensure_bls_cpi_demo
        ensure_bls_cpi_demo(commit=False)
        # Apps may link seeded rows once the demo series exist. No app module is
        # imported here; a missing refresh.relink hook is a no-op.
        for fn in registry.collect("refresh", "relink", registry.enabled_names()):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 - one hook must not abort seed
                db.session.rollback()
                click.echo(f"Relink hook failed: {type(exc).__name__}")
        seed_demo(ws)
        out = evaluate_alerts()
        click.echo(f"Alerts: {out['rules']} rules checked, {out['fired']} fired")


@click.command("apps")
@with_appcontext
def apps_cmd():
    """List discovered apps and whether ENABLED_APPS turns them on."""
    from platform_app.core import registry
    enabled = set(registry.enabled_names())
    for m in registry.manifests():
        state = "enabled" if m.name in enabled else "disabled"
        click.echo(f"{m.name:<16} {state:<9} {m.title}: {m.description}".rstrip(": "))


@click.command("create-user")
@click.argument("email")
@click.option("--role", type=click.Choice(["owner", "admin", "member", "viewer", "staff", "driver"]),
              default="viewer", show_default=True, help="Workspace role (staff/driver are legacy aliases)")
@click.option("--workspace", "workspace_slug", default=None, help="Workspace slug (default: the default workspace)")
@click.option("--name", default="")
@click.password_option()
@with_appcontext
def create_user(email, role, workspace_slug, name, password):
    """Create a user in a workspace (prompts for a password)."""
    from platform_app.core.models import User, Workspace
    from platform_app.core.workspaces import ensure_default_workspace, normalize_role, set_membership

    email = email.strip().lower()
    if db.session.execute(db.select(User).filter_by(email=email)).scalar():
        raise click.ClickException(f"{email} already exists")
    if workspace_slug:
        ws = db.session.execute(db.select(Workspace).filter_by(slug=workspace_slug)).scalar()
        if ws is None:
            raise click.ClickException(f"No workspace {workspace_slug!r}")
    else:
        ws = ensure_default_workspace()
    role = normalize_role(role)
    u = User(email=email, name=name or email.split("@")[0])
    u.set_password(password)
    db.session.add(u)
    set_membership(u, ws, role)
    db.session.commit()
    click.echo(f"Created {email} as {role} of workspace {ws.slug!r}")


@click.command("set-password")
@click.argument("email")
@click.password_option()
@with_appcontext
def set_password_cmd(email, password):
    """Set an existing user's password (prompts). Other sessions for that user are signed out."""
    from platform_app.core.models import User

    email = email.strip().lower()
    if len(password) < 8:
        raise click.ClickException("Password must be at least 8 characters.")
    user = db.session.execute(db.select(User).filter_by(email=email)).scalar()
    if user is None:
        raise click.ClickException(f"No user {email}")
    user.change_password(password)
    db.session.commit()
    click.echo(f"Password updated for {email}")


@click.group("workspaces")
def workspaces_cli():
    """Workspace commands."""


@workspaces_cli.command("list")
@with_appcontext
def workspaces_list():
    """List workspaces with member counts."""
    from platform_app.core.models import Membership, Workspace
    rows = db.session.execute(
        db.select(Workspace, db.func.count(Membership.id)).outerjoin(Membership)
        .group_by(Workspace.id).order_by(Workspace.id)).all()
    for ws, n in rows:
        click.echo(f"{ws.id:<4} {ws.slug:<24} {n:>3} member(s)  {ws.name}")


@workspaces_cli.command("create")
@click.argument("slug")
@click.option("--name", default="")
@click.option("--owner", "owner_email", required=True, help="Existing user who becomes the owner")
@with_appcontext
def workspaces_create(slug, name, owner_email):
    """Create a workspace with an owner."""
    from platform_app.core.models import User, Workspace
    from platform_app.core.models.workspace import SLUG_RULE, valid_slug
    from platform_app.core.workspaces import set_membership
    slug = slug.strip().lower()
    if not valid_slug(slug):
        raise click.ClickException(SLUG_RULE)
    if db.session.execute(db.select(Workspace).filter_by(slug=slug)).scalar():
        raise click.ClickException(f"Workspace {slug!r} already exists")
    owner = db.session.execute(db.select(User).filter_by(email=owner_email.strip().lower())).scalar()
    if owner is None:
        raise click.ClickException(f"No user {owner_email}")
    ws = Workspace(slug=slug, name=name or slug.replace("-", " ").title())
    db.session.add(ws)
    set_membership(owner, ws, "owner")
    db.session.commit()
    click.echo(f"Created workspace {slug!r} (id {ws.id}) owned by {owner.email}")


@workspaces_cli.command("add-member")
@click.argument("slug")
@click.argument("email")
@click.option("--role", type=click.Choice(["owner", "admin", "member", "viewer"]), default="viewer",
              show_default=True)
@with_appcontext
def workspaces_add_member(slug, email, role):
    """Add a user to a workspace, or change their role there."""
    from platform_app.core.models import User, Workspace
    from platform_app.core.workspaces import membership, owner_count, set_membership
    ws = db.session.execute(db.select(Workspace).filter_by(slug=slug)).scalar()
    user = db.session.execute(db.select(User).filter_by(email=email.strip().lower())).scalar()
    if ws is None or user is None:
        raise click.ClickException("Unknown workspace or user")
    m = membership(user, ws)
    if m is not None and m.role == "owner" and role != "owner" and owner_count(ws, m) == 0:
        raise click.ClickException("A workspace needs at least one owner")
    set_membership(user, ws, role)
    db.session.commit()
    click.echo(f"{user.email} is now {role} of {slug!r}")


@click.group("invites")
def invites_cli():
    """Single-use workspace invites (how accounts are created when SIGNUP_MODE=invite)."""


@invites_cli.command("create")
@click.option("--workspace", "workspace_slug", default="default", show_default=True)
@click.option("--role", type=click.Choice(["admin", "member", "viewer"]), default="viewer",
              show_default=True)
@click.option("--email", default=None, help="Only this address may accept")
@click.option("--expires", default="7d", show_default=True, help="7d, 48h or 30m (at most 30d)")
@click.option("--created-by", "owner_email", default=None, help="Owner of the workspace issuing it")
@click.option("--base-url", default="", help="Prefix for the printed link, e.g. https://example.com")
@with_appcontext
def invites_create(workspace_slug, role, email, expires, owner_email, base_url):
    """Create an invite and print its link once (only a hash is stored)."""
    from platform_app.core.invites import InviteError, create_invite
    from platform_app.core.models import User, Workspace
    ws = db.session.execute(db.select(Workspace).filter_by(slug=workspace_slug)).scalar()
    if ws is None:
        raise click.ClickException(f"No workspace {workspace_slug!r}")
    owner = None
    if owner_email:
        owner = db.session.execute(db.select(User).filter_by(email=owner_email.strip().lower())).scalar()
        if owner is None:
            raise click.ClickException(f"No user {owner_email}")
    try:
        inv, token = create_invite(ws, role, owner, expires=expires, email=email)
    except InviteError as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from None
    db.session.commit()
    click.echo(f"Invite #{inv.id} to {ws.slug!r} as {inv.role}, expires {inv.expires_at:%Y-%m-%d %H:%M} UTC"
               + (f", for {inv.email}" if inv.email else ""))
    click.echo("Link (shown once, single use):")
    click.echo(f"{base_url.rstrip('/')}/invite/{token}")


@invites_cli.command("list")
@click.option("--all", "show_all", is_flag=True, help="Include used, revoked and expired invites")
@with_appcontext
def invites_list(show_all):
    """List invites (prefixes only)."""
    from platform_app.core.models.invite import Invite
    rows = db.session.execute(db.select(Invite).order_by(Invite.id)).scalars().all()
    for inv in rows:
        if show_all or inv.status == "open":
            click.echo(f"{inv.id:<4} {inv.prefix}...  {inv.workspace.slug:<16} {inv.role:<7} {inv.status:<8} "
                       f"expires {inv.expires_at:%Y-%m-%d %H:%M}  {inv.email or ''}".rstrip())


@invites_cli.command("revoke")
@click.argument("invite_id", type=int)
@with_appcontext
def invites_revoke(invite_id):
    """Withdraw an unused invite."""
    from platform_app.core.invites import revoke_invite
    from platform_app.core.models.invite import Invite
    inv = db.session.get(Invite, invite_id)
    if inv is None:
        raise click.ClickException(f"No invite {invite_id}")
    if inv.status in ("used", "revoked"):
        raise click.ClickException(f"Invite {invite_id} is already {inv.status}")
    revoke_invite(inv)
    db.session.commit()
    click.echo(f"Revoked invite {invite_id}")


def _workspace_or_fail(slug):
    from platform_app.core.models import Workspace
    from platform_app.core.workspaces import ensure_default_workspace
    if not slug:
        return ensure_default_workspace()
    ws = db.session.execute(db.select(Workspace).filter_by(slug=slug)).scalar()
    if ws is None:
        raise click.ClickException(f"No workspace {slug!r}")
    return ws


def _service_account_or_fail(ref, workspace_slug=None):
    from platform_app.core.models import ServiceAccount
    stmt = db.select(ServiceAccount)
    if str(ref).isdigit():
        stmt = stmt.filter_by(id=int(ref))
    else:
        stmt = stmt.filter_by(name=ref)
        if workspace_slug:
            stmt = stmt.filter_by(workspace_id=_workspace_or_fail(workspace_slug).id)
    found = db.session.execute(stmt).scalars().all()
    if not found:
        raise click.ClickException(f"No service account {ref!r}")
    if len(found) > 1:
        raise click.ClickException(f"{ref!r} exists in several workspaces; add --workspace or use the id")
    return found[0]


@click.group("service-accounts")
def service_accounts_cli():
    """Bot identities for API tokens."""


@service_accounts_cli.command("create")
@click.argument("name")
@click.option("--workspace", "workspace_slug", default=None, help="Workspace slug (default: default)")
@click.option("--role", "role_ceiling", type=click.Choice(["viewer", "member", "admin"]), default="viewer",
              show_default=True, help="Role ceiling: the most any of its tokens can do")
@click.option("--created-by", "created_by_email", default=None)
@with_appcontext
def service_accounts_create(name, workspace_slug, role_ceiling, created_by_email):
    """Create a service account in a workspace."""
    from platform_app.core.auth.tokens import TokenError, create_service_account
    from platform_app.core.models import User
    creator = None
    if created_by_email:
        creator = db.session.execute(db.select(User).filter_by(email=created_by_email.strip().lower())).scalar()
        if creator is None:
            raise click.ClickException(f"No user {created_by_email}")
    try:
        sa = create_service_account(name, _workspace_or_fail(workspace_slug), role_ceiling, creator)
    except TokenError as exc:
        raise click.ClickException(str(exc)) from None
    db.session.commit()
    click.echo(f"Created service account #{sa.id} {sa.name!r} in {sa.workspace.slug!r} (ceiling {sa.role_ceiling})")


@service_accounts_cli.command("list")
@with_appcontext
def service_accounts_list():
    """List service accounts."""
    from platform_app.core.models import ServiceAccount
    for sa in db.session.execute(db.select(ServiceAccount).order_by(ServiceAccount.id)).scalars():
        state = "disabled" if sa.disabled else "active"
        click.echo(f"#{sa.id:<4} {sa.name:<24} {sa.workspace.slug:<16} {sa.role_ceiling:<7} {state}")


@service_accounts_cli.command("disable")
@click.argument("ref")
@click.option("--workspace", "workspace_slug", default=None)
@click.option("--enable", is_flag=True, help="Re-enable instead")
@with_appcontext
def service_accounts_disable(ref, workspace_slug, enable):
    """Disable (or --enable) a service account; its tokens stop working at once."""
    sa = _service_account_or_fail(ref, workspace_slug)
    sa.disabled = not enable
    db.session.commit()
    click.echo(f"{sa.name!r} is now {'active' if enable else 'disabled'}")


@click.group("tokens")
def tokens_cli():
    """Scoped API tokens (shown once at creation; only a hash is stored)."""


@tokens_cli.command("create")
@click.option("--service-account", "sa_ref", default=None, help="Service account name or id")
@click.option("--user", "user_email", default=None, help="Or: a personal scoped token for this user")
@click.option("--workspace", "workspace_slug", default=None,
              help="Workspace slug (user tokens; service accounts use their own)")
@click.option("--scopes", required=True, help="Comma list, e.g. greetings:read,products:write or *:read")
@click.option("--expires", default="90d", show_default=True, help="90d, 12h, 30m, YYYY-MM-DD (at most 90d); never only for --service-account")
@click.option("--name", default="", help="Label shown in lists")
@with_appcontext
def tokens_create(sa_ref, user_email, workspace_slug, scopes, expires, name):
    """Create a token and print it once."""
    from platform_app.core.auth.tokens import TokenError, issue_token
    from platform_app.core.models import User
    if bool(sa_ref) == bool(user_email):
        raise click.ClickException("Pass exactly one of --service-account or --user")
    sa = user = None
    if sa_ref:
        sa = _service_account_or_fail(sa_ref, workspace_slug)
        ws = sa.workspace if not workspace_slug else _workspace_or_fail(workspace_slug)
    else:
        user = db.session.execute(db.select(User).filter_by(email=user_email.strip().lower())).scalar()
        if user is None:
            raise click.ClickException(f"No user {user_email}")
        ws = _workspace_or_fail(workspace_slug)
    try:
        tok, plaintext = issue_token(scopes=scopes.split(","), expires=expires, service_account=sa, user=user,
                                     workspace=ws, name=name)
    except TokenError as exc:
        raise click.ClickException(str(exc)) from None
    db.session.commit()
    click.echo(f"Token #{tok.id} for {tok.owner_label} in {tok.workspace.slug!r}")
    click.echo(f"  scopes:  {', '.join(tok.scopes)}")
    click.echo(f"  expires: {tok.expires_at.isoformat() + 'Z' if tok.expires_at else 'never'}")
    click.echo("Copy it now; it is not stored and cannot be shown again:")
    click.echo(plaintext)


@tokens_cli.command("list")
@click.option("--all", "show_all", is_flag=True, help="Include revoked and expired tokens")
@with_appcontext
def tokens_list(show_all):
    """List tokens (prefix only, never the token)."""
    from platform_app.core.models import ApiToken
    for t in db.session.execute(db.select(ApiToken).order_by(ApiToken.id)).scalars():
        if not show_all and t.status != "active":
            continue
        exp = t.expires_at.strftime("%Y-%m-%d %H:%M") if t.expires_at else "never"
        used = t.last_used_at.strftime("%Y-%m-%d %H:%M") if t.last_used_at else "never"
        click.echo(f"#{t.id:<4} {t.prefix}...  {t.owner_label:<28} {t.workspace.slug:<12} {t.status:<8} "
                   f"expires={exp} last_used={used} scopes={','.join(t.scopes)}")


@tokens_cli.command("revoke")
@click.argument("ref")
@with_appcontext
def tokens_revoke(ref):
    """Revoke a token by id or by its displayed prefix."""
    from platform_app.core.auth.tokens import revoke_token
    from platform_app.core.models import ApiToken
    stmt = db.select(ApiToken).filter_by(id=int(ref)) if ref.isdigit() else \
        db.select(ApiToken).filter_by(prefix=ref.rstrip("."))
    found = db.session.execute(stmt).scalars().all()
    if len(found) != 1:
        raise click.ClickException("No such token" if not found else "Prefix is ambiguous; use the id")
    revoke_token(found[0])
    db.session.commit()
    click.echo(f"Revoked token #{found[0].id} ({found[0].prefix}...)")


@tokens_cli.command("scopes")
@with_appcontext
def tokens_scopes():
    """List the scopes declared by enabled endpoints."""
    from platform_app.core.scopes import enabled_scopes
    for scope in enabled_scopes():
        click.echo(scope)


@click.group("jobs")
def jobs_cli():
    """Background job queue commands."""


@jobs_cli.command("list")
@click.option("--status", default=None)
@click.option("--limit", default=20)
@with_appcontext
def jobs_list(status, limit):
    """Show recent jobs."""
    from platform_app.core.models import Job
    stmt = db.select(Job).order_by(Job.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status == status)
    for j in db.session.execute(stmt).scalars():
        click.echo(f"#{j.id:<5} {j.name:<18} {j.status:<8} attempts={j.attempts} result={j.result} error={j.error or ''}")


@jobs_cli.command("enqueue")
@click.argument("name")
@click.option("--payload", default="{}", help="JSON kwargs for the task")
@with_appcontext
def jobs_enqueue(name, payload):
    """Enqueue a job by name, e.g. `flask jobs enqueue nightly_digest`."""
    import json
    from platform_app.core.jobs import enabled_tasks, enqueue
    tasks = enabled_tasks()
    if name not in tasks:
        raise click.ClickException(f"Unknown job (or its app is disabled). Available: {', '.join(sorted(tasks))}")
    j = enqueue(name, **json.loads(payload))
    click.echo(f"Enqueued #{j.id} {name}")


@jobs_cli.command("run")
@with_appcontext
def jobs_run():
    """Run all due jobs once in this process and exit."""
    from platform_app.core.jobs import run_pending
    click.echo(f"Ran {run_pending()} job(s)")


@jobs_cli.command("tick")
@with_appcontext
def jobs_tick():
    """One cron pass: due schedules, the nightly digest once NIGHTLY_HOUR has passed, due jobs.

    Safe every 15 minutes and twice at once (deduped per day, claims are atomic). Prints one
    summary line (log records still follow LOG_LEVEL). Exits 1 only when a step crashed, with
    a stderr line and the redacted traceback per crashed step; a failed job retries and
    alerts as usual."""
    import sys

    from platform_app.core.jobs import tick
    from platform_app.core.observability import redact_text
    out = tick()
    click.echo(f"jobs tick: refreshes={out['refreshes']} nightly={out['nightly']} "
               f"alerts={out['alerts']} ran={out['ran']} errors={','.join(out['errors']) or 'none'}")
    if out["errors"]:
        # stderr, so cron mails it (stdout and the app log go to jobs.log)
        for name in out["errors"]:
            click.echo(f"jobs tick: step {name} failed ({out['error_types'][name]})", err=True)
            click.echo(redact_text(out["tracebacks"][name]).rstrip(), err=True)
        sys.exit(1)


@jobs_cli.command("tasks")
def jobs_tasks():
    """List registered task names."""
    from platform_app.core.jobs import enabled_tasks
    for name, fn in sorted(enabled_tasks().items()):
        click.echo(f"{name:<18} {(fn.__doc__ or '').strip().splitlines()[0] if fn.__doc__ else ''}")


@click.command("worker")
@with_appcontext
def worker():
    """Run the job worker + nightly scheduler in the foreground (separate process)."""
    from platform_app.core.jobs import build_scheduler
    sched = build_scheduler(current_app._get_current_object(), blocking=True)
    click.echo(f"Worker polling every {current_app.config['JOB_POLL_SECONDS']}s; "
               f"nightly digest at {current_app.config['NIGHTLY_HOUR']:02d}:00 {current_app.config['DISPLAY_TZ']}")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass
