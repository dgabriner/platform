"""Deal rooms: "I'm interested", the inbox, messages (polled with htmx), the mutual reveal,
stage changes and documents.

STUB from the foundation commit: the rooms slice replaces these bodies (see the spec)."""
from flask import render_template

from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.post("/deals/<ref>/interest")
@member_required
def room_open(ref):
    return render_template("brokerage/_todo.html", title="Interested")


@bp.get("/inbox")
@member_required
def inbox():
    return render_template("brokerage/_todo.html", title="Inbox")


@bp.get("/rooms/<int:room_id>")
@member_required
def room(room_id):
    return render_template("brokerage/_todo.html", title="Deal room")


@bp.get("/rooms/<int:room_id>/messages")
@member_required
def room_messages(room_id):
    return render_template("brokerage/_todo.html", title="Messages")


@bp.post("/rooms/<int:room_id>/messages")
@member_required
def room_post(room_id):
    return render_template("brokerage/_todo.html", title="Send")


@bp.post("/rooms/<int:room_id>/reveal")
@member_required
def room_reveal(room_id):
    return render_template("brokerage/_todo.html", title="Reveal")


@bp.post("/rooms/<int:room_id>/stage")
@member_required
def room_stage(room_id):
    return render_template("brokerage/_todo.html", title="Stage")


@bp.post("/rooms/<int:room_id>/documents")
@member_required
def doc_upload(room_id):
    return render_template("brokerage/_todo.html", title="Upload")


@bp.get("/documents/<int:doc_id>")
@member_required
def doc_download(doc_id):
    return render_template("brokerage/_todo.html", title="Document")
