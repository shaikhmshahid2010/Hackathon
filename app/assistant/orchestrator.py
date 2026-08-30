"""
Core assistant logic.

Instead of a separate classification step, we let Gemini itself decide
whether a message needs an order tool (place/track/cancel) or is a plain
FAQ question, using Gemini's function-calling feature:

  - Three Python functions (place_order, track_order, cancel_order) are
    registered as "tools" the model can call.
  - Retrieved FAQ context (from FAISS) is always included in the prompt as
    grounding material.
  - If the model decides the message is order-related, it calls the
    relevant tool; we execute it against the database and let the SDK feed
    the result back to the model for a natural-language reply.
  - If the model doesn't call any tool, we treat it as an FAQ answer and it
    must stick to the supplied CONTEXT (system prompt enforces this), with a
    fixed refusal string when the context isn't enough.

This keeps "which mode is this message" entirely inside the LLM's tool-use
decision — the user never has to pick a mode.
"""
import time

from app import db
from app.models import Order
from app.rag import ingest as rag_ingest

REFUSAL_MESSAGE = (
    "I don't have enough information in the knowledge base to answer that question."
)

SYSTEM_PROMPT_TEMPLATE = """You are a customer support and ordering assistant for an online store.

You can do two kinds of things:
1. Answer FAQ / support questions using ONLY the CONTEXT block provided with
   each message. Never use outside knowledge. If the CONTEXT does not contain
   enough information, reply with exactly: "{refusal}"
2. Handle order actions using the tools available to you:
   - place_order: when the user wants to buy/order something. Ask for the
     product name and quantity if not given, otherwise call the tool.
   - track_order: when the user wants to know the status of an existing
     order. You need their order number — ask for it if not provided.
   - cancel_order: when the user wants to cancel an order. You need their
     order number — ask for it if not provided.

Decide for yourself, based on the user's message, whether it is an FAQ
question or an order-related request — the user will not tell you which.
Be concise and friendly. Never invent order numbers or order details; only
report what the tools return.
"""


def _make_tools(user_id: int, conversation_id: int, called_tool_holder: list):
    """
    Returns the three tool functions as closures bound to this user's id, so
    Gemini's automatic function calling can invoke them directly. Each
    function appends its name to called_tool_holder so the caller can later
    determine which intent was actually used (for logging/analytics).
    """

    def place_order(product: str, quantity: int = 1) -> dict:
        """Places a new order for the given product and quantity.

        Args:
            product: Name/description of the product being ordered.
            quantity: How many units to order. Defaults to 1.
        """
        called_tool_holder.append("order_place")
        order = Order(
            user_id=user_id,
            conversation_id=conversation_id,
            product=product,
            quantity=max(1, int(quantity)),
            status="placed",
        )
        db.session.add(order)
        db.session.commit()
        return {
            "order_number": order.order_number,
            "product": order.product,
            "quantity": order.quantity,
            "status": order.status,
        }

    def track_order(order_number: str) -> dict:
        """Looks up the status of an existing order by its order number.

        Args:
            order_number: The order number to look up, e.g. "ORD-AB12CD34".
        """
        called_tool_holder.append("order_track")
        order = Order.query.filter_by(order_number=order_number.strip(), user_id=user_id).first()
        if order is None:
            return {"found": False, "message": "No order found with that order number for this account."}
        return {
            "found": True,
            "order_number": order.order_number,
            "product": order.product,
            "quantity": order.quantity,
            "status": order.status,
            "placed_at": order.created_at.strftime("%Y-%m-%d %H:%M") if order.created_at else None,
        }

    def cancel_order(order_number: str) -> dict:
        """Cancels an existing order by its order number, if it belongs to
        this user and isn't already cancelled.

        Args:
            order_number: The order number to cancel, e.g. "ORD-AB12CD34".
        """
        called_tool_holder.append("order_cancel")
        order = Order.query.filter_by(order_number=order_number.strip(), user_id=user_id).first()
        if order is None:
            return {"success": False, "message": "No order found with that order number for this account."}
        if order.status == "cancelled":
            return {"success": False, "message": "That order is already cancelled."}
        from datetime import datetime

        order.status = "cancelled"
        order.cancelled_at = datetime.utcnow()
        db.session.commit()
        return {"success": True, "order_number": order.order_number, "status": order.status}

    return [place_order, track_order, cancel_order]


def _build_context_block(app_config, message: str) -> str:
    results = rag_ingest.retrieve(app_config, message, app_config["TOP_K"])
    if not results:
        return "(no relevant knowledge base content found)"

    blocks = []
    for score, record in results:
        if score < app_config["RELEVANCE_THRESHOLD"]:
            continue
        blocks.append(f"[{record['filename']} | section {record['page']}]\n{record['chunk_text']}")

    if not blocks:
        return "(no relevant knowledge base content found)"
    return "\n\n---\n\n".join(blocks)


def _history_to_gemini_format(history):
    """history: list of Message model instances, oldest first."""
    formatted = []
    for m in history:
        role = "user" if m.role == "user" else "model"
        formatted.append({"role": role, "parts": [m.content]})
    return formatted


def handle_message(app_config, user_id: int, conversation_id: int, message_text: str, history=None):
    """
    Returns dict: {reply, intent, input_tokens, output_tokens, cost, latency_ms}
    """
    import google.generativeai as genai

    api_key = app_config.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set. Add it to your .env file.")

    genai.configure(api_key=api_key)

    started = time.time()

    called_tools = []
    tools = _make_tools(user_id, conversation_id, called_tools)

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(refusal=REFUSAL_MESSAGE)
    context_block = _build_context_block(app_config, message_text)

    model = genai.GenerativeModel(
        model_name=app_config["GEMINI_MODEL"],
        system_instruction=system_prompt,
        tools=tools,
    )

    chat_history = _history_to_gemini_format(history or [])
    chat = model.start_chat(history=chat_history, enable_automatic_function_calling=True)

    prompt = f"CONTEXT (for FAQ questions only):\n{context_block}\n\nUSER MESSAGE:\n{message_text}"
    response = chat.send_message(prompt)

    reply_text = (response.text or "").strip()

    input_tokens = None
    output_tokens = None
    try:
        usage = response.usage_metadata
        input_tokens = usage.prompt_token_count
        output_tokens = usage.candidates_token_count
    except Exception: 
        pass

    cost = None
    if input_tokens is not None and output_tokens is not None:
        cost = (
            (input_tokens / 1000.0) * app_config["PRICE_PER_1K_INPUT_TOKENS"]
            + (output_tokens / 1000.0) * app_config["PRICE_PER_1K_OUTPUT_TOKENS"]
        )

    intent = called_tools[-1] if called_tools else "faq"
    if not called_tools and REFUSAL_MESSAGE in reply_text:
        intent = "faq_refused"

    latency_ms = int((time.time() - started) * 1000)

    return {
        "reply": reply_text,
        "intent": intent,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost": cost,
        "latency_ms": latency_ms,
    }
