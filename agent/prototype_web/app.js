const messages = document.querySelector("#messages");
const results = document.querySelector(".advisor-results");
const input = document.querySelector("#message");
const language = document.querySelector("#language");
const support = document.querySelector("#support");
const cartStatus = document.querySelector("#cart-status");
const advisorProgress = document.querySelector("#advisor-progress");
const form = document.querySelector("form");
let session;
let busy = false;
let live = false;

// Lucide icons. See LUCIDE-LICENSE.txt.
const icons = {
  snowflake: "M2 12h20 M12 2v20 M4.9 4.9l14.2 14.2 M19.1 4.9 4.9 19.1",
  moon: "M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.617.46.402.803a6.5 6.5 0 0 0 8.268 8.268c.344-.215.825-.004.803.401",
  layers: "m12 2 10 5-10 5L2 7l10-5 M2 17l10 5 10-5 M2 12l10 5 10-5",
  firmness: "M4 6h16 M4 12h16 M4 18h16 M8 4v4 M16 10v4 M11 16v4",
  leaf: "M20 4c-8 0-14 3-14 10a6 6 0 0 0 6 6c7 0 10-6 10-14 0-1-1-2-2-2Z M2 22l10-10",
  ruler: "m21 8-5-5a2 2 0 0 0-3 0L3 13a2 2 0 0 0 0 3l5 5a2 2 0 0 0 3 0l10-10a2 2 0 0 0 0-3Z M7.5 10.5l2 2 M10.5 7.5l2 2 M4.5 13.5l2 2 M13.5 4.5l2 2",
  shield: "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.68 0C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.2 1.2 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z",
  check: "m20 6-11 11-5-5",
  previous: "m15 18-6-6 6-6",
  next: "m9 18 6-6-6-6",
};

function makeIcon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", icons[name] || icons.check);
  svg.append(path);
  return svg;
}

async function post(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The advisor could not process this message.");
  return data;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function addMessage(text, customer = false, container = messages) {
  const message = element("p", text, customer ? "message customer" : "message");
  container.append(message);
  return message;
}

function productCard(product) {
  const card = element("article", "", "product-card");
  const media = element("div", "", "product-media");
  if (product.image) {
    const image = element("img");
    image.src = product.image;
    image.alt = product.name;
    image.referrerPolicy = "no-referrer";
    image.addEventListener("error", () => image.replaceWith(element("span", "Product photo unavailable")));
    media.append(image);
  } else {
    media.append(element("span", "Product photo unavailable"));
  }
  const body = element("div", "", "product-information");
  body.append(element("h3", product.name), element("p", [product.size, `SKU ${product.sku}`].filter(Boolean).join(" · "), "sku"));
  if (product.price != null) {
    const price = new Intl.NumberFormat(language.value, {style: "currency", currency: product.currency || "USD"})
      .format(Number(product.price));
    body.append(element("p", price, "product-price"));
  }
  const details = (product.details || []).filter(entry => !/^(?:n\/?a|unknown|not available)$/i.test(entry.value.trim()));
  if (details.length) {
    const rows = element("dl", "", "catalog-specs");
    for (const entry of details) {
      const row = element("div", "", entry.matched ? "matched-spec" : "");
      const term = element("dt", entry.label);
      term.prepend(makeIcon(entry.icon));
      row.append(term, element("dd", entry.value));
      rows.append(row);
    }
    body.append(rows);
    const matches = details.filter(entry => entry.matched);
    if (matches.length) {
      const reason = element("details", "", "catalog-matches");
      reason.append(element("summary", language.value === "fr" ? "Pourquoi cette option ?" : "Why this option?"));
      for (const entry of matches) {
        const match = element("p", `${entry.label} · ${entry.value}`);
        match.prepend(makeIcon(entry.icon));
        reason.append(match);
      }
      body.append(reason);
    }
  }
  if (product.can_add) {
    const button = element("button", "Add to test cart", "cart-button");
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
    body.append(button);
  }
  card.append(media, body);
  return card;
}

function showProducts(products, preview, container) {
  if (!products.length) return;
  const group = element("section", "", preview ? "products catalog-preview" : "products");
  const title = preview
    ? (language.value === "fr" ? "Aperçu du catalogue" : "Catalog preview")
    : (language.value === "fr" ? "Options recommandées" : "Recommended mattresses");
  const heading = element("h3", title, "shelf-title");
  group.setAttribute("aria-label", title);
  group.append(heading);
  if (preview) group.append(element("p", "Based on size and ZIP. Suitability and delivery still need to be checked.", "preview-note"));
  const cards = products.map(productCard);
  group.append(...cards);
  if (cards.length > 1) {
    const controls = element("div", "", "carousel-controls");
    const back = element("button");
    const next = element("button");
    back.type = next.type = "button";
    back.setAttribute("aria-label", "Previous product");
    next.setAttribute("aria-label", "Next product");
    back.append(makeIcon("previous"));
    next.append(makeIcon("next"));
    const position = element("output");
    position.setAttribute("aria-live", "polite");
    let active = 0;
    const activate = index => {
      active = (index + cards.length) % cards.length;
      cards.forEach((card, i) => { card.hidden = i !== active; });
      position.textContent = `${active + 1} / ${cards.length}`;
    };
    back.addEventListener("click", () => activate(active - 1));
    next.addEventListener("click", () => activate(active + 1));
    group.addEventListener("keydown", event => {
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        activate(active + (event.key === "ArrowRight" ? 1 : -1));
        event.preventDefault();
      }
    });
    controls.append(back, position, next);
    group.insertBefore(controls, cards[0]);
    activate(0);
  }
  container.append(group);
}

async function send(message) {
  if (busy || !live) return;
  busy = true;
  advisorProgress.textContent = language.value === "fr"
    ? "Votre conseiller examine votre demande…" : "Your advisor is working on your request…";
  advisorProgress.hidden = false;
  support.hidden = true;
  document.querySelectorAll(".catalog-preview, .cart-button").forEach(node => node.remove());
  const controls = Array.from(document.querySelectorAll(".controls button, #language, form button"));
  controls.forEach(control => { control.disabled = true; });
  const exchange = element("div", "", "conversation-exchange");
  messages.prepend(exchange);
  addMessage(message, true, exchange);
  results.scrollTop = 0;
  try {
    if (!session) ({session} = await post("/session", {language: language.value}));
    const turn = await post("/turn", {session, message});
    exchange.prepend(element("p", turn.reply, "message"));
    showProducts(turn.preview_products || [], true, exchange);
    showProducts(turn.products || [], false, exchange);
    support.hidden = !turn.handoff;
  } catch (error) {
    exchange.prepend(element("p", error.message, "message"));
    support.hidden = false;
  } finally {
    busy = false;
    advisorProgress.hidden = true;
    controls.forEach(control => { control.disabled = false; });
    input.focus({preventScroll: true});
  }
}

function reset() {
  session = undefined;
  messages.replaceChildren();
  cartStatus.textContent = "";
  support.hidden = true;
  input.value = "";
}

input.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  if (!busy && live) form.requestSubmit();
});

form.addEventListener("submit", event => {
  event.preventDefault();
  if (!input.value.trim() || busy || !live) return;
  send(input.value.trim());
  input.value = "";
});
document.querySelector("#reset").addEventListener("click", reset);
language.addEventListener("change", reset);
document.querySelector("#support-link").addEventListener("click", () => {
  document.querySelector("#support-demo").hidden = false;
});
input.disabled = form.querySelector("button").disabled = true;
fetch("/mode").then(response => response.json()).then(mode => {
  live = mode.live;
  if (live) {
    input.disabled = form.querySelector("button").disabled = false;
  } else {
    addMessage("Start the live advisor to begin a conversation.");
  }
}).catch(() => addMessage("The advisor is temporarily unavailable."));
