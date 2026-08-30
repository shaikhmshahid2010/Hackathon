const chatWindow = document.getElementById("chat-window");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");

function appendMessage(text, role) {
    const wrapper = document.createElement("div");
    wrapper.className = `chat-message ${role}`;
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrapper.appendChild(bubble);
    chatWindow.appendChild(wrapper);
    chatWindow.scrollTop = chatWindow.scrollHeight;
}

if (chatForm) {
    const conversationId = chatForm.getAttribute("data-conversation-id");

    chatForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const text = chatInput.value.trim();
        if (!text) return;

        appendMessage(text, "user");
        chatInput.value = "";
        chatInput.disabled = true;

        const thinking = document.createElement("div");
        thinking.className = "chat-message bot";
        thinking.innerHTML = '<div class="bubble">Thinking...</div>';
        chatWindow.appendChild(thinking);
        chatWindow.scrollTop = chatWindow.scrollHeight;

        try {
            const res = await fetch(`/chat/${conversationId}/send`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ message: text }),
            });

            thinking.remove();

            if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                appendMessage(errData.error || "Something went wrong.", "bot");
                return;
            }

            const data = await res.json();
            appendMessage(data.reply, "bot");
        } catch (err) {
            thinking.remove();
            appendMessage("Network error — please try again.", "bot");
        } finally {
            chatInput.disabled = false;
            chatInput.focus();
        }
    });
}
