"use strict";

const tenantInput = document.querySelector("#tenant");
const tenantSelect = document.querySelector("#tenant-select");
const tenantLabel = document.querySelector("#tenant-label");
const tenantHint = document.querySelector("#tenant-hint");
const roleInput = document.querySelector("#role");
const pdfInput = document.querySelector("#pdf");
const pdfDropZone = document.querySelector("#pdf-drop-zone");
const fileName = document.querySelector("#file-name");
const uploadForm = document.querySelector("#upload-form");
const queryForm = document.querySelector("#query-form");
const questionInput = document.querySelector("#question");
const messages = document.querySelector("#messages");
const chatContext = document.querySelector("#chat-context");
const uploadStatus = document.querySelector("#upload-status");
const queryStatus = document.querySelector("#query-status");
const storageStatus = document.querySelector("#storage-status");
const clearButton = document.querySelector("#clear-history");
const themeToggle = document.querySelector("#theme-toggle");
const chatTab = document.querySelector("#chat-tab");
const documentsTab = document.querySelector("#documents-tab");
const guideTab = document.querySelector("#guide-tab");
const chatView = document.querySelector("#chat-view");
const documentsView = document.querySelector("#documents-view");
const guideView = document.querySelector("#guide-view");
const guideFrame = document.querySelector("#guide-frame");
const activeViewLabel = document.querySelector("#active-view-label");
const vectorDbLink = document.querySelector("#vector-db-link");
const technologyStack = document.querySelector("#technology-stack");
const environmentName = document.querySelector("#environment-name");
const environmentDetail = document.querySelector("#environment-detail");
const documentsContext = document.querySelector("#documents-context");
const documentsStatus = document.querySelector("#documents-status");
const documentsList = document.querySelector("#documents-list");
const refreshDocumentsButton = document.querySelector("#refresh-documents");
const clearDocumentsButton = document.querySelector("#clear-documents");
const controls = [
  tenantInput, tenantSelect, roleInput, pdfInput, questionInput,
  document.querySelector("#upload-button"), document.querySelector("#send-button"), clearButton,
  chatTab, documentsTab, guideTab, refreshDocumentsButton, clearDocumentsButton,
];

const WORKSPACE_KEY = "rag-workspace-v1";
const THEME_KEY = "rag-theme-v1";
const histories = new Map();
const blockedHistoryKeys = new Set();
let loadedTenant = null;
let loadedDocumentCount = 0;
let publicTenantOptions = [];

function showStatus(element, text, isError = false) {
  element.textContent = text;
  element.classList.toggle("error", isError);
}

function storageError(error) {
  console.error("No se pudo acceder al historial local:", error);
  storageStatus.textContent = "No se pudo acceder al almacenamiento local. Los cambios podrían perderse al cerrar o recargar.";
}

function applyTheme(theme) {
  const isDark = theme === "dark";
  const nextTheme = isDark ? "dark" : "light";
  const label = isDark ? "Cambiar a modo claro" : "Cambiar a modo oscuro";
  document.documentElement.dataset.theme = nextTheme;
  themeToggle.textContent = isDark ? "☀" : "☾";
  themeToggle.setAttribute("aria-label", label);
  themeToggle.setAttribute("aria-pressed", String(isDark));
  themeToggle.title = label;
  const guideUrl = `/guia?theme=${nextTheme}`;
  if (guideFrame.getAttribute("src") !== guideUrl) guideFrame.setAttribute("src", guideUrl);
}

function restoreTheme() {
  let theme = "light";
  try {
    const savedTheme = localStorage.getItem(THEME_KEY);
    if (savedTheme === "light" || savedTheme === "dark") theme = savedTheme;
  } catch (error) {
    storageError(error);
  }
  applyTheme(theme);
}

function currentContext() {
  const tenantControl = tenantSelect.hidden ? tenantInput : tenantSelect;
  return { tenant: tenantControl.value.trim(), role: roleInput.value };
}

function validTenant(tenant) {
  return /^[A-Za-z0-9_-]+$/.test(tenant);
}

function requireContext(status) {
  const context = currentContext();
  if (!validTenant(context.tenant)) {
    showStatus(status, "Indica una empresa usando letras sin acentos, números, guiones o guiones bajos.", true);
    (tenantSelect.hidden ? tenantInput : tenantSelect).focus();
    return null;
  }
  return context;
}

function historyKey(context) {
  return `rag-history-v1:${JSON.stringify([context.tenant, context.role])}`;
}

function validTurn(turn) {
  return turn && typeof turn.question === "string" && typeof turn.answer === "string"
    && Array.isArray(turn.sources) && turn.sources.every((source) => typeof source === "string")
    && typeof turn.cached === "boolean";
}

function getHistory(context) {
  const key = historyKey(context);
  if (!histories.has(key)) {
    try {
      const saved = localStorage.getItem(key);
      const turns = saved === null ? [] : JSON.parse(saved);
      if (!Array.isArray(turns) || !turns.every(validTurn)) {
        throw new Error("El historial guardado tiene un formato inválido.");
      }
      histories.set(key, turns);
    } catch (error) {
      blockedHistoryKeys.add(key);
      histories.set(key, []);
      storageError(error);
    }
  }
  return histories.get(key);
}

function saveHistory(context) {
  const key = historyKey(context);
  if (blockedHistoryKeys.has(key)) return;
  try {
    localStorage.setItem(key, JSON.stringify(histories.get(key)));
  } catch (error) {
    storageError(error);
  }
}

function saveWorkspace() {
  try {
    localStorage.setItem(WORKSPACE_KEY, JSON.stringify(currentContext()));
  } catch (error) {
    storageError(error);
  }
}

function restoreWorkspace() {
  try {
    const saved = localStorage.getItem(WORKSPACE_KEY);
    if (saved === null) return;
    const workspace = JSON.parse(saved);
    if (!workspace || typeof workspace.tenant !== "string"
        || !["user", "admin"].includes(workspace.role)) {
      throw new Error("El espacio guardado tiene un formato inválido.");
    }
    const tenantControl = tenantSelect.hidden ? tenantInput : tenantSelect;
    tenantControl.value = publicTenantOptions.length && !publicTenantOptions.includes(workspace.tenant)
      ? publicTenantOptions[0]
      : workspace.tenant;
    roleInput.value = workspace.role;
  } catch (error) {
    storageError(error);
  }
}

function addMessage(role, text, metadata = "") {
  const message = document.createElement("article");
  message.className = `message ${role}`;
  const label = document.createElement("span");
  label.className = "message-label";
  label.textContent = role === "user" ? "TÚ" : "ASISTENTE";
  const body = document.createElement("div");
  body.className = "message-body";
  body.textContent = text;
  message.append(label, body);
  if (metadata) {
    const meta = document.createElement("p");
    meta.className = "message-meta";
    meta.textContent = metadata;
    message.append(meta);
  }
  messages.append(message);
}

function renderHistory() {
  const context = currentContext();
  const hasTenant = validTenant(context.tenant);
  chatContext.textContent = hasTenant
    ? `${context.tenant} · ${context.role === "admin" ? "Administrador" : "Usuario"}`
    : "Selecciona una empresa para empezar";
  messages.replaceChildren();

  const turns = hasTenant ? getHistory(context) : [];
  if (turns.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const icon = document.createElement("span");
    icon.className = "empty-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "✦";
    const heading = document.createElement("h3");
    heading.textContent = "Tu conversación empieza aquí";
    const description = document.createElement("p");
    description.textContent = "Indica una empresa, sube un PDF y haz una pregunta sobre su contenido.";
    empty.append(icon, heading, description);
    messages.append(empty);
    return;
  }

  for (const turn of turns) {
    addMessage("user", turn.question);
    const sources = turn.sources.length ? `Fuentes: ${turn.sources.join(", ")}` : "Sin fuentes";
    addMessage("assistant", turn.answer, `${sources} · ${turn.cached ? "Respuesta en caché" : "Respuesta nueva"}`);
  }
  messages.scrollTop = messages.scrollHeight;
}

function setBusy(busy) {
  for (const control of controls) control.disabled = busy;
  for (const button of documentsList.querySelectorAll("button")) button.disabled = busy;
  clearDocumentsButton.disabled = busy || loadedTenant !== currentContext().tenant || loadedDocumentCount === 0;
}

async function requestJSON(url, options) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch (error) {
    throw new Error(`El servidor devolvió una respuesta inválida (HTTP ${response.status}).`, { cause: error });
  }
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `Error del servidor (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  return data;
}

function resetDocuments(message = "Selecciona una empresa y pulsa Actualizar.") {
  loadedTenant = null;
  loadedDocumentCount = 0;
  documentsList.replaceChildren();
  documentsContext.textContent = "Selecciona una empresa para ver sus documentos.";
  showStatus(documentsStatus, message);
  clearDocumentsButton.disabled = true;
}

function renderDocuments(documents) {
  documentsList.replaceChildren();
  if (documents.length === 0) {
    const empty = document.createElement("p");
    empty.className = "documents-empty";
    empty.textContent = "No hay documentos guardados para esta empresa.";
    documentsList.append(empty);
    return;
  }
  for (const item of documents) {
    const card = document.createElement("article");
    card.className = "document-item";
    const header = document.createElement("div");
    header.className = "document-item-header";
    const description = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = item.filename;
    const count = document.createElement("p");
    count.className = "document-count";
    count.textContent = `${item.chunks.length} fragmentos guardados`;
    description.append(title, count);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "danger-button";
    remove.textContent = "Borrar documento";
    remove.setAttribute("aria-label", `Borrar ${item.filename}`);
    remove.addEventListener("click", () => deleteStoredDocuments(item.filename));
    header.append(description, remove);

    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Ver fragmentos";
    details.append(summary);
    const note = document.createElement("p");
    note.className = "document-count";
    note.textContent = "El orden original no está guardado y puede ser diferente.";
    details.append(note);
    item.chunks.forEach((chunk, index) => {
      const fragment = document.createElement("div");
      fragment.className = "fragment";
      const heading = document.createElement("strong");
      heading.textContent = `FRAGMENTO ${index + 1}`;
      const content = document.createElement("p");
      content.textContent = chunk.text;
      const metadata = document.createElement("small");
      metadata.className = "fragment-meta";
      metadata.textContent = `ID: ${chunk.id} · Empresa: ${chunk.tenant_id} · Archivo: ${chunk.filename} · Vector: ${chunk.vector_size} dimensiones`;
      fragment.append(heading, content, metadata);
      details.append(fragment);
    });
    card.append(header, details);
    documentsList.append(card);
  }
}

async function fetchDocuments(context) {
  const result = await requestJSON("/documents", {
    headers: { "X-Tenant-ID": context.tenant },
  });
  if (result.tenant_id !== context.tenant || !Array.isArray(result.documents)
      || !result.documents.every((item) => item && typeof item.filename === "string"
        && Array.isArray(item.chunks) && item.chunks.every((chunk) => chunk
          && typeof chunk.id === "string" && typeof chunk.text === "string"
          && chunk.tenant_id === context.tenant && chunk.filename === item.filename
          && Number.isInteger(chunk.vector_size) && chunk.vector_size > 0))) {
    throw new Error("El servidor no devolvió una lista de documentos válida.");
  }
  loadedTenant = context.tenant;
  loadedDocumentCount = result.documents.length;
  documentsContext.textContent = `Empresa: ${context.tenant}`;
  renderDocuments(result.documents);
  showStatus(documentsStatus, "");
}

async function loadDocuments() {
  const context = requireContext(documentsStatus);
  if (!context) return;
  saveWorkspace();
  setBusy(true);
  showStatus(documentsStatus, "Consultando documentos...");
  try {
    await fetchDocuments(context);
  } catch (error) {
    resetDocuments("");
    showStatus(documentsStatus, `No se pudieron consultar los documentos: ${error.message}`, true);
  } finally {
    setBusy(false);
  }
}

async function deleteStoredDocuments(filename = null) {
  const context = requireContext(documentsStatus);
  if (!context || loadedTenant !== context.tenant) return;
  const action = filename === null
    ? `todos los documentos de ${context.tenant}`
    : `todos los fragmentos de «${filename}» de ${context.tenant}, incluidas las subidas repetidas`;
  if (!window.confirm(`Se borrarán ${action} de la base vectorial. Esta acción no se puede deshacer. ¿Continuar?`)) return;

  setBusy(true);
  showStatus(documentsStatus, "Borrando documentos...");
  try {
    const options = { method: "DELETE", headers: { "X-Tenant-ID": context.tenant } };
    if (filename !== null) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify({ filename });
    }
    const result = await requestJSON(filename === null ? "/documents" : "/documents/file", options);
    if (result.status !== "ok" || result.tenant_id !== context.tenant
        || (filename !== null && result.filename !== filename)) {
      throw new Error("El servidor no confirmó los datos del borrado.");
    }
  } catch (error) {
    resetDocuments("");
    showStatus(documentsStatus, `No se pudo confirmar el borrado. Actualiza la lista: ${error.message}`, true);
    setBusy(false);
    return;
  }

  try {
    await fetchDocuments(context);
    showStatus(documentsStatus, filename === null ? "Documentos de la empresa borrados." : "Documento borrado.");
  } catch (error) {
    resetDocuments("");
    showStatus(documentsStatus, `Se completó el borrado, pero no se pudo actualizar la lista: ${error.message}`, true);
  } finally {
    setBusy(false);
  }
}

const viewTabs = [
  { tab: chatTab, view: chatView, label: "Conversación" },
  { tab: documentsTab, view: documentsView, label: "Documentos en Qdrant" },
  { tab: guideTab, view: guideView, label: "Guía paso a paso" },
];

function configureVectorDatabase(provider) {
  const name = provider === "weaviate" ? "Weaviate" : "Qdrant";
  documentsTab.textContent = `Documentos en ${name}`;
  viewTabs[1].label = `Documentos en ${name}`;
  technologyStack.textContent = `FastAPI · ${name} · Redis · Gemini · LangGraph`;
  vectorDbLink.hidden = provider === "weaviate";
  environmentName.textContent = provider === "weaviate" ? "Demo en la nube" : "Entorno local";
  environmentDetail.textContent = `Base vectorial: ${name}`;
}

function activateView(selectedView) {
  for (const { tab, view, label } of viewTabs) {
    const active = view === selectedView;
    view.hidden = !active;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-pressed", String(active));
    if (active) activeViewLabel.textContent = label;
  }
}

chatTab.addEventListener("click", () => activateView(chatView));
documentsTab.addEventListener("click", () => {
  activateView(documentsView);
  loadDocuments();
});
guideTab.addEventListener("click", () => activateView(guideView));
refreshDocumentsButton.addEventListener("click", loadDocuments);
clearDocumentsButton.addEventListener("click", () => deleteStoredDocuments());
function handleTenantInput() {
  renderHistory();
  resetDocuments();
}

function handleTenantChange() {
  saveWorkspace();
  if (!documentsView.hidden && validTenant(currentContext().tenant)) loadDocuments();
}

tenantInput.addEventListener("input", handleTenantInput);
tenantInput.addEventListener("change", handleTenantChange);
tenantSelect.addEventListener("change", () => {
  handleTenantInput();
  handleTenantChange();
});
roleInput.addEventListener("change", () => {
  saveWorkspace();
  renderHistory();
});
function updateSelectedFile() {
  const file = pdfInput.files[0];
  if (file && !file.name.toLowerCase().endsWith(".pdf")) {
    pdfInput.value = "";
    fileName.textContent = "Ningún archivo seleccionado";
    showStatus(uploadStatus, "Selecciona un archivo con extensión .pdf.", true);
    return;
  }
  fileName.textContent = pdfInput.files[0]?.name || "Ningún archivo seleccionado";
  showStatus(uploadStatus, "");
}

pdfInput.addEventListener("change", updateSelectedFile);

for (const eventName of ["dragover", "drop"]) {
  window.addEventListener(eventName, (event) => {
    if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
  });
}

pdfDropZone.addEventListener("dragover", (event) => {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = pdfInput.disabled ? "none" : "copy";
  if (!pdfInput.disabled) pdfDropZone.classList.add("dragging");
});

pdfDropZone.addEventListener("dragleave", (event) => {
  if (!pdfDropZone.contains(event.relatedTarget)) pdfDropZone.classList.remove("dragging");
});

pdfDropZone.addEventListener("drop", (event) => {
  event.preventDefault();
  pdfDropZone.classList.remove("dragging");
  if (pdfInput.disabled) return;
  if (event.dataTransfer.files.length !== 1) {
    pdfInput.value = "";
    fileName.textContent = "Ningún archivo seleccionado";
    showStatus(uploadStatus, "Arrastra un solo archivo PDF a la vez.", true);
    return;
  }
  pdfInput.files = event.dataTransfer.files;
  updateSelectedFile();
});

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const context = requireContext(uploadStatus);
  if (!context) return;
  const file = pdfInput.files[0];
  if (!file) {
    showStatus(uploadStatus, "Selecciona un archivo PDF.", true);
    return;
  }
  saveWorkspace();
  const body = new FormData();
  const pdf = file.type === "application/pdf"
    ? file
    : new File([file], file.name, { type: "application/pdf" });
  body.append("file", pdf);
  setBusy(true);
  showStatus(uploadStatus, `Subiendo ${file.name} para ${context.tenant}...`);
  try {
    const result = await requestJSON("/ingest", {
      method: "POST",
      headers: { "X-Tenant-ID": context.tenant },
      body,
    });
    if (typeof result.filename !== "string" || typeof result.chunks !== "number") {
      throw new Error("El servidor no confirmó correctamente la subida.");
    }
    showStatus(uploadStatus, `${result.filename} se guardó para ${context.tenant}: ${result.chunks} fragmentos.`);
    pdfInput.value = "";
    fileName.textContent = "Ningún archivo seleccionado";
    resetDocuments("Documento subido. Pulsa Actualizar para ver la lista.");
    if (!documentsView.hidden) {
      try {
        await fetchDocuments(context);
      } catch (error) {
        showStatus(documentsStatus, `Documento subido, pero no se pudo actualizar la lista: ${error.message}`, true);
      }
    }
  } catch (error) {
    showStatus(uploadStatus, `No se pudo subir el PDF: ${error.message}`, true);
  } finally {
    setBusy(false);
  }
});

queryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const context = requireContext(queryStatus);
  if (!context) return;
  const question = questionInput.value.trim();
  if (!question) {
    showStatus(queryStatus, "Escribe una pregunta.", true);
    questionInput.focus();
    return;
  }
  saveWorkspace();
  setBusy(true);
  showStatus(queryStatus, "Buscando una respuesta...");
  try {
    const result = await requestJSON("/query", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant-ID": context.tenant,
        "X-User-Role": context.role,
      },
      body: JSON.stringify({ question }),
    });
    if (typeof result.answer !== "string" || !Array.isArray(result.sources)
        || !result.sources.every((source) => typeof source === "string")
        || typeof result.cached !== "boolean") {
      throw new Error("El servidor no devolvió una respuesta válida.");
    }
    getHistory(context).push({ question, answer: result.answer, sources: result.sources, cached: result.cached });
    saveHistory(context);
    questionInput.value = "";
    showStatus(queryStatus, "");
    renderHistory();
  } catch (error) {
    showStatus(queryStatus, `No se pudo responder: ${error.message}`, true);
  } finally {
    setBusy(false);
  }
});

clearButton.addEventListener("click", () => {
  const context = requireContext(queryStatus);
  if (!context || !window.confirm(`¿Borrar el historial local de ${context.tenant} para este rol?`)) return;
  const key = historyKey(context);
  try {
    localStorage.removeItem(key);
    blockedHistoryKeys.delete(key);
    histories.set(key, []);
    showStatus(queryStatus, "Historial local borrado.");
    renderHistory();
  } catch (error) {
    storageError(error);
    showStatus(queryStatus, "No se pudo borrar el historial guardado.", true);
  }
});

themeToggle.addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(theme);
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch (error) {
    storageError(error);
  }
});

async function initializeWorkspace() {
  restoreTheme();
  try {
    const config = await requestJSON("/runtime-config");
    if (config.vector_db_provider !== "qdrant" && config.vector_db_provider !== "weaviate") {
      throw new Error("El servidor devolvió un proveedor de base vectorial no compatible.");
    }
    configureVectorDatabase(config.vector_db_provider);
    publicTenantOptions = Array.isArray(config.public_demo_tenants)
      ? [...new Set(config.public_demo_tenants.filter(
        (tenant) => typeof tenant === "string" && validTenant(tenant),
      ))]
      : [];
    if (publicTenantOptions.length) {
      tenantInput.hidden = true;
      tenantSelect.hidden = false;
      tenantLabel.htmlFor = tenantSelect.id;
      tenantLabel.textContent = "Empresa de demostración";
      tenantSelect.replaceChildren();
      for (const tenant of publicTenantOptions) {
        const option = document.createElement("option");
        option.value = tenant;
        option.textContent = tenant;
        tenantSelect.append(option);
      }
      tenantSelect.value = publicTenantOptions[0];
      tenantHint.textContent = `Demo compartida: todos pueden consultar, subir o borrar documentos de ${publicTenantOptions.join(" y ")}. Usa solo archivos ficticios.`;
      restoreWorkspace();
    } else if (typeof config.public_demo_tenant === "string" && validTenant(config.public_demo_tenant)) {
      tenantInput.hidden = false;
      tenantSelect.hidden = true;
      tenantLabel.htmlFor = tenantInput.id;
      tenantInput.value = config.public_demo_tenant;
      tenantInput.readOnly = true;
      tenantLabel.textContent = "Empresa de demostración";
      tenantHint.textContent = "Demo compartida: todos los visitantes pueden modificar estos documentos.";
    } else {
      tenantInput.hidden = false;
      tenantSelect.hidden = true;
      tenantLabel.htmlFor = tenantInput.id;
      restoreWorkspace();
    }
  } catch (error) {
    showStatus(storageStatus, `No se pudo cargar la configuración de la demo: ${error.message}`, true);
    restoreWorkspace();
  }
  renderHistory();
}

initializeWorkspace();
