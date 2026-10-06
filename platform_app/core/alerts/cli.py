"""`flask alerts`: evaluate alert rules from the command line."""
import click
from flask.cli import with_appcontext


@click.group("alerts")
def alerts_cli():
    """Watchlists and alerts (see docs/alerts.md)."""


@alerts_cli.command("evaluate")
@click.option("--series-id", "series_ids", type=int, multiple=True,
              help="Only rules on this series (repeatable). Default: every enabled rule.")
@click.option("--enqueue", is_flag=True, help="Queue an evaluate_alerts job instead of running now.")
@with_appcontext
def alerts_evaluate(series_ids, enqueue):
    """Check enabled rules against the latest observations; record deduped alert events."""
    if enqueue:
        from platform_app.core.jobs import enqueue as enqueue_job
        j = enqueue_job("evaluate_alerts", series_ids=list(series_ids) or None, trigger="cli")
        click.echo(f"Queued evaluate_alerts job #{j.id}")
        return
    from platform_app.core.alerts.evaluator import evaluate_alerts
    out = evaluate_alerts(list(series_ids) or None)
    click.echo(f"Checked {out['rules']} rules: {out['fired']} fired, {out['duplicates']} already recorded, "
               f"{out['rearmed']} re-armed, {out['held']} still firing, {out['no_data']} without data, "
               f"{out['failed']} failed")
    if out["failed"]:
        raise click.ClickException(f"{out['failed']} rules failed (ids {out['failed_rule_ids']}); "
                                   "they stay armed, see the error log")
