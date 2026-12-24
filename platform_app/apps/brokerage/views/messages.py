"""Messages: one list of direct texts and deal rooms, iPhone-style chats, live updates.

STUB from the foundation commit: the messages slice replaces these bodies."""
from flask import jsonify, render_template

from platform_app.apps.brokerage import access, queries
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.get("/messages")
@member_required
def messages():
    return render_template("brokerage/_todo.html", title="Messages")


@bp.get("/messages/new")
@member_required
def message_new():
    return render_template("brokerage/_todo.html", title="New message")


@bp.get("/messages/to/<int:member_id>")
@member_required
def message_to(member_id):
    return render_template("brokerage/_todo.html", title="Message")


@bp.get("/t/<int:thread_id>")
@member_required
def thread(thread_id):
    return render_template("brokerage/_todo.html", title="Chat")


@bp.get("/t/<int:thread_id>/poll")
@member_required
def thread_poll(thread_id):
    return "", 204


@bp.post("/t/<int:thread_id>/send")
@member_required
def thread_send(thread_id):
    return render_template("brokerage/_todo.html", title="Send")


@bp.get("/unread")
@member_required
def unread():
    """Badge count for the Messages tab (polled by brk-live.js)."""
    resp = jsonify(unread=queries.unread_total(access.current_member()))
    resp.headers["Cache-Control"] = "no-store"
    return resp
