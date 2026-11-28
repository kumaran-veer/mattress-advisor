const messages = document.querySelector("#messages");
const input = document.querySelector("#message");
const language = document.querySelector("#language");
const diagnostics = document.querySelector("#diagnostics");
const support = document.querySelector("#support");
const cartStatus = document.querySelector("#cart-status");
const advisorProgress = document.querySelector("#advisor-progress");
const capture = document.querySelector("#capture");
const download = document.querySelector("#download");
let transcript = [];
let session;
let busy = false;
let live = false;

async function post(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The local session could not process this turn.");
  return data;
}

function addMessage(text, customer = false) {
  const message = document.createElement("p");
  message.className = customer ? "message customer" : "message";
  message.textContent = text;
  messages.append(message);
}

function showProducts(products, preview = false) {
  const group = document.createElement("section");
  group.className = "products";
  group.setAttribute("aria-label", "Product options");
  for (const product of products) {
    const card = document.createElement("article");
    if (product.image) {
      const image = document.createElement("img");
      image.src = product.image;
      image.alt = `Manufacturer product sheet for ${product.name}`;
      image.loading = "lazy";
      card.append(image);
    }
    const heading = document.createElement("h3");
    heading.textContent = product.name;
    card.append(heading);
    if (product.price !== null && product.price !== undefined) {
      const price = document.createElement("p");
      price.textContent = new Intl.NumberFormat(language.value, {style:"currency", currency:"USD"})
        .format(Number(product.price));
      card.append(price);
    }
    if (product.matched_attributes?.length) {
      const matches = document.createElement("section");
      matches.className = "product-matches";
      const title = document.createElement("h4");
      title.textContent = language.value === "fr" ? "Critères satisfaits" : "Matches your preferences";
      const list = document.createElement("ul");
      for (const attribute of product.matched_attributes) {
        const item = document.createElement("li");
        item.textContent = attribute;
        list.append(item);
      }
      matches.append(title, list);
      card.append(matches);
    }
    const evidence = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = language.value === "fr" ? "Pourquoi cette option ?" : "Why this option?";
    evidence.append(label);
    for (const reason of product.reasons || []) {
      const text = document.createElement("p");
      text.textContent = `${reason.preference} · ${reason.reason} [${reason.sources.join(", ")}]`;
      evidence.append(text);
    }
    if (product.reasons?.length) card.append(evidence);
    if (product.can_add) {
      const button = document.createElement("button");
      button.textContent = "Add to test cart";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const cart = await post("/cart", {session, sku: product.sku});
          cartStatus.textContent = `Test cart · ${cart.count} item(s)`;
        } catch (error) {
          cartStatus.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
      card.append(button);
    }
    group.append(card);
  }
  if (!products.length) return;
  if (preview) {
    const section = document.createElement("section");
    section.className = "catalog-preview";
    const title = document.createElement("h3");
    const note = document.createElement("p");
    title.textContent = language.value === "fr" ? "Aperçu du catalogue" : "Catalog preview";
    note.textContent = language.value === "fr"
      ? "Selon la taille et le code postal. Compatibilité et livraison à vérifier."
      : "Based on size and ZIP. Suitability and delivery still need to be checked.";
    section.append(title, note, group);
    messages.append(section);
  } else {
    messages.append(group);
  }
}

async function send(message, scenario) {
  if (busy) return;
  busy = true;
  advisorProgress.textContent = language.value === "fr"
    ? "Votre conseiller examine votre demande…" : "Your advisor is working on your request…";
  advisorProgress.hidden = false;
  const saveTurn = capture.checked;
  support.hidden = true;
  document.querySelectorAll(".catalog-preview").forEach(preview => preview.remove());
  document.querySelectorAll(".products button").forEach(button => button.remove());
  document.querySelectorAll("button, select").forEach(control => control.disabled = true);
  addMessage(message, true);
  try {
    if (!session) ({session} = await post("/session", {language: language.value}));
    const turn = await post("/turn", {session, message, scenario});
    showProducts(turn.preview_products || [], true);
    addMessage(turn.reply);
    if (turn.education_sources?.length) {
      const list = document.createElement("ul");
      list.setAttribute("aria-label", "Educational sources");
      for (const source of turn.education_sources) {
        const item = document.createElement("li");
        const name = source.title || source.source_name || "Mattress knowledge base";
        if (typeof source.source_url === "string" && source.source_url.startsWith("https://")) {
          const link = document.createElement("a");
          link.href = source.source_url;
          link.textContent = name;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          item.append(link);
        } else {
          item.textContent = name;
        }
        list.append(item);
      }
      messages.append(list);
    }
    showProducts(turn.products || []);
    support.hidden = !turn.handoff;
    if (saveTurn && capture.checked) {
      transcript.push({message, reply: turn.reply, mode: turn.diagnostics.mode, decision: turn.diagnostics.decision,
                       status: turn.diagnostics.status, skus: (turn.products || []).map(product => product.sku)});
    }
    diagnostics.textContent = JSON.stringify(turn.diagnostics, null, 2);
  } catch (error) {
    addMessage(error.message);
    support.hidden = false;
    if (saveTurn && capture.checked) {
      transcript.push({message, reply: error.message, status: "CLIENT_ERROR"});
    }
  } finally {
    busy = false;
    advisorProgress.hidden = true;
    document.querySelectorAll("button, select").forEach(control => control.disabled = false);
    download.disabled = transcript.length === 0;
    input.focus();
  }
}

function reset() {
  session = undefined;
  messages.replaceChildren();
  diagnostics.textContent = "";
  cartStatus.textContent = "";
  support.hidden = true;
  transcript = [];
  capture.checked = false;
  download.disabled = true;
  input.value = "";
  if (language.value === "fr") {
    if (!live) addMessage("Choisissez un scénario enregistré.");
  } else if (!live) {
    addMessage("Choose a captured scenario to see how the agents respond.");
  }
}

document.querySelector("form").addEventListener("submit", event => {
  event.preventDefault();
  if (!input.value.trim() || busy) return;
  send(input.value.trim());
  input.value = "";
});
document.querySelectorAll("[data-case]").forEach(button => button.addEventListener("click", () =>
  send(button.textContent, button.dataset.case)));
document.querySelector("#reset").addEventListener("click", reset);
language.addEventListener("change", reset);
document.querySelector("#support-link").addEventListener("click", () => {
  document.querySelector("#support-demo").hidden = false;
});
capture.addEventListener("change", () => {
  if (!capture.checked) transcript = [];
  download.disabled = transcript.length === 0;
});
download.addEventListener("click", () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(transcript, null, 2)], {type:"application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "mattress-advisor-transcript.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
reset();
fetch("/mode").then(response => response.json()).then(mode => {
  if (!mode.live) return;
  live = true;
  document.querySelector("#mode").textContent = "Local prototype · Live advisor";
  if (!session && !busy) reset();
}).catch(() => {});
