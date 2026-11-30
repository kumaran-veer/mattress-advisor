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
let addingToCart = false;
let advisorStage = {stage: "preferences"};
const advisorStages = {
  preferences: ["Checking your preferences…", "Vérification de vos préférences…"],
  catalog: ["Looking up mattresses…", "Recherche de matelas…"],
  delivery: ["Checking delivery dates…", "Vérification des dates de livraison…"],
  comparison: ["Comparing your options…", "Comparaison des options…"],
};

function updateProgress() {
  const french = language.value === "fr";
  const {stage, size, postal_code: zip} = advisorStage;
  let message = advisorStages[stage][french ? 1 : 0];
  if (stage === "catalog" && size) {
    message = french ? `Recherche de matelas, taille ${size}…` : `Looking up ${size} mattresses…`;
  } else if (stage === "delivery" && zip) {
    message = french ? `Vérification de la livraison au code postal ${zip}…` : `Checking delivery to ZIP ${zip}…`;
  }
  advisorProgress.textContent = addingToCart
    ? (french ? "Ajout du matelas au panier BigCommerce…" : "Adding your mattress to the BigCommerce cart…")
    : message;
  advisorProgress.hidden = !busy && !addingToCart;
}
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

async function post(path, payload, onStage) {
  const headers = {"Content-Type": "application/json"};
  if (onStage) headers.Accept = "application/x-ndjson";
  const response = await fetch(path, {
    method: "POST",
    headers,
    body: JSON.stringify(payload)
  });
  if (response.ok && onStage && response.headers.get("Content-Type")?.startsWith("application/x-ndjson")) {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    try {
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        const lines = (pending + value).split("\n");
        pending = lines.pop();
        for (const line of lines) {
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          if (event.result) return event.result;
          if (Object.hasOwn(advisorStages, event.stage)) onStage(event);
        }
      }
      throw new Error("The advisor connection closed before a reply. Please try again.");
    } finally {
      await reader.cancel().catch(() => {});
    }
  }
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
  const french = language.value === "fr";
  const delivery = product.delivery;
  const deliveryLabel = french ? "Livraison estimée" : "Expected delivery";
  const date = delivery?.date && new Date(`${delivery.date}T00:00:00Z`);
  const deliveryValue = date && Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat(language.value, {dateStyle: "medium", timeZone: "UTC"}).format(date)
    : (french ? "Date indisponible" : "Date unavailable");
  const deliveryRow = element("p", "", "product-delivery");
  deliveryRow.append(element("strong", deliveryLabel), element("span", deliveryValue));
  body.append(deliveryRow);
  const tradeoff = product.tradeoff;
  if (tradeoff) {
    const format = new Intl.NumberFormat(language.value, {style:"currency", currency:product.currency || "USD"});
    let difference = `${format.format(tradeoff.difference)} over your budget`;
    if (tradeoff.constraint === "delivery") {
      const expected = new Date(`${tradeoff.requested}T00:00:00Z`);
      const actual = new Date(`${tradeoff.actual}T00:00:00Z`);
      const days = Math.round((actual - expected) / 86_400_000);
      const deadline = new Intl.DateTimeFormat(language.value, {dateStyle:"medium", timeZone:"UTC"}).format(expected);
      difference = `${days} ${days === 1 ? "day" : "days"} after your ${deadline} delivery date`;
    }
    body.append(element("p", difference, "stretch-price"));
    body.append(element("p", `Why consider it? ${product.alternative_reason} Compared with ${product.comparison_name} (${format.format(product.comparison_price)}), which ${product.comparison_fit} for ${product.criterion}.`));
  }
  const noticeLabels = french
    ? {unverified: "Non vérifié", mismatch: "Écart", partial: "Correspondance partielle"}
    : {unverified: "Couldn’t verify", mismatch: "Doesn’t match", partial: "Partial match"};
  for (const notice of product.fit_notices || []) {
    const row = element("p", "", "stretch-price");
    row.append(element("strong", `${noticeLabels[notice.kind]} · ${notice.label}`));
    if (notice.detail) row.append(document.createTextNode(` — ${notice.detail}`));
    body.append(row);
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
  const button = element("button", "Add to Cart", "cart-button");
  button.addEventListener("click", async () => {
    if (addingToCart || busy) return;
    const cartSession = session;
    addingToCart = true;
    button.disabled = true;
    updateProgress();
    try {
      await post("/cart", {session: cartSession, sku: product.sku});
      if (session !== cartSession) return;
      const confirmation = element("span", `${product.name} (SKU ${product.sku}) added to your BigCommerce cart. `);
      const viewCart = element("a", "View Cart");
      viewCart.href = "/cart/view";
      viewCart.target = "_blank";
      viewCart.rel = "noopener noreferrer";
      viewCart.addEventListener("click", event => {
        event.preventDefault();
        const cartForm = element("form");
        cartForm.method = "post";
        cartForm.action = "/cart/view";
        cartForm.target = "_blank";
        // The same-origin POST needs its Origin header. The redirect applies no-referrer.
        cartForm.rel = "noopener";
        const field = element("input");
        field.type = "hidden";
        field.name = "session";
        field.value = session;
        cartForm.append(field);
        document.body.append(cartForm);
        cartForm.submit();
        cartForm.remove();
      });
      cartStatus.replaceChildren(confirmation, viewCart);
    } catch (error) {
      if (session === cartSession) cartStatus.textContent = error.message;
    } finally {
      addingToCart = false;
      updateProgress();
      if (!busy) button.disabled = false;
    }
  });
  body.append(button);
  card.append(media, body);
  return card;
}

function showProducts(products, container, title, pagination = null) {
  if (!products.length) return;
  const group = element("div", "", "product-carousel");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", title);
  const cards = products.map(productCard);
  group.append(...cards);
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
    position.textContent = `${active + 1} / ${pagination?.total ?? cards.length}`;
    back.disabled = cards.length === 1;
    next.disabled = cards.length === 1 && pagination?.offset == null;
  };
  let pendingPage;
  const loadNext = () => {
    if (!pagination || pagination.offset == null || busy) return;
    if (!pendingPage) {
      pendingPage = pagination.load(pagination.offset).then(page => {
        const added = page.preview_products.map(productCard);
        added.forEach(card => { card.hidden = true; });
        cards.push(...added);
        group.append(...added);
        pagination.offset = page.catalog_next_offset;
        pagination.total = page.catalog_total;
        return true;
      }).catch(() => false).finally(() => { pendingPage = undefined; });
    }
    return pendingPage;
  };
  const forward = async () => {
    if (active + 1 === cards.length && pagination?.offset != null) {
      const current = active;
      if (await loadNext()) {
        if (active === current) activate(current + 1);
      } else {
        position.textContent = language.value === "fr" ? "Réessayez" : "Try next again";
      }
      return;
    }
    activate(active + 1);
    if (active + 1 === cards.length) loadNext();
  };
  back.addEventListener("click", () => activate(active - 1));
  next.addEventListener("click", forward);
  controls.addEventListener("keydown", event => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      if (event.key === "ArrowRight") forward();
      else activate(active - 1);
      event.preventDefault();
    }
  });
  controls.append(back, position, next);
  container.prepend(controls);
  activate(0);
  container.append(group);
}

let productShelfId = 0;
function showProductShelf(turn, exchange) {
  const preview = Boolean(turn.preview_products?.length && !turn.products?.length);
  const products = (preview ? turn.preview_products : turn.products) || [];
  if (!products.length) return;
  const french = language.value === "fr";
  const shelf = element("section", "", preview ? "products catalog-preview" : "products");
  exchange.append(shelf);
  if (preview) {
    const title = french ? "Catalogue" : "Catalog";
    const catalogTab = element("div", "", "product-tabs catalog-tab");
    const label = element("button", title);
    label.type = "button";
    label.setAttribute("role", "tab");
    label.setAttribute("aria-selected", "true");
    const id = `catalog-shelf-${++productShelfId}`;
    label.id = `${id}-tab`;
    label.setAttribute("aria-controls", `${id}-panel`);
    catalogTab.setAttribute("role", "tablist");
    catalogTab.append(label);
    const panel = element("div", "", "product-panel");
    panel.id = `${id}-panel`;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", label.id);
    shelf.append(catalogTab, panel);
    const catalogSession = session;
    showProducts(products, panel, title, {
      total: turn.catalog_total,
      offset: turn.catalog_next_offset,
      load: offset => post("/catalog/page", {session: catalogSession, token: turn.catalog_token, offset}),
    });
    return;
  }

  const id = `product-shelf-${++productShelfId}`;
  const tabs = element("div", "", "product-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", french ? "Matelas" : "Mattress options");
  shelf.append(tabs);
  const requestedDate = turn.diagnostics?.requirements?.requested_delivery_date;
  const requested = requestedDate && new Date(`${requestedDate}T00:00:00Z`);
  if (requested && Number.isFinite(requested.getTime())) {
    const formatted = new Intl.DateTimeFormat(language.value, {dateStyle: "medium", timeZone: "UTC"}).format(requested);
    shelf.append(element("p", french ? `Livraison demandée le ${formatted}` : `Requested delivery · ${formatted}`, "requested-delivery"));
  }
  const groups = [
    [french ? "Meilleures recommandations" : "Top Recommendations", products, ""],
    [french ? "Plus de recommandations" : "More Recommendations", turn.more_verified_matches || [],
      french ? "Aucune recommandation supplémentaire vérifiée." : "No additional verified matches."],
    [french ? "Autres options à considérer" : "Good Alternatives", turn.alternatives || [],
      french ? "Aucune autre option vérifiée pour ce budget et cette date."
        : "No verified alternatives for this budget and delivery date."],
  ];
  const panels = groups.map(([title, items, emptyMessage], index) => {
    const tab = element("button", title);
    tab.type = "button";
    tab.id = `${id}-tab-${index}`;
    tab.setAttribute("role", "tab");
    tabs.append(tab);
    const panel = element("div", "", "product-panel");
    panel.id = `${id}-panel-${index}`;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    tab.setAttribute("aria-controls", panel.id);
    shelf.append(panel);
    if (items.length) showProducts(items, panel, title);
    else panel.append(element("p", emptyMessage, "preview-note"));
    return {tab, panel};
  });
  const select = (index, focus = false) => {
    panels.forEach(({tab, panel}, i) => {
      tab.setAttribute("aria-selected", String(i === index));
      tab.tabIndex = i === index ? 0 : -1;
      panel.hidden = i !== index;
    });
    if (focus) panels[index].tab.focus();
  };
  panels.forEach(({tab}, index) => {
    tab.addEventListener("click", () => select(index));
    tab.addEventListener("keydown", event => {
      const count = panels.length;
      const target = {ArrowLeft: (index + count - 1) % count, ArrowRight: (index + 1) % count,
        Home: 0, End: count - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      select(target, true);
    });
  });
  select(0);
}


function showChoice(prompt, exchange) {
  if (!prompt) return;
  const french = language.value === "fr";
  const fieldset = element("fieldset", "", "advisor-choice");
  fieldset.append(element("legend", prompt.target === "size"
    ? (french ? "Taille du matelas" : "Mattress size")
    : (french ? "Fermeté souhaitée" : "Preferred firmness")));
  const button = element("button", french ? "Confirmer" : "Confirm");
  button.type = "button";
  button.disabled = true;
  let selected;
  for (const option of prompt.options) {
    const label = element("label");
    const radio = element("input");
    radio.type = "radio";
    radio.name = "advisor-choice";
    radio.value = option.value;
    radio.addEventListener("change", () => { selected = option; button.disabled = false; });
    label.append(radio, document.createTextNode(option.label));
    fieldset.append(label);
  }
  button.addEventListener("click", () => {
    if (selected) send(selected.label, {target: prompt.target, value: selected.value});
  });
  fieldset.append(button);
  exchange.append(fieldset);
}

async function send(message, choice = undefined) {
  if (busy || !live) return;
  busy = true;
  advisorStage = {stage: "preferences"};
  updateProgress();
  support.hidden = true;
  const previousCartButtons = [...document.querySelectorAll(".cart-button")];
  previousCartButtons.forEach(button => { button.disabled = true; });
  const controls = Array.from(document.querySelectorAll(".controls button, #language, form button"));
  controls.forEach(control => { control.disabled = true; });
  const exchange = element("div", "", "conversation-exchange");
  messages.prepend(exchange);
  addMessage(message, true, exchange);
  results.scrollTop = 0;
  try {
    if (!session) ({session} = await post("/session", {language: language.value}));
    const turn = await post("/turn", {session, message, choice}, stage => {
      advisorStage = stage;
      updateProgress();
    });
    document.querySelectorAll(".advisor-choice").forEach(node => node.remove());
    const reply = turn.reply
      .replace("Here are the options for this prototype. Delivery is simulated.", "Here are the options.")
      .replace("Voici les options pour ce prototype. La livraison est simulée.", "Voici les options.");
    exchange.prepend(element("p", reply, "message"));
    for (const visual of turn.guidance_images || []) {
      const image = element("img", "", "guidance-image");
      image.src = visual.url;
      image.alt = visual.alt;
      image.loading = "lazy";
      exchange.children[0].append(image);
    }
    if (turn.products?.length || turn.preview_products?.length) {
      document.querySelectorAll(".catalog-preview").forEach(node => node.remove());
    }
    showProductShelf(turn, exchange);
    showChoice(turn.choice_prompt, exchange);
    support.hidden = !turn.handoff;
  } catch (error) {
    exchange.prepend(element("p", error.message, "message"));
    support.hidden = false;
  } finally {
    busy = false;
    updateProgress();
    controls.forEach(control => { control.disabled = false; });
    previousCartButtons.forEach(button => { button.disabled = false; });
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
