function pollDocumentStatuses() {
    const rows = document.querySelectorAll("#documents-table tbody tr[data-doc-id]");
    rows.forEach(async (row) => {
        const docId = row.getAttribute("data-doc-id");
        const statusBadge = row.querySelector('[data-field="status"]');
        if (!statusBadge) return;
        const current = statusBadge.textContent.trim();
        if (current === "done" || current === "failed") return;

        try {
            const res = await fetch(`/admin/documents/${docId}/status`);
            if (!res.ok) return;
            const data = await res.json();

            statusBadge.textContent = data.status;
            statusBadge.className = `badge badge-${data.status}`;

            const pageCell = row.querySelector('[data-field="page_count"]');
            const chunkCell = row.querySelector('[data-field="chunk_count"]');
            if (pageCell) pageCell.textContent = data.page_count ?? "—";
            if (chunkCell) chunkCell.textContent = data.chunk_count ?? "—";

            if (data.status === "done" || data.status === "failed") {
                setTimeout(() => window.location.reload(), 800);
            }
        } catch (err) {}
    });
}

setInterval(pollDocumentStatuses, 3000);
pollDocumentStatuses();
