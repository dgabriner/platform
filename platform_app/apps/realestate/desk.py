"""Load or create the acquisition desk row for a property in its workspace."""
from platform_app.apps.realestate.models.activity import Activity
from platform_app.apps.realestate.models.desk import Desk
from platform_app.apps.realestate.models.dossier_fact import DossierFact
from platform_app.apps.realestate.models.scenario import UnderwriteScenario
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


def get_desk(prop) -> Desk | None:
    return db.session.execute(
        db.select(Desk).where(Desk.workspace_id == prop.workspace_id, Desk.property_id == prop.id)
    ).scalar_one_or_none()


def get_or_create_desk(prop) -> Desk:
    desk = get_desk(prop)
    if desk is None:
        desk = Desk(workspace_id=prop.workspace_id, property_id=prop.id, favorite=False)
        db.session.add(desk)
        db.session.flush()
    return desk


def desks_by_property(workspace_id: int) -> dict:
    rows = db.session.execute(db.select(Desk).where(Desk.workspace_id == workspace_id)).scalars().all()
    return {d.property_id: d for d in rows}


def facts_for(prop) -> list:
    return db.session.execute(
        db.select(DossierFact).where(DossierFact.workspace_id == prop.workspace_id,
                                     DossierFact.property_id == prop.id)
        .order_by(DossierFact.field_key)
    ).scalars().all()


def scenarios_for(prop) -> list:
    return db.session.execute(
        db.select(UnderwriteScenario).where(UnderwriteScenario.workspace_id == prop.workspace_id,
                                  UnderwriteScenario.property_id == prop.id)
        .order_by(UnderwriteScenario.id)
    ).scalars().all()


def activities_for(prop) -> list:
    return db.session.execute(
        db.select(Activity).where(Activity.workspace_id == prop.workspace_id,
                                  Activity.property_id == prop.id)
        .order_by(Activity.done, Activity.due_on, Activity.id)
    ).scalars().all()


def overdue_follow_ups(workspace_id: int, today) -> list:
    return db.session.execute(
        db.select(Desk).where(Desk.workspace_id == workspace_id, Desk.follow_up_on.is_not(None),
                              Desk.follow_up_on < today)
        .order_by(Desk.follow_up_on, Desk.id).limit(50)
    ).scalars().all()


def upcoming_deadlines(workspace_id: int, today, horizon) -> list:
    return db.session.execute(
        db.select(Activity).where(Activity.workspace_id == workspace_id, Activity.done.is_(False),
                                  Activity.due_on.is_not(None), Activity.due_on >= today,
                                  Activity.due_on <= horizon)
        .order_by(Activity.due_on, Activity.id).limit(50)
    ).scalars().all()


def touch(row) -> None:
    row.updated_at = utcnow()
