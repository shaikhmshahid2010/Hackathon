import json
import os
import threading
import time
from collections import defaultdict
from datetime import datetime
from functools import wraps

import numpy as np
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from app import db
from app.models import Conversation, Document, Message, User
from app.rag import ingest as rag_ingest
from app.rag import store as rag_store
from app.rag.model import get_embedding_model

admin_bp = Blueprint("admin", __name__, template_folder="../templates/admin")


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)

    return wrapper


def _file_extension(filename):
    return filename.rsplit(".", 1)[1].lower() if "." in filename else ""


def _allowed_file(filename):
    return _file_extension(filename) in current_app.config["ALLOWED_EXTENSIONS"]



def _run_ingestion_in_background(app, document_id):
    with app.app_context():
        document = Document.query.get(document_id)
        if document is None:
            return
        document.status = "processing"
        db.session.commit()
        try:
            result = rag_ingest.ingest_document(app.config, document)
            document.status = "done"
            document.page_count = result["page_count"]
            document.chunk_count = result["chunk_count"]
            document.duration_seconds = result["duration_seconds"]
            document.ingested_at = datetime.utcnow()
            document.error_message = None
        except Exception as exc:  
            document.status = "failed"
            document.error_message = str(exc)
        finally:
            db.session.commit()


def _trigger_ingestion(document_id):
    app = current_app._get_current_object()
    thread = threading.Thread(target=_run_ingestion_in_background, args=(app, document_id), daemon=True)
    thread.start()



@admin_bp.route("/documents", methods=["GET"])
@login_required
@admin_required
def documents():
    docs = Document.query.order_by(Document.uploaded_at.desc()).all()
    allowed = ", ".join(sorted(current_app.config["ALLOWED_EXTENSIONS"]))
    return render_template("admin/documents.html", documents=docs, allowed_extensions=allowed)


@admin_bp.route("/documents/upload", methods=["POST"])
@login_required
@admin_required
def upload_document():
    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("Please choose a file to upload.", "error")
        return redirect(url_for("admin.documents"))

    if not _allowed_file(file.filename):
        allowed = ", ".join(sorted(current_app.config["ALLOWED_EXTENSIONS"]))
        flash(f"Unsupported file type. Allowed: {allowed}", "error")
        return redirect(url_for("admin.documents"))

    filename = secure_filename(file.filename)
    file_type = _file_extension(filename)
    unique_name = f"{int(time.time())}_{filename}"
    save_path = os.path.join(current_app.config["UPLOAD_FOLDER"], unique_name)
    file.save(save_path)

    if file_type == "json":
        try:
            with open(save_path, "r", encoding="utf-8", errors="ignore") as f:
                json.load(f)
        except json.JSONDecodeError as exc:
            os.remove(save_path)
            flash(f"Invalid JSON file: {exc}", "error")
            return redirect(url_for("admin.documents"))

    document = Document(
        filename=filename, stored_path=save_path, file_type=file_type,
        uploaded_by=current_user.id, status="pending",
    )
    db.session.add(document)
    db.session.commit()

    flash(f"Uploaded {filename}. Click 'Ingest' to process it.", "success")
    return redirect(url_for("admin.documents"))


@admin_bp.route("/documents/<int:doc_id>/ingest", methods=["POST"])
@login_required
@admin_required
def ingest_document_route(doc_id):
    document = Document.query.get_or_404(doc_id)
    if document.status == "processing":
        flash("This document is already being ingested.", "info")
        return redirect(url_for("admin.documents"))

    document.status = "pending"
    document.error_message = None
    db.session.commit()
    _trigger_ingestion(document.id)

    flash(f"Ingestion started for {document.filename}.", "success")
    return redirect(url_for("admin.documents"))


@admin_bp.route("/documents/<int:doc_id>/status", methods=["GET"])
@login_required
@admin_required
def document_status(doc_id):
    document = Document.query.get_or_404(doc_id)
    return jsonify(document.to_dict())


@admin_bp.route("/documents/<int:doc_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_document(doc_id):
    """Deletes the document row AND removes its chunks from the FAISS vector
    store (not just hiding it in the UI) by rebuilding the index from the
    surviving chunks' text."""
    document = Document.query.get_or_404(doc_id)

    all_records = rag_store.get_all_records(current_app.config)
    keep_records = [r for r in all_records if r["doc_id"] != document.id]

    if keep_records:
        model = get_embedding_model(current_app.config["EMBEDDING_MODEL"])
        texts = [f"passage: {r['chunk_text']}" for r in keep_records]
        embeddings = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        embeddings = np.asarray(embeddings, dtype="float32")
        rag_store.rebuild_index(current_app.config, embeddings, keep_records)
    else:
        rag_store.rebuild_index(current_app.config, np.zeros((0, 1), dtype="float32"), [])

    if os.path.exists(document.stored_path):
        try:
            os.remove(document.stored_path)
        except OSError:
            pass

    db.session.delete(document)
    db.session.commit()

    flash(f"Deleted {document.filename} and removed its data from the vector store.", "success")
    return redirect(url_for("admin.documents"))



@admin_bp.route("/dashboard", methods=["GET"])
@login_required
@admin_required
def dashboard():
    all_messages = Message.query.filter_by(role="assistant").all()

    total_input_tokens = sum(m.input_tokens or 0 for m in all_messages)
    total_output_tokens = sum(m.output_tokens or 0 for m in all_messages)
    total_cost = sum(m.cost or 0.0 for m in all_messages)
    total_conversations = Conversation.query.count()
    total_messages = Message.query.count()

    intent_counts = defaultdict(int)
    for m in all_messages:
        intent_counts[m.intent or "unknown"] += 1

    # Per-user usage summary
    per_user = defaultdict(lambda: {"tokens": 0, "cost": 0.0, "messages": 0, "conversations": set()})
    for m in all_messages:
        user_id = m.conversation.user_id
        per_user[user_id]["tokens"] += (m.input_tokens or 0) + (m.output_tokens or 0)
        per_user[user_id]["cost"] += m.cost or 0.0
        per_user[user_id]["messages"] += 1
        per_user[user_id]["conversations"].add(m.conversation_id)

    users_by_id = {u.id: u for u in User.query.all()}
    user_rows = []
    for user_id, stats in per_user.items():
        user = users_by_id.get(user_id)
        if user is None:
            continue
        user_rows.append(
            {
                "user_id": user_id,
                "email": user.email,
                "tokens": stats["tokens"],
                "cost": round(stats["cost"], 6),
                "messages": stats["messages"],
                "conversations": len(stats["conversations"]),
            }
        )
    user_rows.sort(key=lambda r: r["cost"], reverse=True)

    return render_template(
        "admin/dashboard.html",
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        total_cost=round(total_cost, 6),
        total_conversations=total_conversations,
        total_messages=total_messages,
        intent_counts=dict(intent_counts),
        user_rows=user_rows,
    )


@admin_bp.route("/users/<int:user_id>/conversations", methods=["GET"])
@login_required
@admin_required
def user_conversations(user_id):
    user = User.query.get_or_404(user_id)
    conversations = (
        Conversation.query.filter_by(user_id=user_id).order_by(Conversation.updated_at.desc()).all()
    )
    conv_rows = []
    for c in conversations:
        conv_rows.append(
            {
                "id": c.id,
                "title": c.title,
                "message_count": len(c.messages),
                "tokens": c.total_tokens,
                "cost": round(c.total_cost, 6),
                "updated_at": c.updated_at,
            }
        )
    return render_template("admin/user_conversations.html", user=user, conversations=conv_rows)


@admin_bp.route("/users/<int:user_id>/conversations/<int:conversation_id>", methods=["GET"])
@login_required
@admin_required
def user_conversation_detail(user_id, conversation_id):
    user = User.query.get_or_404(user_id)
    conv = Conversation.query.get_or_404(conversation_id)
    if conv.user_id != user_id:
        abort(404)
    return render_template(
        "admin/user_conversation_detail.html", user=user, conversation=conv, messages=conv.messages
    )
