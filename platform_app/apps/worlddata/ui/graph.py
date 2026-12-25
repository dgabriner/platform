"""Related-thesis graph. Edges stay labeled as hypothesized research links."""
from flask import Blueprint, render_template

from platform_app.apps.worlddata.models.related_thesis import RelatedThesis
from platform_app.apps.worlddata.models.research_question import ResearchQuestion
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("worlddata_graph", __name__, url_prefix="/worlddata/graph")

# drives / driven_by are working causal hypotheses until evidence records them as established.
HYPOTHESIZED_ROLES = frozenset({"drives", "driven_by"})


@bp.get("/")
@requires_role("viewer")
def graph_page():
    theses = db.session.execute(Thesis.scoped().order_by(Thesis.title)).scalars().all()
    edges = db.session.execute(RelatedThesis.scoped().order_by(RelatedThesis.id)).scalars().all()
    questions = db.session.execute(
        ResearchQuestion.scoped().where(ResearchQuestion.status == "open")
        .order_by(ResearchQuestion.id.desc()).limit(40)
    ).scalars().all()
    nodes = [{"id": t.id, "title": t.title, "domain": t.domain or ""} for t in theses]
    links = []
    for edge in edges:
        links.append({
            "id": edge.id,
            "from_id": edge.from_thesis_id,
            "to_id": edge.to_thesis_id,
            "from_title": edge.from_thesis.title if edge.from_thesis else str(edge.from_thesis_id),
            "to_title": edge.to_thesis.title if edge.to_thesis else str(edge.to_thesis_id),
            "role": edge.role,
            "note": edge.note,
            "status": "hypothesized" if edge.role in HYPOTHESIZED_ROLES else "recorded",
        })
    return render_template(
        "worlddata/graph.html", nodes=nodes, links=links, questions=questions)
