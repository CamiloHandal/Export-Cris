let agentsList = [];
let currentAgent = null;
let activeTab = "combat";
let saveTimer = null;
let modalSaveHandler = null;

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function showToast(title, total, detailHtml) {
  const stack = $("toastStack");
  const el = document.createElement("div");
  el.className = "roll-toast";
  el.innerHTML = `
    <div class="roll-toast-title">${escapeHtml(title)}</div>
    <div class="roll-toast-total">${escapeHtml(String(total))}</div>
    <div class="roll-toast-detail">${detailHtml}</div>
  `;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 6000);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ==================== DICE ENGINE (Ordem Paranormal) ====================
function rollOPTest(label, attrValue, bonus = 0) {
  const n = Number(attrValue) || 0;
  let count = n;
  let takeLowest = false;
  if (n <= 0) {
    count = 2 + Math.abs(n);
    takeLowest = true;
  }
  const rolls = [];
  for (let i = 0; i < count; i++) {
    rolls.push(Math.floor(Math.random() * 20) + 1);
  }
  const chosen = takeLowest ? Math.min(...rolls) : Math.max(...rolls);
  const total = chosen + Number(bonus || 0);
  const diceHtml = rolls
    .map((r) => {
      if (r === 20) return `<span class="die-crit">${r}</span>`;
      if (r === 1) return `<span class="die-fail">${r}</span>`;
      return `${r}`;
    })
    .join(", ");
  const modeTxt = takeLowest ? "menor" : "maior";
  const bStr = bonus ? (bonus > 0 ? ` + ${bonus}` : ` - ${Math.abs(bonus)}`) : "";
  showToast(label, total, `${count}d20 (${modeTxt}): [${diceHtml}]${bStr}`);
}

function rollDamageExpr(label, expr) {
  const cleaned = String(expr || "").replace(/\s+/g, "");
  const tokens = cleaned.match(/[+-]?(\d*d\d+|\d+)/gi);
  if (!tokens) {
    showToast(label, expr || "—", "Expressão de dano descritiva");
    return;
  }
  let total = 0;
  const parts = [];
  for (const tok of tokens) {
    const sign = tok.startsWith("-") ? -1 : 1;
    const raw = tok.replace(/^[+-]/, "");
    if (/d/i.test(raw)) {
      const [cStr, sStr] = raw.toLowerCase().split("d");
      const count = Math.min(50, Math.max(1, parseInt(cStr || "1", 10)));
      const sides = Math.max(2, parseInt(sStr, 10));
      const rolls = [];
      let sub = 0;
      for (let i = 0; i < count; i++) {
        const r = Math.floor(Math.random() * sides) + 1;
        rolls.push(r);
        sub += r;
      }
      total += sign * sub;
      parts.push(`${sign < 0 ? "-" : ""}${count}d${sides}[${rolls.join(",")}]`);
    } else {
      const val = parseInt(raw, 10) || 0;
      total += sign * val;
      parts.push(`${sign < 0 ? "-" : "+"}${val}`);
    }
  }
  showToast(`Dano — ${label}`, total, parts.join(" "));
}

// ==================== AGENTS LIST ====================
async function loadAgentsList() {
  const data = await api("/api/agents");
  agentsList = data.agents || [];
  renderAgentsList();
}

function renderAgentsList() {
  const q = ($("searchInput").value || "").toLowerCase().trim();
  const filtered = agentsList.filter(
    (a) =>
      a.name.toLowerCase().includes(q) ||
      (a.classe || "").toLowerCase().includes(q) ||
      (a.origem || "").toLowerCase().includes(q)
  );
  $("agentsCount").textContent = `Agentes: ${filtered.length}`;
  const container = $("cardsContainer");
  if (!filtered.length) {
    container.innerHTML = `<p style="color:#9ca3af">Nenhum agente encontrado. Clique em <strong>+ Novo Agente</strong> ou em <strong>Importar Backup_CRIS</strong>.</p>`;
    return;
  }

  container.innerHTML = filtered
    .map((a) => {
      const pic = a.portrait
        ? `<img src="/api/portraits/${encodeURIComponent(a.portrait)}" alt="${escapeHtml(a.name)}">`
        : `<div class="no-pic">${escapeHtml((a.name || "?")[0].toUpperCase())}</div>`;
      return `
        <div class="agent-card">
          <div class="agent-card-top">
            ${pic}
            <div class="agent-meta">
              <div class="agent-name">${escapeHtml(a.name)}</div>
              <div class="agent-class">${escapeHtml(a.classe || "Agente")}</div>
              <div class="agent-date">${escapeHtml(a.created_at || "")}</div>
            </div>
          </div>
          <div class="agent-card-actions">
            <button class="btn-primary" onclick="openAgent('${a.id}')">Acessar Ficha</button>
            <button class="btn-secondary" title="Duplicar" onclick="duplicateAgent('${a.id}')">⧉</button>
            <button class="btn-danger" title="Deletar" onclick="deleteAgent('${a.id}', '${escapeHtml(a.name)}')">🗑</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function showAgentsView() {
  currentAgent = null;
  $("viewSheet").classList.add("hidden");
  $("viewAgents").classList.remove("hidden");
  $("saveIndicator").textContent = "";
  loadAgentsList();
}

async function openAgent(agentId) {
  currentAgent = await api(`/api/agents/${agentId}`);
  $("viewAgents").classList.add("hidden");
  $("viewSheet").classList.remove("hidden");
  renderSheet();
}

async function createNewAgent() {
  const name = prompt("Nome do novo agente:", "Novo Agente");
  if (!name) return;
  const created = await api("/api/agents", {
    method: "POST",
    body: JSON.stringify({ name: name.trim() }),
  });
  await openAgent(created.id);
}

async function duplicateAgent(agentId) {
  await api("/api/agents", {
    method: "POST",
    body: JSON.stringify({ duplicate_from: agentId }),
  });
  await loadAgentsList();
}

async function deleteAgent(agentId, name) {
  if (!confirm(`Tem certeza que deseja deletar "${name}"?`)) return;
  await api(`/api/agents/${agentId}`, { method: "DELETE" });
  await loadAgentsList();
}

async function importFromBackup() {
  const res = await api("/api/import-backup", { method: "POST", body: "{}" });
  agentsList = res.agents || [];
  renderAgentsList();
  showToast("Importação Backup_CRIS", `+${res.imported}`, `Total de ${agentsList.length} fichas disponíveis offline.`);
}

// ==================== AUTO-SAVE ====================
function scheduleSave() {
  if (!currentAgent) return;
  $("saveIndicator").textContent = "Salvando...";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try {
      await api(`/api/agents/${currentAgent.id}`, {
        method: "PUT",
        body: JSON.stringify(currentAgent),
      });
      $("saveIndicator").textContent = "Salvo ✓";
    } catch (e) {
      $("saveIndicator").textContent = "Erro ao salvar";
    }
  }, 350);
}

// ==================== SHEET RENDERING ====================
function renderSheet() {
  const a = currentAgent;
  if (!a) return;

  // Portrait
  $("sheetPortrait").src = a.portrait
    ? `/api/portraits/${encodeURIComponent(a.portrait)}?t=${Date.now()}`
    : "data:image/svg+xml;utf8," +
      encodeURIComponent(
        `<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100%" height="100%" fill="#1d1d2b"/><text x="50%" y="55%" dominant-baseline="middle" text-anchor="middle" fill="#8b5cf6" font-family="Segoe UI" font-size="38" font-weight="bold">${(
          a.header.personagem || "?"
        )[0].toUpperCase()}</text></svg>`
      );

  // Header
  $("inpPersonagem").value = a.header.personagem || "";
  $("inpJogador").value = a.header.jogador || "";
  $("inpOrigem").value = a.header.origem || "";
  $("inpClasse").value = a.header.classe || "";
  $("inpTrilha").value = a.header.trilha || "";

  // Modes
  $("chkUsePd").checked = !!a.mode.use_pd;
  $("chkUseNivel").checked = !!a.mode.use_nivel;
  applyModeVisibility();

  // Attributes
  $("attrAGI").value = a.attributes.AGI ?? 1;
  $("attrFOR").value = a.attributes.FOR ?? 1;
  $("attrINT").value = a.attributes.INT ?? 1;
  $("attrPRE").value = a.attributes.PRE ?? 1;
  $("attrVIG").value = a.attributes.VIG ?? 1;

  // Vitals & Defense
  const v = a.vitals;
  $("inpNivel").value = v.nivel ?? 1;
  $("inpNex").value = v.nex ?? 5;
  $("inpPeTurno").value = v.pe_turno ?? 1;
  $("inpDeslocamento").value = v.deslocamento || "9m / 6q";
  $("inpPvAtual").value = v.pv_atual ?? 20;
  $("inpPvMax").value = v.pv_max ?? 20;
  $("inpPdAtual").value = v.pd_atual ?? 14;
  $("inpPdMax").value = v.pd_max ?? 14;
  $("inpPeAtual").value = v.pe_atual ?? 2;
  $("inpPeMax").value = v.pe_max ?? 2;
  $("inpSanAtual").value = v.san_atual ?? 12;
  $("inpSanMax").value = v.san_max ?? 12;
  $("inpDefEquip").value = v.def_equip ?? 0;
  $("inpDefOutros").value = v.def_outros ?? 0;
  $("inpBloqueio").value = v.bloqueio ?? 0;
  $("inpEsquiva").value = v.esquiva ?? 0;
  $("inpProtecao").value = v.protecao || "";
  $("inpResistencias").value = v.resistencias || "";
  $("inpProficiencias").value = v.proficiencias || "";

  updateBarsAndDefense();
  renderSkills();
  renderActiveTab();
}

function applyModeVisibility() {
  const usePd = !!currentAgent.mode.use_pd;
  const useNivel = !!currentAgent.mode.use_nivel;
  $("blockPd").classList.toggle("hidden", !usePd);
  $("blockPe").classList.toggle("hidden", usePd);
  $("blockSan").classList.toggle("hidden", usePd);
  $("boxNivel").classList.toggle("hidden", !useNivel);
  $("lblPeTurno").textContent = usePd ? "PD / TURNO" : "PE / TURNO";
}

function updateBarsAndDefense() {
  const v = currentAgent.vitals;
  const pct = (cur, max) => `${Math.max(0, Math.min(100, max > 0 ? (cur / max) * 100 : 0))}%`;
  $("barPv").style.width = pct(v.pv_atual, v.pv_max);
  $("barPd").style.width = pct(v.pd_atual, v.pd_max);
  $("barPe").style.width = pct(v.pe_atual, v.pe_max);
  $("barSan").style.width = pct(v.san_atual, v.san_max);

  const agi = Number(currentAgent.attributes.AGI) || 0;
  $("defAgiVal").textContent = agi;
  $("defTotal").textContent = 10 + agi + (Number(v.def_equip) || 0) + (Number(v.def_outros) || 0);
}

// ==================== SKILLS ====================
const D20_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polygon points="12,2 21,7 21,17 12,22 3,17 3,7"/><polyline points="12,2 12,12 21,7"/><polyline points="12,12 3,7"/><line x1="12" y1="12" x2="12" y2="22"/></svg>`;

function renderSkills() {
  const tbody = $("skillsTbody");
  tbody.innerHTML = (currentAgent.skills || [])
    .map((sk, idx) => {
      const bonus = (Number(sk.training) || 0) + (Number(sk.other) || 0);
      const trainedCls = bonus > 0 ? "trained-row" : "";
      const attrOpts = ["AGI", "FOR", "INT", "PRE", "VIG"]
        .map((k) => `<option value="${k}" ${sk.attr === k ? "selected" : ""}>${k}</option>`)
        .join("");
      const trainOpts = [0, 5, 10, 15]
        .map((t) => `<option value="${t}" ${Number(sk.training) === t ? "selected" : ""}>${t}</option>`)
        .join("");
      return `
        <tr class="${trainedCls}">
          <td><button class="roll-d20-btn" title="Rolar ${escapeHtml(sk.name)}" onclick="rollSkill(${idx})">${D20_SVG}</button></td>
          <td>${escapeHtml(sk.name)}</td>
          <td style="text-align:center"><select class="sk-select" onchange="updateSkill(${idx}, 'attr', this.value)">${attrOpts}</select></td>
          <td class="sk-bonus-val">( ${bonus > 0 ? `+${bonus}` : bonus} )</td>
          <td style="text-align:center"><select class="sk-select" onchange="updateSkill(${idx}, 'training', Number(this.value))">${trainOpts}</select></td>
          <td style="text-align:center"><input type="number" class="sk-num" value="${sk.other ?? 0}" onchange="updateSkill(${idx}, 'other', Number(this.value))"></td>
        </tr>
      `;
    })
    .join("");
}

function updateSkill(idx, key, val) {
  currentAgent.skills[idx][key] = val;
  renderSkills();
  scheduleSave();
}

function rollSkill(idx) {
  const sk = currentAgent.skills[idx];
  const attrVal = Number(currentAgent.attributes[sk.attr]) || 0;
  const bonus = (Number(sk.training) || 0) + (Number(sk.other) || 0);
  rollOPTest(`${sk.name} (${sk.attr})`, attrVal, bonus);
}

// ==================== TABS ====================
function renderActiveTab() {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === activeTab);
  });

  const el = $("tabContent");
  if (activeTab === "combat") renderCombatTab(el);
  else if (activeTab === "abilities") renderAbilitiesTab(el);
  else if (activeTab === "rituals") renderRitualsTab(el);
  else if (activeTab === "inventory") renderInventoryTab(el);
  else if (activeTab === "description") renderDescriptionTab(el);
}

function renderCombatTab(el) {
  const list = currentAgent.combat || [];
  el.innerHTML = `
    <div class="tab-toolbar">
      <strong>Ataques (${list.length})</strong>
      <button class="btn-primary" onclick="openCombatModal(-1)">+ Novo Ataque</button>
    </div>
    ${list
      .map(
        (c, i) => `
      <div class="item-card">
        <div class="item-head" onclick="this.nextElementSibling.classList.toggle('hidden')">
          <span class="item-title">${escapeHtml(c.name)}</span>
          <div class="item-badges">
            ${c.damage ? `<span class="pill">${escapeHtml(c.damage)}</span>` : ""}
            ${c.crit ? `<span class="pill">Crit ${escapeHtml(c.crit)}</span>` : ""}
            <span class="pill">${escapeHtml(c.skill || "Luta")}</span>
          </div>
        </div>
        <div class="item-body hidden">
          <div><strong>Dano:</strong> ${escapeHtml(c.damage || "—")} (${escapeHtml(c.damage_type || "—")}) | <strong>Crítico:</strong> ${escapeHtml(c.crit || "20/x2")} | <strong>Alcance:</strong> ${escapeHtml(c.range || "—")} | <strong>Bônus:</strong> ${c.bonus || 0}</div>
          ${c.notes ? `<div style="margin-top:8px">${escapeHtml(c.notes)}</div>` : ""}
          <div class="item-actions">
            <button class="mini-btn roll" onclick="rollAttackTest(${i})">🎲 Rolar Ataque</button>
            ${c.damage ? `<button class="mini-btn roll" onclick="rollDamageExpr('${escapeHtml(c.name)}', '${escapeHtml(c.damage)}')">💥 Rolar Dano</button>` : ""}
            <button class="mini-btn" onclick="openCombatModal(${i})">Editar</button>
            <button class="mini-btn del" onclick="removeListItem('combat', ${i})">Remover</button>
          </div>
        </div>
      </div>`
      )
      .join("") || '<p style="color:#9ca3af">Nenhum ataque cadastrado.</p>'}
  `;
}

function rollAttackTest(idx) {
  const atk = currentAgent.combat[idx];
  const skName = (atk.skill || "Luta").toLowerCase();
  const sk = (currentAgent.skills || []).find((s) => s.name.replace(/[*+]/g, "").toLowerCase() === skName);
  const attrKey = sk ? sk.attr : "FOR";
  const attrVal = Number(currentAgent.attributes[attrKey]) || 0;
  const bonus = (sk ? (Number(sk.training) || 0) + (Number(sk.other) || 0) : 0) + (Number(atk.bonus) || 0);
  rollOPTest(`Ataque — ${atk.name} (${atk.skill || "Luta"})`, attrVal, bonus);
}

function renderAbilitiesTab(el) {
  const list = currentAgent.abilities || [];
  el.innerHTML = `
    <div class="tab-toolbar">
      <strong>Habilidades (${list.length})</strong>
      <button class="btn-primary" onclick="openAbilityModal(-1)">+ Nova Habilidade</button>
    </div>
    ${list
      .map(
        (h, i) => `
      <div class="item-card">
        <div class="item-head" onclick="this.nextElementSibling.classList.toggle('hidden')">
          <span class="item-title">${escapeHtml(h.name)}</span>
          <span class="pill">Ver mais</span>
        </div>
        <div class="item-body hidden">
          <div>${escapeHtml(h.description || "(sem descrição)")}</div>
          <div class="item-actions">
            <button class="mini-btn" onclick="openAbilityModal(${i})">Editar</button>
            <button class="mini-btn del" onclick="removeListItem('abilities', ${i})">Remover</button>
          </div>
        </div>
      </div>`
      )
      .join("") || '<p style="color:#9ca3af">Nenhuma habilidade cadastrada.</p>'}
  `;
}

function renderRitualsTab(el) {
  const list = currentAgent.rituals || [];
  el.innerHTML = `
    <div class="tab-toolbar">
      <strong>Rituais (${list.length})</strong>
      <button class="btn-primary" onclick="openRitualModal(-1)">+ Novo Ritual</button>
    </div>
    ${list
      .map((r, i) => {
        const elCls = r.element ? `el-${r.element.toLowerCase()}` : "";
        return `
      <div class="item-card ${elCls}">
        <div class="item-head" onclick="this.nextElementSibling.classList.toggle('hidden')">
          <span class="item-title">${escapeHtml(r.name)}</span>
          <div class="item-badges">
            ${r.element ? `<span class="pill">${escapeHtml(r.element)}</span>` : ""}
            ${r.circle ? `<span class="pill">${escapeHtml(r.circle)}º Círculo</span>` : ""}
          </div>
        </div>
        <div class="item-body hidden">
          <div>${escapeHtml(r.description || "(sem descrição)")}</div>
          <div class="item-actions">
            <button class="mini-btn" onclick="openRitualModal(${i})">Editar</button>
            <button class="mini-btn del" onclick="removeListItem('rituals', ${i})">Remover</button>
          </div>
        </div>
      </div>`;
      })
      .join("") || '<p style="color:#9ca3af">Nenhum ritual cadastrado.</p>'}
  `;
}

function renderInventoryTab(el) {
  const list = currentAgent.inventory || [];
  const totalSpaces = list.reduce((acc, it) => acc + (Number(it.spaces) || 0), 0);
  el.innerHTML = `
    <div class="tab-toolbar">
      <strong>Inventário (${list.length} itens • ${totalSpaces} espaços)</strong>
      <button class="btn-primary" onclick="openInventoryModal(-1)">+ Novo Item</button>
    </div>
    ${list
      .map(
        (it, i) => `
      <div class="item-card">
        <div class="item-head" onclick="this.nextElementSibling.classList.toggle('hidden')">
          <span class="item-title">${escapeHtml(it.name)}</span>
          <div class="item-badges">
            <span class="pill">Cat. ${escapeHtml(it.category ?? "0")}</span>
            <span class="pill">${escapeHtml(it.spaces ?? 1)} esp.</span>
          </div>
        </div>
        <div class="item-body hidden">
          <div>${escapeHtml(it.description || "(sem descrição)")}</div>
          <div class="item-actions">
            <button class="mini-btn" onclick="openInventoryModal(${i})">Editar</button>
            <button class="mini-btn del" onclick="removeListItem('inventory', ${i})">Remover</button>
          </div>
        </div>
      </div>`
      )
      .join("") || '<p style="color:#9ca3af">Inventário vazio.</p>'}
  `;
}

function renderDescriptionTab(el) {
  const d = currentAgent.description || {};
  const fields = [
    ["anotacoes", "ANOTAÇÕES"],
    ["aparencia", "APARÊNCIA"],
    ["personalidade", "PERSONALIDADE"],
    ["historico", "HISTÓRICO"],
    ["objetivo", "OBJETIVO"],
  ];
  el.innerHTML = fields
    .map(
      ([key, label]) => `
      <div class="desc-group">
        <label>${label}</label>
        <textarea data-desc="${key}">${escapeHtml(d[key] || "")}</textarea>
      </div>`
    )
    .join("");
  el.querySelectorAll("textarea[data-desc]").forEach((ta) => {
    ta.addEventListener("input", () => {
      currentAgent.description[ta.dataset.desc] = ta.value;
      scheduleSave();
    });
  });
}

function removeListItem(listKey, idx) {
  if (!confirm("Remover este item?")) return;
  currentAgent[listKey].splice(idx, 1);
  renderActiveTab();
  scheduleSave();
}

// ==================== MODALS ====================
function openModal(title, bodyHtml, onSave) {
  $("modalTitle").textContent = title;
  $("modalBody").innerHTML = bodyHtml;
  modalSaveHandler = onSave;
  $("modalBackdrop").classList.remove("hidden");
}

function closeModal() {
  $("modalBackdrop").classList.add("hidden");
  modalSaveHandler = null;
}

function openCombatModal(idx) {
  const item = idx >= 0 ? currentAgent.combat[idx] : { name: "", damage: "1d8", crit: "20/x2", bonus: 0, damage_type: "Impacto", range: "Curto", skill: "Luta", notes: "" };
  openModal(
    idx >= 0 ? "Editar Ataque" : "Novo Ataque",
    `
      <div class="modal-field"><label>Nome</label><input id="mName" value="${escapeHtml(item.name)}"></div>
      <div class="modal-row">
        <div class="modal-field"><label>Dano</label><input id="mDamage" value="${escapeHtml(item.damage)}"></div>
        <div class="modal-field"><label>Crítico</label><input id="mCrit" value="${escapeHtml(item.crit)}"></div>
      </div>
      <div class="modal-row">
        <div class="modal-field"><label>Perícia</label>
          <select id="mSkill">
            ${["Luta", "Pontaria", "Ocultismo", "Artes"].map((s) => `<option ${item.skill === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="modal-field"><label>Ataque Bônus</label><input type="number" id="mBonus" value="${item.bonus || 0}"></div>
      </div>
      <div class="modal-row">
        <div class="modal-field"><label>Tipo de Dano</label><input id="mType" value="${escapeHtml(item.damage_type)}"></div>
        <div class="modal-field"><label>Alcance</label><input id="mRange" value="${escapeHtml(item.range)}"></div>
      </div>
      <div class="modal-field"><label>Descrição / Efeitos especiais</label><textarea id="mNotes" rows="4">${escapeHtml(item.notes)}</textarea></div>
    `,
    () => {
      const updated = {
        name: $("mName").value.trim() || "Ataque",
        damage: $("mDamage").value.trim(),
        crit: $("mCrit").value.trim(),
        skill: $("mSkill").value,
        bonus: Number($("mBonus").value) || 0,
        damage_type: $("mType").value.trim(),
        range: $("mRange").value.trim(),
        notes: $("mNotes").value.trim(),
      };
      if (idx >= 0) currentAgent.combat[idx] = updated;
      else currentAgent.combat.push(updated);
      renderActiveTab();
      scheduleSave();
    }
  );
}

function openAbilityModal(idx) {
  const item = idx >= 0 ? currentAgent.abilities[idx] : { name: "", description: "" };
  openModal(
    idx >= 0 ? "Editar Habilidade" : "Nova Habilidade",
    `
      <div class="modal-field"><label>Nome</label><input id="mName" value="${escapeHtml(item.name)}"></div>
      <div class="modal-field"><label>Descrição</label><textarea id="mDesc" rows="6">${escapeHtml(item.description)}</textarea></div>
    `,
    () => {
      const updated = { name: $("mName").value.trim() || "Habilidade", description: $("mDesc").value.trim() };
      if (idx >= 0) currentAgent.abilities[idx] = updated;
      else currentAgent.abilities.push(updated);
      renderActiveTab();
      scheduleSave();
    }
  );
}

function openRitualModal(idx) {
  const item = idx >= 0 ? currentAgent.rituals[idx] : { name: "", element: "Morte", circle: "1", cost: "1", description: "" };
  openModal(
    idx >= 0 ? "Editar Ritual" : "Novo Ritual",
    `
      <div class="modal-field"><label>Nome</label><input id="mName" value="${escapeHtml(item.name)}"></div>
      <div class="modal-row">
        <div class="modal-field"><label>Elemento</label>
          <select id="mEl">
            ${["", "Sangue", "Morte", "Energia", "Conhecimento", "Medo"].map((e) => `<option value="${e}" ${item.element === e ? "selected" : ""}>${e || "—"}</option>`).join("")}
          </select>
        </div>
        <div class="modal-field"><label>Círculo</label><input id="mCircle" value="${escapeHtml(item.circle)}"></div>
      </div>
      <div class="modal-field"><label>Descrição</label><textarea id="mDesc" rows="6">${escapeHtml(item.description)}</textarea></div>
    `,
    () => {
      const updated = {
        name: $("mName").value.trim() || "Ritual",
        element: $("mEl").value,
        circle: $("mCircle").value.trim() || "1",
        cost: item.cost || "1",
        description: $("mDesc").value.trim(),
      };
      if (idx >= 0) currentAgent.rituals[idx] = updated;
      else currentAgent.rituals.push(updated);
      renderActiveTab();
      scheduleSave();
    }
  );
}

function openInventoryModal(idx) {
  const item = idx >= 0 ? currentAgent.inventory[idx] : { name: "", category: "0", spaces: 1, description: "" };
  openModal(
    idx >= 0 ? "Editar Item" : "Novo Item",
    `
      <div class="modal-field"><label>Nome</label><input id="mName" value="${escapeHtml(item.name)}"></div>
      <div class="modal-row">
        <div class="modal-field"><label>Categoria</label><input id="mCat" value="${escapeHtml(item.category)}"></div>
        <div class="modal-field"><label>Espaços</label><input type="number" id="mSpaces" value="${item.spaces ?? 1}"></div>
      </div>
      <div class="modal-field"><label>Descrição</label><textarea id="mDesc" rows="5">${escapeHtml(item.description)}</textarea></div>
    `,
    () => {
      const updated = {
        name: $("mName").value.trim() || "Item",
        category: $("mCat").value.trim() || "0",
        spaces: Number($("mSpaces").value) || 0,
        description: $("mDesc").value.trim(),
      };
      if (idx >= 0) currentAgent.inventory[idx] = updated;
      else currentAgent.inventory.push(updated);
      renderActiveTab();
      scheduleSave();
    }
  );
}

// ==================== WIRE UP EVENTS ====================
function bindEvents() {
  $("btnHome").addEventListener("click", showAgentsView);
  $("navAgents").addEventListener("click", showAgentsView);
  $("btnBackAgents").addEventListener("click", showAgentsView);
  $("btnNewAgent").addEventListener("click", createNewAgent);
  $("btnImportBackup").addEventListener("click", importFromBackup);
  $("searchInput").addEventListener("input", renderAgentsList);

  $("btnCloseModal").addEventListener("click", closeModal);
  $("btnCancelModal").addEventListener("click", closeModal);
  $("btnSaveModal").addEventListener("click", () => {
    if (modalSaveHandler) modalSaveHandler();
    closeModal();
  });

  // Portrait upload
  $("portraitBox").addEventListener("click", () => $("portraitInput").click());
  $("portraitInput").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file || !currentAgent) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const res = await api(`/api/agents/${currentAgent.id}/portrait`, {
        method: "POST",
        body: JSON.stringify({ data_uri: reader.result }),
      });
      currentAgent.portrait = res.portrait;
      renderSheet();
    };
    reader.readAsDataURL(file);
  });

  // Download single sheet JSON
  $("btnDownloadSheetJson").addEventListener("click", () => {
    if (!currentAgent) return;
    const blob = new Blob([JSON.stringify(currentAgent, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${(currentAgent.header.personagem || "agente").replace(/[<>:"/\\|?*]/g, "_")}_cris_offline.json`;
    a.click();
  });

  // Header bindings
  const bindHeader = (id, key) => {
    $(id).addEventListener("input", () => {
      currentAgent.header[key] = $(id).value;
      scheduleSave();
    });
  };
  bindHeader("inpPersonagem", "personagem");
  bindHeader("inpJogador", "jogador");
  bindHeader("inpOrigem", "origem");
  bindHeader("inpClasse", "classe");
  bindHeader("inpTrilha", "trilha");

  // Mode checkboxes
  $("chkUsePd").addEventListener("change", () => {
    currentAgent.mode.use_pd = $("chkUsePd").checked;
    applyModeVisibility();
    scheduleSave();
  });
  $("chkUseNivel").addEventListener("change", () => {
    currentAgent.mode.use_nivel = $("chkUseNivel").checked;
    applyModeVisibility();
    scheduleSave();
  });

  // Attributes
  ["AGI", "FOR", "INT", "PRE", "VIG"].forEach((k) => {
    $(`attr${k}`).addEventListener("input", () => {
      currentAgent.attributes[k] = Number($(`attr${k}`).value) || 0;
      updateBarsAndDefense();
      scheduleSave();
    });
  });
  document.querySelectorAll(".attr-roll-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.attr;
      rollOPTest(`Teste de ${k}`, currentAgent.attributes[k], 0);
    });
  });

  // Vitals
  const bindVitalNum = (id, key) => {
    $(id).addEventListener("input", () => {
      currentAgent.vitals[key] = Number($(id).value) || 0;
      updateBarsAndDefense();
      scheduleSave();
    });
  };
  bindVitalNum("inpNivel", "nivel");
  bindVitalNum("inpNex", "nex");
  bindVitalNum("inpPeTurno", "pe_turno");
  bindVitalNum("inpPvAtual", "pv_atual");
  bindVitalNum("inpPvMax", "pv_max");
  bindVitalNum("inpPdAtual", "pd_atual");
  bindVitalNum("inpPdMax", "pd_max");
  bindVitalNum("inpPeAtual", "pe_atual");
  bindVitalNum("inpPeMax", "pe_max");
  bindVitalNum("inpSanAtual", "san_atual");
  bindVitalNum("inpSanMax", "san_max");
  bindVitalNum("inpDefEquip", "def_equip");
  bindVitalNum("inpDefOutros", "def_outros");
  bindVitalNum("inpBloqueio", "bloqueio");
  bindVitalNum("inpEsquiva", "esquiva");

  const bindVitalText = (id, key) => {
    $(id).addEventListener("input", () => {
      currentAgent.vitals[key] = $(id).value;
      scheduleSave();
    });
  };
  bindVitalText("inpDeslocamento", "deslocamento");
  bindVitalText("inpProtecao", "protecao");
  bindVitalText("inpResistencias", "resistencias");
  bindVitalText("inpProficiencias", "proficiencias");

  document.querySelectorAll(".bar-arrow").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = `${btn.dataset.vital}_atual`;
      const delta = Number(btn.dataset.delta) || 0;
      currentAgent.vitals[key] = Math.max(0, (Number(currentAgent.vitals[key]) || 0) + delta);
      const idMap = { pv_atual: "inpPvAtual", pd_atual: "inpPdAtual", pe_atual: "inpPeAtual", san_atual: "inpSanAtual" };
      $(idMap[key]).value = currentAgent.vitals[key];
      updateBarsAndDefense();
      scheduleSave();
    });
  });

  // Tab buttons
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      renderActiveTab();
    });
  });
}

bindEvents();
loadAgentsList();
