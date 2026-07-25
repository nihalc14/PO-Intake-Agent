const fileInput = document.getElementById("file-input");
const uploadBtn = document.getElementById("upload-btn");
const uploadStatus = document.getElementById("upload-status");
const ordersUl = document.getElementById("orders-ul");
const detail = document.getElementById("detail");

let currentOrderId = null;

fileInput.addEventListener("change", () => {
  uploadBtn.disabled = !fileInput.files.length;
});

uploadBtn.addEventListener("click", async () => {
  if (!fileInput.files.length) return;
  const file = fileInput.files[0];
  const formData = new FormData();
  formData.append("file", file);

  uploadBtn.disabled = true;
  uploadStatus.textContent = "Extracting and validating…";

  try {
    const resp = await fetch("/pos/upload", { method: "POST", body: formData });
    const data = await resp.json();
    if (!resp.ok) {
      uploadStatus.textContent = `Error: ${data.detail || resp.statusText}`;
      return;
    }
    uploadStatus.textContent = `Processed order #${data.id} (${data.status}).`;
    fileInput.value = "";
    await loadOrders();
    await selectOrder(data.id);
  } catch (err) {
    uploadStatus.textContent = `Error: ${err}`;
  } finally {
    uploadBtn.disabled = !fileInput.files.length;
  }
});

async function loadOrders() {
  const resp = await fetch("/pos");
  const orders = await resp.json();
  ordersUl.innerHTML = "";
  for (const o of orders) {
    const li = document.createElement("li");
    li.className = o.id === currentOrderId ? "active" : "";
    li.innerHTML = `<div>#${o.id} — ${o.po_number || "(no PO#)"}</div>
      <div class="badge ${o.status}">${o.status.replace(/_/g, " ")}</div>`;
    li.addEventListener("click", () => selectOrder(o.id));
    ordersUl.appendChild(li);
  }
}

async function selectOrder(id) {
  currentOrderId = id;
  await loadOrders();
  const resp = await fetch(`/pos/${id}`);
  const order = await resp.json();
  renderDetail(order);
}

function fieldHtml(label, value) {
  const isNull = value === null || value === undefined || value === "";
  return `<div class="field">
    <label>${label}</label>
    <div class="val ${isNull ? "null" : ""}">${isNull ? "null" : escapeHtml(String(value))}</div>
  </div>`;
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function blockingReasonText(order) {
  if (order.status === "blocked") {
    if (order.block_reason === "account_unresolved") return "Buyer account could not be resolved with sufficient confidence.";
    if (order.block_reason === "duplicate_po") return `Duplicate PO: already exists as order #${order.block_detail?.existing_order_id}.`;
    return order.block_reason || "Blocked.";
  }
  if (order.status === "needs_review") {
    const labels = {
      total_variance: "computed line total does not match the stated total",
      escalated_lines: "one or more lines require reviewer resolution",
      infeasible_delivery_dates: "requested delivery date is not achievable for one or more lines",
    };
    const parts = (order.review_reasons || []).map((r) => labels[r] || r);
    return "Needs review: " + parts.join("; ");
  }
  return "";
}

function renderLine(order, line) {
  let candidatesHtml = "";
  if (line.status === "escalated" && line.escalation_candidates) {
    candidatesHtml = `<div class="candidates">` +
      line.escalation_candidates.map((c) =>
        `<button class="candidate-btn" data-line-id="${line.id}" data-sku="${c.sku_code}">
          ${c.sku_code} — confidence ${c.confidence.toFixed(2)}
        </button>`
      ).join("") + `</div>`;
  }

  const confidenceText = line.confidence !== null && line.confidence !== undefined ? line.confidence.toFixed(2) : "—";
  const qtyText = line.adjusted_qty && line.adjusted_qty !== line.requested_qty
    ? `${line.requested_qty} → <strong>${line.adjusted_qty}</strong> (MOQ)`
    : (line.requested_qty ?? "—");

  return `<tr>
    <td>${line.line_no}</td>
    <td>
      <div>${escapeHtml(line.raw_text || "")}</div>
    </td>
    <td>${line.matched_sku ? escapeHtml(line.matched_sku) : "—"}</td>
    <td><span class="badge ${line.status}">${line.status}</span></td>
    <td>${confidenceText}</td>
    <td>${qtyText}</td>
    <td>${line.unit_price !== null && line.unit_price !== undefined ? "$" + line.unit_price.toFixed(2) : "—"}</td>
    <td>${line.extended_price !== null && line.extended_price !== undefined ? "$" + line.extended_price.toFixed(2) : "—"}</td>
    <td>
      <div class="reasoning">${escapeHtml(line.reasoning || "")}</div>
      ${line.escalation_reason ? `<div class="reasoning">Missing attribute: <strong>${line.escalation_reason}</strong></div>` : ""}
      ${line.requested_delivery_feasible === false ? `<div class="reasoning">Earliest feasible date: <strong>${line.earliest_feasible_date}</strong></div>` : ""}
      ${candidatesHtml}
    </td>
  </tr>`;
}

function renderDetail(order) {
  const canCommit = order.status === "ready_to_commit" && !order.committed;
  const blockText = blockingReasonText(order);

  detail.innerHTML = `
    <div class="top-row">
      <h2>Order #${order.id} — ${order.po_number || "(no PO#)"}
        <span class="badge ${order.status}">${order.status.replace(/_/g, " ")}</span>
        ${order.committed ? '<span class="badge resolved">committed</span>' : ""}
      </h2>
      <div class="commit-area">
        ${blockText ? `<span class="block-reason ${order.status === "needs_review" ? "review" : ""}">${escapeHtml(blockText)}</span>` : ""}
        <button id="commit-btn" ${canCommit ? "" : "disabled"} title="${escapeHtml(blockText || "Ready to commit")}">
          ${order.committed ? "Committed" : "Commit Order"}
        </button>
        <button class="secondary" id="audit-btn">View Audit Trail</button>
      </div>
    </div>

    <section class="block">
      <h3>Header</h3>
      <div class="header-grid">
        ${fieldHtml("Buyer (printed)", order.buyer_name_printed)}
        ${fieldHtml("Resolved Account", order.account_id || order.block_detail?.resolved_account_id)}
        ${fieldHtml("Account Confidence", order.account_match_confidence !== null && order.account_match_confidence !== undefined ? order.account_match_confidence.toFixed(2) : null)}
        ${fieldHtml("Ship To", order.ship_to_printed)}
        ${fieldHtml("Requested Delivery Date", order.requested_delivery_date)}
        ${fieldHtml("Payment Terms", order.payment_terms)}
        ${fieldHtml("Stated Total", order.stated_total !== null && order.stated_total !== undefined ? `${order.currency || ""} ${order.stated_total}` : null)}
        ${fieldHtml("Computed Lines Total", order.computed_lines_total !== null && order.computed_lines_total !== undefined ? `${order.currency || ""} ${order.computed_lines_total}` : null)}
        ${fieldHtml("Total Variance", order.total_variance_pct !== null && order.total_variance_pct !== undefined ? `${(order.total_variance_pct * 100).toFixed(2)}% (${order.total_variance_amount})` : null)}
      </div>
    </section>

    <section class="block">
      <h3>Lines</h3>
      <table>
        <thead>
          <tr>
            <th>#</th><th>Raw Text</th><th>Matched SKU</th><th>Status</th><th>Conf.</th>
            <th>Qty</th><th>Unit $</th><th>Ext. $</th><th>Reasoning / Escalation</th>
          </tr>
        </thead>
        <tbody>
          ${order.lines.map((l) => renderLine(order, l)).join("")}
        </tbody>
      </table>
    </section>

    <section class="block" id="audit-section"></section>
  `;

  const commitBtn = document.getElementById("commit-btn");
  if (commitBtn) {
    commitBtn.addEventListener("click", () => commitOrder(order.id));
  }
  document.getElementById("audit-btn").addEventListener("click", () => loadAudit(order.id));

  document.querySelectorAll(".candidate-btn").forEach((btn) => {
    btn.addEventListener("click", () => resolveLine(order.id, btn.dataset.lineId, btn.dataset.sku));
  });
}

async function commitOrder(orderId) {
  const resp = await fetch(`/pos/${orderId}/commit`, { method: "POST" });
  const data = await resp.json();
  if (!resp.ok) {
    alert(`Cannot commit: ${data.detail?.reason || data.detail}`);
    return;
  }
  await selectOrder(orderId);
}

async function resolveLine(orderId, lineId, sku) {
  const resp = await fetch(`/pos/${orderId}/lines/${lineId}/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_sku: sku }),
  });
  const data = await resp.json();
  if (!resp.ok) {
    alert(`Cannot resolve line: ${data.detail}`);
    return;
  }
  renderDetail(data);
}

async function loadAudit(orderId) {
  const resp = await fetch(`/pos/${orderId}/audit`);
  const data = await resp.json();
  const section = document.getElementById("audit-section");
  section.innerHTML = `<h3>Audit Trail (${data.events.length} events)</h3>` +
    data.events.map((e) => `
      <details class="audit-event">
        <summary><span class="seq">#${e.seq}</span><span class="type">${e.event_type}</span><span>${e.created_at}</span></summary>
        <pre>${escapeHtml(JSON.stringify(e.payload, null, 2))}</pre>
      </details>
    `).join("");
}

loadOrders();
