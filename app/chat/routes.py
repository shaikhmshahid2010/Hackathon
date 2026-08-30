import traceback

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import db
from app.assistant import orchestrator
from app.models import Conversation, Message

chat_bp = Blueprint("chat", __name__, template_folder="../templates/chat")


def _owned_conversation_or_404(conversation_id):
    conv = Conversation.query.get_or_404(conversation_id)
    if conv.user_id != current_user.id:
        abort(404)
    return conv


@chat_bp.route("", methods=["GET"])
@login_required
def chat_home():
    conversations = (
        Conversation.query.filter_by(user_id=current_user.id)
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    if not conversations:
        conv = Conversation(user_id=current_user.id, title="New chat")
        db.session.add(conv)
        db.session.commit()
        return redirect(url_for("chat.view_conversation", conversation_id=conv.id))

    return redirect(url_for("chat.view_conversation", conversation_id=conversations[0].id))


@chat_bp.route("/<int:conversation_id>", methods=["GET"])
@login_required
def view_conversation(conversation_id):
    conv = _owned_conversation_or_404(conversation_id)
    conversations = (
        Conversation.query.filter_by(user_id=current_user.id)
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    return render_template(
        "chat/chat.html",
        conversations=conversations,
        active_conversation=conv,
        messages=conv.messages,
    )


@chat_bp.route("/new", methods=["POST"])
@login_required
def new_conversation():
    conv = Conversation(user_id=current_user.id, title="New chat")
    db.session.add(conv)
    db.session.commit()
    return redirect(url_for("chat.view_conversation", conversation_id=conv.id))


@chat_bp.route("/<int:conversation_id>/delete", methods=["POST"])
@login_required
def delete_conversation(conversation_id):
    conv = _owned_conversation_or_404(conversation_id)
    db.session.delete(conv)
    db.session.commit()
    return redirect(url_for("chat.chat_home"))


@chat_bp.route("/<int:conversation_id>/send", methods=["POST"])
@login_required
def send_message(conversation_id):
    conv = _owned_conversation_or_404(conversation_id)

    data = request.get_json(silent=True) or {}
    text = (data.get("message") or "").strip()
    if not text:
        return jsonify({"error": "Message is required."}), 400

    user_msg = Message(conversation_id=conv.id, role="user", content=text)
    db.session.add(user_msg)
    db.session.commit()

    if conv.title == "New chat":
        conv.title = text[:60] + ("..." if len(text) > 60 else "")
        db.session.commit()

    history = conv.messages[:-1] 
    try:
        result = orchestrator.handle_message(
            current_app.config, current_user.id, conv.id, text, history=history
        )
    except Exception as exc:  
        traceback.print_exc()
        return jsonify({"error": f"Something went wrong: {exc}"}), 500

    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        content=result["reply"],
        intent=result["intent"],
        input_tokens=result["input_tokens"],
        output_tokens=result["output_tokens"],
        cost=result["cost"],
        latency_ms=result["latency_ms"],
    )
    db.session.add(assistant_msg)
    db.session.commit()

    return jsonify(
        {
            "reply": result["reply"],
            "intent": result["intent"],
            "conversation_title": conv.title,
        }
    )
