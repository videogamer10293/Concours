"use strict";

const $ = (id) => document.getElementById(id);
const inList = () => view !== "model" && view !== "statistics"; // these two are pages of their own, without wallpapers
const inFraming = () => view === "framing"; // saved wallpapers of which the user has not seen yet which part shows
const inPages = () => view === "review" || view === "hidden"; // worked through one page at a time

let view = "review";
let app = null;      // the latest /api/state
let cards = [];      // what is on the page: {data, node}
let current = 0;     // the card that the keys act on
let listed = 0;      // how many wallpapers to list, except under Review. It grows as the user scrolls down
let seenTo = 0;      // how far down the user has scrolled
let fetched = "";    // what that list was when the app was last asked for it
let round = 0;       // goes up when the page is emptied, so late answers can be ignored
let updating = false;
let focusFirst = false;
let changes = 0;     // goes up with every decision, so lists fetched before it can be ignored
let screenTold = false;
let sending = Promise.resolve(); // decisions reach the app in the order they were made
const undoable = []; // earlier decisions, newest last: [{id: decision, ...}, ...], or {framed: [id, ...]}
const galleries = new Map(); // car: {coming, rest}, how many of its photos are still on their way, for the full-screen view
let waiting = false; // its middle is empty until the next photo of the car is there
const NEXT_CARS = 4; // whose first photos the app gets ready meanwhile
const MORE = 60; // wallpapers to add at a time to a list that the user scrolls through
const LOOK_AHEAD = 10; // wallpapers to have ready after the one that is open in the full-screen view

// ---------- Talking to the app ----------

async function ask(path, body) {
  const message = body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  let reply;
  try {
    reply = await fetch(path, message);
  } catch {
    throw new Error("The app is not running. Start it again and this page will continue.");
  }
  const answer = await reply.json();
  if (!reply.ok) throw new Error(answer.error);
  return answer;
}

async function update() {
  if (updating) return;
  updating = true;
  const thisRound = round;
  try {
    app = await ask("/api/state");
    if (!screenTold || !app.screen.page) await tellScreen();
    if (view === "statistics" && !statistics) statistics = await ask("/api/statistics");
    if (!inList()) return paint();
    listed ||= view === "hidden" ? app.batch : MORE;
    let wanted = view === "review" ? app.batch : listed;
    if ($("preview").open) wanted = Math.max(wanted, current + 1 + LOOK_AHEAD); // the full-screen view does not stop at the end of a page
    const list = JSON.stringify([view, round, changes, wanted, app.counts]);
    const news = view === "review" || list !== fetched; // a long list is not sent again and again if nothing happened
    if (news && (cards.length < wanted || $("preview").open) || cards.some(isSaving)) {
      const asOf = changes;
      const found = await ask(`/api/cards?view=${view}&limit=${wanted}`);
      if (thisRound === round && asOf === changes) {
        merge(found, wanted);
        fetched = list;
      }
      if (inPages() && cards.some(isSaving)) { // these are no longer on the list that this page shows
        const approved = await ask(`/api/cards?view=approved&limit=${cards.length}`);
        if (thisRound === round && asOf === changes) merge(approved, 0);
      }
    }
    if (thisRound === round) paint();
    updateGallery();
    setTimeout(moreIfNear); // when this update is over
  } catch (error) {
    showTrouble(error.message);
  } finally {
    updating = false;
  }
  if (thisRound !== round) update(); // the page was emptied meanwhile
}

/** Load more of a long list before the user gets to its end. */
function moreIfNear() {
  seenTo = Math.max(seenTo, window.scrollY + window.innerHeight);
  if (app && (view === "hidden" || inFraming())) paintSeen();
  if (updating || view === "review" || !inList() || !listed || cards.length < listed) return; // or there are no more
  if ($("end").getBoundingClientRect().top > 2 * window.innerHeight) return;
  listed = cards.length + MORE;
  update();
}
window.addEventListener("scroll", moreIfNear, { passive: true });
window.addEventListener("resize", moreIfNear);

/** What the user has had on the screen. More may be loaded below, which must not be rejected unseen. */
const seen = () => (view === "review" ? cards : cards.filter(({ node }) => node.getBoundingClientRect().top + window.scrollY < Math.max(seenTo, window.innerHeight)));

function merge(found, wanted) {
  const shown = new Map(cards.map((card) => [card.data.id, card]));
  for (const data of found) {
    const card = shown.get(data.id);
    if (card) {
      Object.assign(card.data, data);
      paintCard(card);
    } else if (wanted && data.opened && $("preview").open) {
      addCard(data, afterThisCar());
    } else if (cards.length < wanted) {
      addCard(data);
    }
  }
}

/** In the full-screen view, the cars that were started come before new ones, but after the one in the middle. */
function afterThisCar() {
  const { car } = cards[current].data;
  const next = cards.findIndex(({ data }, index) => index > current && data.car !== car && data.decision === "new" && !data.opened);
  return next < 0 ? cards.length : next;
}

/** The next cars that have more than one photo. */
function nextCars(car) {
  const left = cards.slice(current + 1).filter(({ data }) => data.decision === "new" && data.others && data.car !== car);
  return [...new Set(left.map(({ data }) => data.car))].slice(0, NEXT_CARS);
}

let asking = false, askAgain;
/** In the full-screen view, the photos of a car stay together. Ask for all that are ready, and how many are on their way. */
async function updateGallery() {
  if (!$("preview").open || !inPages() || !cards.length || asking) return;
  asking = true;
  clearTimeout(askAgain);
  const asOf = changes, thisRound = round, { car } = cards[current].data;
  let soon = true;
  try {
    const found = await ask(`/api/gallery?view=${view}&car=${car}${nextCars(car).map((next) => `&next=${next}`).join("")}`);
    if (thisRound === round && asOf === changes && $("preview").open && cards[current].data.car === car) {
      galleries.set(car, found);
      gather(found.cards);
      const next = found.next && cards.findIndex(({ data }, index) => index > current && data.car === found.next.car);
      if (next > 0) {
        galleries.set(found.next.car, found.next);
        gather(found.next.cards, next);
      }
      if (!waiting) paintRoll();
      else if (restOfCar() >= 0) moveTo(restOfCar());
      else if (!found.coming) goOn();
      soon = (found.coming > 0 || found.next?.coming > 0) && endOfSight() < current + 3;
    }
  } catch { // the regular update tells the user
    soon = false;
  } finally {
    asking = false;
  }
  if (soon) askAgain = setTimeout(updateGallery, waiting ? 100 : 300);
}

/** Put the undecided photos of a car right after the one that is `at` this place. */
function gather(found, at = current) {
  const shown = new Map(cards.map((card) => [card.data.id, card]));
  for (const data of found) {
    if (!shown.has(data.id)) addCard(data);
    else {
      Object.assign(shown.get(data.id).data, data);
      paintCard(shown.get(data.id));
    }
  }
  const here = cards[at], after = cards.slice(at + 1);
  const isNext = ({ data }) => data.car === here.data.car && data.decision === "new";
  const next = after.filter(isNext);
  cards = [...cards.slice(0, at + 1), ...next, ...after.filter((card) => !isNext(card))];
  if (next.some((card, index) => after[index] !== card)) here.node.after(...next.map(({ node }) => node));
}

/** The next undecided photo of the car in the middle, or one that the user passed over. -1 if there is none. */
function restOfCar() {
  const left = ({ data }, index) => index !== current && data.car === cards[current].data.car && data.decision === "new";
  const later = cards.findIndex((card, index) => index > current && left(card, index));
  return later >= 0 ? later : cards.findIndex(left);
}

/** Whether more photos of this car are on their way, as far as the page knows. */
function moreToCome(card = cards[current]) {
  const { car, others } = card.data;
  return inPages() && others > 0 && (galleries.get(car)?.coming ?? 1) > 0;
}

/** Go on to the next undecided wallpaper. In the full-screen view, that is one of the same car as long as there are any. */
function goOn(sameCar = true) {
  const together = $("preview").open && inPages();
  const { car } = cards[current].data;
  waiting = together && sameCar && restOfCar() < 0 && moreToCome();
  if (waiting) {
    paintPreview();
    return updateGallery();
  }
  let later = together && sameCar ? restOfCar() : -1;
  if (later < 0) later = cards.findIndex(({ data }, index) => index > current && data.decision === "new" && (sameCar || data.car !== car));
  if (later >= 0) moveTo(later);
  else if (!inPages() && current + 1 < cards.length) moveTo(current + 1);
  else if ($("preview").open) {
    paintPreview();
    say("That was the last one that is ready.");
  } else if (cards.every(({ data }) => data.decision !== "new")) $("next").focus();
}

/** Skip a car while its next photo is still on its way. */
async function skipRest() {
  const { car, group } = cards[current].data, rest = galleries.get(car)?.rest;
  if (!rest) return say(`One moment: the app is looking for more of this ${group}.`);
  const before = { [rest]: "new" };
  undoable.push(before);
  galleries.delete(car);
  const sent = send({ [rest]: "skipped" });
  goOn(false);
  try {
    await sent;
  } catch (error) {
    undoable.splice(undoable.indexOf(before), 1);
    throw error;
  }
}

/** The app looks at all screens itself. Where it cannot, it uses the one that the page is on. */
async function tellScreen() {
  app = await ask("/api/screen", { size: [screen.width, screen.height].map((side) => Math.round(side * devicePixelRatio)) });
  screenTold = true;
}

/** `path`: filters or model. */
async function change(path, what) {
  app = await ask(`/api/${path}`, what);
  if (inList()) emptyPage();
  else paint();
}

async function changeSettings(changes) {
  app = await ask("/api/settings", changes);
  emptyPage();
}

// ---------- Decisions ----------

async function decide(targets, decision) {
  const changed = targets.filter(({ data }) => data.decision !== decision);
  if (!changed.length) return;
  // What the app rejected as a duplicate was not decided by the user, so undoing goes back to that
  const before = Object.fromEntries(changed.map(({ data }) => [data.id, data.automatic && data.decision === "rejected" ? "new" : data.decision]));
  undoable.push(before);
  try {
    await send(Object.fromEntries(changed.map(({ data }) => [data.id, decision])));
  } catch (error) {
    undoable.splice(undoable.indexOf(before), 1);
    throw error;
  }
}

/** Show decisions at once, then tell the app. If that fails, show again what was there before. */
async function send(decisions) {
  const affected = cards.filter(({ data }) => data.id in decisions).map((card) => [card, { ...card.data }]);
  for (const [card] of affected) {
    const decision = decisions[card.data.id];
    Object.assign(card.data, { decision: card.data.automatic && decision === "new" ? "rejected" : decision, saved: false, problem: null });
    paintCard(card);
  }
  changes += 1;
  const sent = sending.then(() => ask("/api/decide", { decisions }));
  sending = sent.catch(() => {});
  try {
    const answer = await sent;
    if (answer.messages.length) say(answer.messages.join(" "));
  } catch (error) {
    for (const [card, data] of affected) {
      Object.assign(card.data, data);
      paintCard(card);
    }
    if ($("preview").open) paintPreview();
    throw error;
  } finally {
    changes += 1;
  }
  update();
}

async function decideCurrent(decision) {
  if (!cards.length) return;
  if (inFraming()) return decision === "approved" ? frameCurrent() : removeCurrent();
  if (waiting) return decision === "skipped" ? skipRest() : say(`One moment: the next photo of this ${cards[current].data.group} is loading.`);
  closeFull();
  const card = cards[current];
  if (decision === "skipped" && card.data.decision === "approved") {
    return say(`You approved this one. To skip the rest of the ${card.data.group}, skip the next photo of it.`);
  }
  const decided = decide([card], decision); // move on without waiting, so that a quick next key means the next wallpaper
  if (decision === "skipped") leaveOut([card]);
  goOn(decision !== "skipped");
  await decided;
}

// ---------- Framing ----------

/** The part of each of these is fine, or is the one that the user has just chosen. The app saves it like that. */
async function frame(targets) {
  if (!targets.length) return;
  const parts = Object.fromEntries(targets.map(({ data }) => [data.id, data.cut ?? data.centered]));
  for (const card of targets) {
    card.data.cut = parts[card.data.id];
    setFramed(card, true);
  }
  const done = { framed: targets.map(({ data }) => data.id) };
  undoable.push(done);
  changes += 1;
  const sent = sending.then(() => ask("/api/frame", { frames: parts }));
  sending = sent.catch(() => {});
  try {
    const { failed, messages } = await sent;
    for (const card of targets) if (failed.includes(card.data.id)) setFramed(card, false);
    done.framed = done.framed.filter((id) => !failed.includes(id));
    if (messages.length) say(messages.join(" "));
  } catch (error) {
    for (const card of targets) setFramed(card, false);
    done.framed = [];
    throw error;
  } finally {
    if (!done.framed.length) undoable.splice(undoable.indexOf(done), 1);
    changes += 1;
  }
  update();
}

function setFramed(card, framed) {
  card.data.framed = framed;
  aim(card.node.querySelector("img"), card.data);
  paintCard(card);
}

async function frameCurrent() {
  const card = cards[current];
  if (card.data.decision !== "approved") return say("You removed this one. Press U to undo that.");
  if (fullOf === card.data.id && shapes()) [card.data.cut, card.data.centered] = [cut, centered]; // as it is on the screen
  letGo();
  const framed = frame([card]);
  toNextUnframed();
  await framed;
}

async function removeCurrent() {
  const removed = decide([cards[current]], "rejected");
  letGo();
  toNextUnframed();
  await removed;
}

/** Close the picture without keeping where its part was moved to. */
function letGo() {
  cut = cards[current].data.cut;
  closeFull();
}

function toNextUnframed() {
  const left = ({ data }) => data.decision === "approved" && !data.framed;
  const later = cards.findIndex((card, index) => index > current && left(card));
  const next = later >= 0 ? later : cards.findIndex(left);
  if (next >= 0) return moveTo(next);
  if ($("preview").open) $("preview").close();
  say(app.counts.framing > cards.length ? "Those were the ones on this page." : "That was the last one to check.");
}

async function frameAll() {
  await frame(seen().filter(({ data }) => data.decision === "approved" && !data.framed));
  emptyPage();
}

async function unframe(ids) {
  await sending;
  await ask("/api/frame", { back: ids });
  changes += 1;
  const index = cards.findIndex(({ data }) => ids.includes(data.id));
  for (const card of cards) if (ids.includes(card.data.id)) setFramed(card, false);
  if (inFraming() && index >= 0) moveTo(index);
  else if (inFraming()) emptyPage();
  say(ids.length === 1 ? "Undone. It is under Framing again." : `Undone. ${ids.length} wallpapers are under Framing again.`);
}

/** Take the undecided photos of skipped cars off the page. The app no longer lists them either. */
function leaveOut(skipped) {
  const here = cards[current];
  const cars = new Set(skipped.map(({ data }) => data.car));
  const gone = new Set(cards.filter(({ data }) => cars.has(data.car) && data.decision === "new"));
  for (const { node } of gone) node.remove();
  cards = cards.filter((card) => !gone.has(card));
  current = Math.max(0, cards.indexOf(here));
}

/** One undecided photo of each car on the page. */
function undecidedCars() {
  return [...new Map(cards.filter(({ data }) => data.decision === "new").map((card) => [card.data.car, card])).values()];
}

async function skipOthers() {
  if (view !== "review" || !cards.length) return;
  await decide(undecidedCars(), "skipped");
  focusFirst = true;
  emptyPage();
}

async function undo() {
  const last = undoable.pop();
  if (!last) return say("There is nothing to undo.");
  if (last.framed) return unframe(last.framed);
  galleries.clear(); // a car that was skipped may have more photos again
  const sent = send(last);
  const index = cards.findIndex(({ data }) => data.id in last);
  if (index >= 0) moveTo(index);
  try {
    await sent;
  } catch (error) {
    undoable.push(last);
    throw error;
  }
  if (index < 0) emptyPage(); // it comes back at the top of the list
  const count = Object.keys(last).length;
  say(count === 1 ? "Undone." : `Undone for ${count} wallpapers.`);
}

async function nextPage() {
  if (!inPages() || !cards.length) return;
  await decide(seen().filter(({ data }) => data.decision === "new"), "rejected");
  focusFirst = true;
  emptyPage();
}

// ---------- The page ----------

function emptyPage() {
  round += 1;
  listed = seenTo = 0;
  $("preview").close();
  cards = [];
  current = 0;
  waiting = false;
  galleries.clear();
  $("grid").replaceChildren();
  window.scrollTo(0, 0);
  if (app) paint();
  update();
}

/** Have a thumbnail show the part that the desktop would show. */
function aim(image, { cut, centered, size }) {
  const [width, height] = size.split("x"), [across, down] = app.settings.screen;
  const part = 100 * (cut ?? centered ?? app.usual_cut[width / height < across / down ? "tall" : "wide"]);
  image.style.objectPosition = `${part}% ${part}%`; // only the side that is too long for its frame moves
}

function show(name) {
  view = name;
  statistics = null;
  document.body.dataset.view = name;
  emptyPage();
}

function addCard(data, index = cards.length) {
  const node = $("card").content.firstElementChild.cloneNode(true);
  const card = { data, node };
  const here = () => moveTo(cards.indexOf(card));
  $("grid").insertBefore(node, cards[index]?.node || null);
  cards.splice(index, 0, card);
  const link = node.querySelector("a");
  link.textContent = data.title;
  link.href = data.link;
  link.title = `Open this ${data.group} on ${data.site}`;
  paintSize(node.querySelector(".size"), data);
  const image = node.querySelector("img");
  if (view !== "review") image.loading = "lazy"; // these lists can be long
  image.src = `/thumb/${data.id}`;
  aim(image, data);
  image.addEventListener("click", () => { here(); openPreview(); });
  for (const [name, decision] of [["approve", "approved"], ["reject", "rejected"], ["skip", "skipped"]]) {
    node.querySelector(`.${name}`).addEventListener("click", () => act(async () => { here(); await decideCurrent(decision); }));
  }
  paintCard(card);
  if (index === current) {
    node.classList.add("current");
    if (focusFirst) node.focus({ preventScroll: true });
    focusFirst = false;
  }
}

/** The size of the version that would be downloaded. */
function paintSize(node, { size, small }) {
  node.textContent = size.replace("x", " × ");
  node.classList.toggle("small", small);
  node.title = small ? "Even the best version is smaller than your screen, so it will look a little soft." : "";
}

const isSaving = ({ data }) => data.decision === "approved" && !data.saved && !data.problem;

const capital = (text) => text[0].toUpperCase() + text.slice(1);

function outcome({ data }) {
  if (data.decision === "rejected") return data.automatic ? data.reason : "Rejected";
  if (data.decision === "skipped") return data.group === "photo" ? "Skipped" : `${capital(data.group)} skipped`;
  if (inFraming()) return data.framed ? "Checked" : data.centered === null && app.settings.center ? "No car found" : "";
  if (data.decision === "approved") return data.problem ? "Not saved" : data.saved ? "Saved" : "Saving…";
  return data.reason || "";
}

function paintCard(card) {
  const { data, node } = card;
  const tag = node.querySelector(".tag");
  const text = outcome(card);
  node.dataset.decision = data.decision;
  tag.textContent = text;
  tag.title = data.problem || "";
  tag.classList.toggle("problem", Boolean(data.problem));
  node.querySelector(".more").textContent = inPages() && data.others ? `+${data.others}` : "";
  node.querySelector(".more").title = `${data.others} more of this ${data.group}`;
  const several = websites(view).length > 1;
  node.querySelector(".site").textContent = several ? data.site : "";
  node.querySelector(".caption").classList.toggle("two-lines", several); // or the names would leave no room for the title
  node.querySelector(".skip").hidden = !inPages() || !data.others;
  node.querySelector(".skip").textContent = `Skip ${data.group}`;
  node.querySelector(".skip").title = `Show nothing more of this ${data.group}`;
  node.querySelector(".approve").textContent = inFraming() ? "Looks good" : "Approve";
  node.classList.toggle("framed", Boolean(data.framed));
  node.querySelector(".reject").textContent = data.decision === "approved" ? "Remove" : "Reject";
  node.setAttribute("aria-label", [data.title, text || "Not decided"].join(". "));
}

/** The websites that this list shows. */
const websites = (list) => app.websites.filter(({ name, ready }) => !app.without[list].includes(name)
  && (ready || !["review", "hidden"].includes(list)));

function paintWebsites() {
  const boxes = app.websites.map(({ name, title, ready }) => {
    const usable = ready || !inPages();
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = usable && !app.without[view].includes(name);
    box.dataset.name = name;
    box.addEventListener("change", () => {
      letGo();
      if (!usable) {
        box.checked = false;
        return act(() => openSettings("alphacoders-key"));
      }
      const off = [...$("websites").querySelectorAll("input:not(:checked)")].map(({ dataset }) => dataset.name);
      const asBefore = ({ name: one, ready }) => ready || !inPages() ? off.includes(one) : app.without[view].includes(one);
      act(() => changeSettings({ without: { [view]: app.websites.filter(asBefore).map(({ name: one }) => one) } }));
    });
    label.append(box, ` ${title}`);
    if (!usable) label.append(quiet("(needs a key)"));
    return label;
  });
  const focused = $("websites").contains(document.activeElement) && document.activeElement.dataset.name;
  $("websites").replaceChildren(quiet("Websites"), ...boxes);
  if (focused) $("websites").querySelector(`[data-name="${focused}"]`).focus();
}

function quiet(text) {
  const span = document.createElement("span");
  span.className = "quiet";
  span.textContent = text;
  return span;
}

let paintedWebsites = "";
function paint() {
  paintViews();
  if (!inList()) {
    showTrouble("");
    return view === "model" ? paintSetup() : paintStatistics();
  }
  const now = JSON.stringify([view, app.websites, app.without]);
  if (now !== paintedWebsites) paintWebsites(); // not every second, or a click could miss its box
  paintedWebsites = now;
  const { settings, counts, model } = app;
  $("open-brands").textContent = describeBrands();
  $("hide-white").checked = settings.hide_white;
  $("only-wide").checked = settings.only_wide;
  $("hide-renders").checked = settings.hide_renders;
  const mixed = websites(view).filter((site) => site.mixed).map(({ title }) => title);
  $("only-photos-choice").hidden = !mixed.length;
  $("only-photos-help").textContent = `(${mixed.join(" and ")}, uses the same model)`;
  $("only-photos").checked = settings.only_photos;
  $("likely-first").checked = settings.likely_first;
  $("likely-help").textContent = settings.likely_first && !app.choosing ? "(once you have decided about more)" : "";
  $("open-slideshow").hidden = !app.slideshow;
  const inUse = app.filters.filter(({ used }) => used).length;
  $("open-filters").textContent = inUse ? `Your filters (${inUse})` : "Your filters";
  if ($("filters").open) paintFilters();
  if ($("settings").open) paintExisting();
  $("model").textContent = {
    off: "",
    missing: "No model is set up yet. See AI model above.",
    starting: "Starting the model…",
    on: "",
    error: `${model.detail} Wallpapers are shown without this check.`,
  }[model.state];
  $("folder").textContent = settings.folder;
  $("retry").hidden = !counts.failed;
  $("for-screen").textContent = settings.highest ? ", in the highest resolution available"
    : `, in the best size for a ${settings.screen.join(" × ")} screen`;
  document.documentElement.style.setProperty("--shape", settings.screen[0] / settings.screen[1]);
  showTrouble(app.trouble || (counts.failed && view !== "approved"
    ? `${counts.failed} approved ${counts.failed === 1 ? "wallpaper" : "wallpapers"} could not be saved. See Approved.` : ""));

  paintSeen();
  for (const hint of document.querySelectorAll(".for-window")) hint.hidden = !app.window;
  const cars = view === "review" ? undecidedCars().length : 0;
  const allLeft = cards.every(({ data }) => data.decision === "new");
  $("a-does").textContent = inFraming() ? "looks good" : "approve";
  $("x-does").textContent = inFraming() ? "remove" : "reject";
  $("skip-others").hidden = !cars;
  $("skip-others").textContent = cars === 1 ? "Skip the one left" : allLeft ? `Skip all ${cars}` : `Skip the other ${cars}`;
  paintFiltering();
  paintEnd();
  if ($("preview").open) paintRoll();
}

/** The buttons that decide about everything the user has seen of this list. */
function paintSeen() {
  const here = seen(), undecided = here.filter(({ data }) => data.decision === "new").length;
  $("next").hidden = !cards.length;
  $("next").textContent = undecided === 0 ? "Next page"
    : undecided === 1 ? "Reject the one left and go on"
    : here.length < cards.length ? `Reject the ${undecided} seen so far and go on`
    : undecided === cards.length ? `Reject all ${undecided} and go on` : `Reject the other ${undecided} and go on`;
  const unframed = inFraming() ? here.filter(({ data }) => data.decision === "approved" && !data.framed).length : 0;
  $("frame-all").hidden = !unframed;
  $("frame-all").textContent = unframed === 1 ? "This one looks good" : here.length < cards.length ? `The ${unframed} seen so far look good` : `All ${unframed} on this page look good`;
}

function paintViews() {
  for (const button of [...$("views").children, $("open-model")]) {
    button.setAttribute("aria-current", button.dataset.view === view ? "page" : "false");
    const count = button.querySelector(".count");
    if (count) count.textContent = app.counts[button.dataset.view] || "";
  }
  $("update").hidden = !app.update;
  if (app.update) {
    const { version, link, possible, step, share, problem } = app.update;
    const text = step === "downloading" ? `Downloading version ${version}… ${Math.floor(100 * share)}%`
      : step === "restarting" ? "Updating. Concours closes and opens again…" : problem || `Version ${version} is out`;
    if ($("update-text").textContent !== text) $("update-text").textContent = text;
    $("update-now").hidden = !possible || Boolean(step);
    $("update-now").textContent = problem ? "Try again" : "Update";
    $("update-link").textContent = problem ? "Get it yourself" : "What is new";
    $("update-link").href = link;
    $("update-link").hidden = $("update-skip").hidden = Boolean(step);
  }
  if (app.restoring && !$("restore").open) askToClose();
  if (app.welcome && !welcomed && !$("welcome").open) openWelcome();
  const { state, step, there, size } = app.setup;
  if (state === "working" && step !== "removing" && there < size) {
    $("open-model").querySelector(".count").textContent = `${Math.floor(100 * there / size)}%`;
  }
}

/** How far the filters are, and why they are not doing anything when they rest. */
function paintFiltering() {
  const { counts, filtering, ahead, settings } = app;
  const { review } = counts;
  const { checked, white, renders, duplicates, copies, have, art, own, shape, no_car: noCar } = app.found[view] || app.found.review;
  $("filtering").classList.toggle("working", filtering === "working");
  $("ready").max = ahead;
  $("ready").value = filtering === "finished" ? ahead : Math.min(review, ahead);
  $("filter-text").textContent = {
    working: `Checking wallpapers: ${review} of ${ahead} ready…`,
    waiting: `${review} of ${ahead} ready.`,
    resting: `${review} ready to review. Checking goes on as you decide.`,
    paused: `${review} ready to review. Checking is paused.`,
    finished: websites("review").length ? "Everything here has been checked." : "No website is chosen under Review.",
  }[filtering];
  const found = [];
  if (settings.hide_white) found.push(`${white} with a very white background`);
  if (shape) found.push(`${shape} that ${shape === 1 ? "is" : "are"} not 16:9`);
  if (settings.hide_renders) found.push(`${renders} that ${renders === 1 ? "looks like a render" : "look like renders"}`);
  if (noCar) found.push(`${noCar} without a real car`);
  if (art) found.push(`${art} that ${art === 1 ? "looks" : "look"} like art`);
  if (own) found.push(`${own} by your own filters`);
  if (have) found.push(`${have} that you already have`);
  if (copies) found.push(`${copies} that may be ${copies === 1 ? "a duplicate" : "duplicates"}`);
  $("filter-found").textContent = [found.length || duplicates ? `${checked} checked so far.` : `${checked} loaded so far.`,
    found.length ? `Set aside: ${found.join(", ")}.` : "",
    duplicates ? `Rejected: ${duplicates} ${duplicates === 1 ? "duplicate" : "duplicates"}.` : ""].filter(Boolean).join(" ");
}

/** The line under the wallpapers: why there are not more of them, and what to do about it. */
function paintEnd() {
  const { counts, loading, model } = app;
  let text = "";
  let button = "";
  if (!websites(view).length) {
    if (!cards.length) text = "Choose at least one website above.";
  } else if (view === "review" && cards.length < app.batch) {
    if (model.state === "starting") text = "Waiting for the model to start. This can take a little while.";
    else if (loading === "working") text = "Loading wallpapers…";
    if (loading === "finished" && !cards.length) text = "There is nothing more here. Choose other brands or websites, or look through Probably not.";
    if (loading === "paused") {
      text = `Paused after checking ${app.unattended} more wallpapers without filling this page.`;
      button = "Keep looking";
    }
  } else if (!cards.length) {
    text = {
      hidden: "Nothing has been filtered out here.",
      approved: "Nothing approved yet.",
      framing: "Nothing to check. Approved wallpapers that do not fit your screen show up here, unless you already saw their framing with Space.",
      rejected: "Nothing rejected yet.",
    }[view];
  } else if (view !== "review" && cards.length >= listed && counts[view] > cards.length) {
    text = "Loading more…";
  }
  $("end-text").textContent = text;
  $("end-button").textContent = button;
  $("end-button").hidden = !button;
}

function showTrouble(text) {
  $("trouble").textContent = text;
  $("trouble").hidden = !text;
}

let toastTimer;
function say(text, seconds = 5) {
  ([...document.querySelectorAll("dialog[open]")].at(-1) ?? document.body).append($("toast")); // an open dialog covers the rest of the page
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 1000 * seconds);
}

function moveTo(index) {
  if (index < 0 || index >= cards.length) return;
  closeFull();
  waiting = false;
  cards[current]?.node.classList.remove("current");
  current = index;
  const { node } = cards[current];
  node.classList.add("current");
  if ($("preview").open) {
    paintPreview();
    updateGallery();
  } else {
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: "nearest" });
  }
}

function moveRow(direction) {
  const columns = cards.filter(({ node }) => node.offsetTop === cards[0].node.offsetTop).length;
  moveTo(current + direction * columns);
}

// ---------- Full-screen view ----------

// The thumbnails turn like a card file: the one to decide about in the middle, the one before it above
// and the next ones below. style.css has a position for each data-place, and moves a thumbnail when that changes.
const PLACES = { first: -2, last: 3 }; // both are out of sight, at the top and at the bottom
const turning = new Map(); // wallpaper id: its thumbnail in this view
let turnedTo = 0; // the card that was in the middle last

function openPreview() {
  if (!cards.length) return;
  $("preview").showModal();
  paintKeys();
  turning.clear();
  for (const node of document.querySelectorAll("#roll .turning:not(#coming)")) node.remove();
  turnedTo = current;
  zoom = app.settings.zoom;
  $("roll").style.setProperty("--zoom", zoom);
  paintPreview();
  update(); // there may be room for more wallpapers after this one
}

function paintPreview() {
  $("roll").focus(); // with the focus on a button, Space would press it instead of closing the view
  paintRoll();
  if (inFraming() && cards[current] && fullOf !== cards[current].data.id) act(openFull); // here it is about the whole picture
}

/** Where the thumbnails end that may be in sight. A new car only shows below the last photo of the one before it. */
function endOfSight() {
  if (!inPages()) return cards.length;
  let end = current;
  do {
    const { car } = cards[end].data;
    while (cards[end]?.data.car === car) end += 1;
    if (car === cards[current].data.car && restOfCar() >= end) break; // one of its photos is further down
  } while (end < Math.min(cards.length, current + PLACES.last + 3) && !moreToCome(cards[end - 1]));
  return end;
}

/** Put every thumbnail in its place. The next key can be pressed at once: nothing waits for the movement. */
function paintRoll() {
  const card = cards[current];
  if (!card) return;
  const middle = current + (waiting ? 1 : 0); // while waiting, the one that was decided moves up already
  const place = (index) => Math.min(Math.max(index - middle, PLACES.first), PLACES.last);
  const opening = !turning.size;
  const start = Math.max(0, middle + PLACES.first);
  const near = cards.slice(start, Math.min(middle + PLACES.last + 3, endOfSight())).map((one, index) => [one, place(start + index)]); // the last few wait out of sight, loaded
  const wanted = new Set(near.map(([{ data }]) => data.id));

  for (const [id, node] of turning) {
    if (wanted.has(id)) continue;
    const index = cards.findIndex(({ data }) => data.id === id);
    if (index < 0 || (place(index) > PLACES.first && place(index) < PLACES.last)) node.classList.add("gone"); // its car was skipped, or is not in turn yet
    else node.dataset.place = place(index);
    turning.delete(id);
    setTimeout(() => node.remove(), 300); // when it is out of sight
  }
  for (const [one, where] of near) {
    if (turning.has(one.data.id)) continue;
    const node = $("turning").content.firstElementChild.cloneNode(true);
    node.dataset.place = opening ? where : turnedTo > current ? PLACES.first : PLACES.last;
    node.querySelector("img").src = `/thumb/${one.data.id}`;
    node.addEventListener("click", () => moveTo(cards.indexOf(one)));
    turning.set(one.data.id, node);
    $("roll").append(node);
  }
  $("roll").getBoundingClientRect(); // new thumbnails must have a place to move from
  for (const [one, where] of near) {
    const node = turning.get(one.data.id);
    node.dataset.place = where;
    node.dataset.decision = one.data.decision;
    node.querySelector(".tag").textContent = outcome(one);
    paintSize(node.querySelector(".resolution"), one.data);
    aim(node.querySelector("img"), one.data);
  }
  turnedTo = current;
  const loadingBelow = !waiting && endOfSight() === current + 1 && moreToCome() && galleries.has(card.data.car);
  $("coming").hidden = !waiting && !loadingBelow;
  $("coming").dataset.place = waiting ? 0 : 1;
  $("coming").textContent = waiting ? `Loading the next photo of this ${card.data.group}…` : "Loading…";
  const text = waiting ? card.data.title : [card.data.title, card.data.size.replace("x", " × "), outcome(card) || (inFraming() ? "Not checked yet" : "Not decided"),
    inPages() && card.data.others ? `${card.data.others} more of this ${card.data.group}` : "",
    websites(view).length > 1 ? card.data.site : ""].filter(Boolean).join(" · ");
  if ($("preview-title").textContent !== text) $("preview-title").textContent = $("preview-title").title = text;
  if (inFraming()) $("preview-skip-text").textContent = "Later";
  else $("preview-skip-text").textContent = canSkip() ? (card.data.group === "photo" ? "Skip" : `Skip ${card.data.group}`) : "Forward";
}

// How large the photo in the middle is. The app remembers it. style.css makes the others smaller to leave room for it.
let zoom = 1;
let saveZoom;
function zoomTo(wanted) {
  const roll = $("roll"), middle = roll.querySelector(".turning:not([hidden])");
  const fits = Math.min(roll.clientWidth / middle.offsetWidth, roll.clientHeight / middle.offsetHeight);
  zoom = Math.round(100 * Math.max(0.5, Math.min(wanted, fits, 10))) / 100;
  roll.style.setProperty("--zoom", zoom);
  say(`Zoom ${Math.round(100 * zoom)}%`, 1);
  clearTimeout(saveZoom);
  const value = zoom;
  saveZoom = setTimeout(() => act(async () => { app = await ask("/api/settings", { zoom: value }); }), 400);
}

/** Ctrl and + or -, also without Ctrl, and Ctrl and 0. */
function zoomWithKey(event) {
  if (event.altKey || event.metaKey || !($("preview").open)) return false;
  const step = { "+": 1.1, "=": 1.1, "-": 1 / 1.1, _: 1 / 1.1 }[event.key];
  if (!step && !(event.ctrlKey && (event.key === "0" || event.code === "Numpad0"))) return false;
  event.preventDefault(); // or the browser would enlarge the whole page
  if (fullOf === null) zoomTo(step ? zoom * step : 1);
  return true;
}
$("preview").addEventListener("wheel", (event) => {
  if (!event.ctrlKey) return;
  event.preventDefault();
  if (fullOf === null && event.deltaY) zoomTo(zoom * 1.1 ** Math.max(-1, Math.min(1, -event.deltaY / 100)));
}, { passive: false });

/** In the full-screen view, → skips the car. After going back, it goes forward over what was already decided. */
const canSkip = () => inPages() && (waiting || cards[current]?.data.decision === "new");

function skipOrForward() {
  if (canSkip()) return decideCurrent("skipped");
  const { car, decision } = cards[current].data;
  if (inPages() && decision !== "skipped" && cards[current + 1]?.data.car !== car && (restOfCar() >= 0 || moreToCome())) return goOn();
  if (current + 1 < cards.length) return moveTo(current + 1);
  return say("That was the last one that is ready.");
}

// Space shows the picture that would be downloaded, until the user decides about it or goes back with Space or Escape.
let fullOf = null; // the wallpaper that is shown like this
let cut = null; // where the user put the part that fits the screen: 0 top or left, 1 bottom or right. null: nowhere, so it is
let centered = null; // where the car is in the middle, or if this is null as well, where Windows puts it

async function openFull() {
  if (waiting) return;
  const { data } = cards[current];
  if (fullOf === data.id) return goBack();
  fullOf = data.id;
  [cut, centered] = [data.cut, null];
  $("full").hidden = false;
  $("preview").classList.add("full", "loading");
  $("full-picture").src = `/thumb/${data.id}`; // until the real one is there
  $("full-status").textContent = `Loading ${data.size.replace("x", " × ")}…`;
  paintKeys();
  try {
    const { size, centered: found } = await ask("/api/full", { id: data.id, framing: inFraming() });
    const picture = new Image();
    picture.src = `/${inFraming() ? "whole" : "full"}/${data.id}`;
    await picture.decode();
    if (fullOf !== data.id) return; // the user went on
    centered = found;
    $("full-picture").src = picture.src;
    $("full-status").dataset.size = size.replace("x", " × ");
    $("preview").classList.remove("loading");
    paintCut();
  } catch (error) {
    if (fullOf !== data.id) return;
    closeFull();
    throw error;
  }
}

/** What the screen does not show of a picture with another shape. `along` is the side that is too long for it. */
function shapes() {
  const picture = $("full-picture"), { naturalWidth: width, naturalHeight: height } = picture;
  if (!width || $("preview").classList.contains("loading")) return null;
  const [across, down] = app.settings.screen;
  const tall = width / height < across / down;
  const share = tall ? (width * down) / across / height : (height * across) / down / width; // the part that is shown
  const scale = Math.min(picture.clientWidth / width, picture.clientHeight / height);
  return { tall, share, scale, width, height, left: (picture.clientWidth - width * scale) / 2, top: (picture.clientHeight - height * scale) / 2 };
}
const usualCut = ({ tall }) => centered ?? app.usual_cut[tall ? "tall" : "wide"];
const cutsOff = (shape) => shape && shape.share < 0.995;

/** Darken what the screen would not show. */
function paintCut() {
  const shape = shapes();
  $("shown").hidden = !cutsOff(shape);
  const movable = cutsOff(shape) && (inFraming() || cards[current]?.data.decision !== "approved");
  $("full").classList.toggle("movable", movable);
  if (!shape) return;
  const text = [$("full-status").dataset.size];
  if (cutsOff(shape)) {
    const { tall, share, scale, width, height, left, top } = shape;
    const start = (cut ?? usualCut(shape)) * (1 - share);
    Object.assign($("shown").style, {
      left: `${left + (tall ? 0 : start * width * scale)}px`, top: `${top + (tall ? start * height * scale : 0)}px`,
      width: `${width * scale * (tall ? 1 : share)}px`, height: `${height * scale * (tall ? share : 1)}px`,
    });
    text.push(`${Math.round(100 * (1 - share))}% of the ${tall ? "height" : "width"} does not fit your screen${cut !== null ? "" : centered !== null ? ", so the car is centered" : inFraming() && app.settings.center ? ", and no car was found" : ""}`);
    if (movable) text.push(`drag it or press Shift + ${tall ? "↑ ↓" : "← →"} to choose the part${inFraming() ? ", and ↑ when it looks good" : ""}`);
  }
  $("full-status").textContent = text.join(" · ");
}

/** `by`: how far to move, as a share of what is cut off. It stops for a moment where it would be otherwise. */
function moveCut(by) {
  const shape = shapes();
  if (!cutsOff(shape)) return;
  if (!inFraming() && cards[current].data.decision === "approved") return say("This one is approved already. Undo that first, and then choose the part to keep.");
  const usual = usualCut(shape), before = cut ?? usual;
  const now = Math.min(Math.max(before + by, 0), 1);
  cut = Math.abs(now - usual) < 0.001 || (before - usual) * (now - usual) < 0 ? null : now;
  paintCut();
}

function cutWithKey(key) {
  const shape = shapes();
  const direction = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[key];
  if (shape && ["ArrowUp", "ArrowDown"].includes(key) === shape.tall) moveCut(direction / 12);
}

/** Tell the app before a decision about the same wallpaper gets there. */
function keepCut(id) {
  const card = cards.find(({ data }) => data.id === id);
  const moved = card && (card.data.cut ?? null) !== cut;
  if (inFraming()) { // the user chose another part and went on, or closed the picture
    if (!moved) return;
    [card.data.cut, card.data.centered] = [cut, centered];
    return act(() => frame([card]));
  }
  if (!card || card.data.decision === "approved" || !(moved || cutsOff(shapes()))) return; // also if the user has only seen it
  card.data.cut = cut;
  aim(card.node.querySelector("img"), card.data);
  changes += 1;
  const sent = sending.then(() => ask("/api/cut", { id, cut: card.data.cut }));
  sending = sent.catch(() => {});
  sent.catch((error) => say(error.message)).finally(() => { changes += 1; });
}

let drag = null; // {x, y, moved} while the mouse button is down
$("full").addEventListener("pointerdown", (event) => {
  drag = { x: event.clientX, y: event.clientY, moved: false };
  $("full").setPointerCapture(event.pointerId);
});
$("full").addEventListener("pointermove", (event) => {
  const shape = drag && shapes();
  if (!drag) return;
  if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 5) return;
  drag.moved = true;
  $("full").classList.add("moving");
  if (cutsOff(shape)) {
    const { tall, share, scale, width, height } = shape;
    const room = (1 - share) * scale * (tall ? height : width);
    moveCut((tall ? event.clientY - drag.y : event.clientX - drag.x) / room);
  }
  [drag.x, drag.y] = [event.clientX, event.clientY];
});
for (const end of ["pointerup", "pointercancel"]) {
  $("full").addEventListener(end, () => {
    if (end === "pointerup" && drag && !drag.moved && !inFraming()) closeFull();
    drag = null;
    $("full").classList.remove("moving");
  });
}
window.addEventListener("resize", () => { if (fullOf !== null) paintCut(); });

function closeFull() {
  if (fullOf === null) return;
  keepCut(fullOf);
  fullOf = null;
  $("full").hidden = $("shown").hidden = true;
  $("full").classList.remove("movable", "moving");
  $("full-picture").removeAttribute("src");
  $("preview").classList.remove("full", "loading");
  paintKeys();
  $("roll").focus();
}

function paintKeys() {
  $("space-hint").hidden = $("zoom-hint").hidden = fullOf !== null || inFraming();
  $("escape-does").textContent = fullOf === null || inFraming() ? "Close" : "Back";
  $("up-does").textContent = inFraming() ? "Looks good" : "Approve";
  $("down-does").textContent = inFraming() ? "Remove" : "Reject";
}

const goBack = () => (fullOf === null || inFraming() ? $("preview").close() : closeFull());
$("preview").addEventListener("cancel", (event) => { // Escape, if it did not come as a key
  event.preventDefault();
  goBack();
});
$("preview").addEventListener("close", () => {
  closeFull();
  waiting = false;
  cards[current]?.node.focus();
});

// ---------- The AI model ----------

const gigabytes = (bytes) => `${(bytes / 1e9).toFixed(1)} GB`;

function timeLeft(seconds) {
  if (seconds === null) return "";
  if (seconds < 90) return "about a minute left";
  const minutes = Math.round(seconds / 60);
  return minutes < 90 ? `about ${minutes} minutes left` : `about ${Math.round(minutes / 60)} hours left`;
}

function paintSetup() {
  const { state, step, size, there, free, problem, weak, tried, folder } = app.setup;
  const missing = size - there;
  const status = {
    none: "The model is not set up.",
    partly: missing ? `${gigabytes(there)} of ${gigabytes(size)} are here already.` : "Everything is downloaded.",
    ready: "The model is set up.",
    working: {
      downloading: `Downloading: ${gigabytes(there)} of ${gigabytes(size)}`,
      checking: "Checking what was downloaded earlier…",
      unpacking: "Unpacking…",
      testing: "Testing the model. This can take anywhere from half a minute to several minutes. You can keep using the app…",
      removing: "Removing the model…",
    }[step] || "Starting…",
  }[state];
  if ($("setup-status").textContent !== status) $("setup-status").textContent = status;
  $("setup-progress").hidden = !(state === "partly" || (state === "working" && missing > 0 && step !== "removing"));
  $("setup-progress").value = there / size;

  let detail = "";
  if (state === "working" && step === "downloading") {
    detail = [timeLeft(app.setup.seconds_left), "You can keep using the app. If you close it, the download waits until you continue it here."]
      .filter(Boolean).join(". ");
  } else if (state === "ready") {
    detail = "It starts by itself when a filter needs it. Choose the filters under Review.";
    if (tried) {
      detail = `It works${tried.card ? ` on the ${tried.card}` : ""}, and took ${tried.seconds} seconds for a question. ${tried.seconds > 2
        ? "With its filters on, new wallpapers may take a little longer to appear." : detail}`;
    }
  }
  $("setup-detail").textContent = capital(detail || " ").trim();
  $("setup-problem").textContent = weak ? `${weak} You can still use it here, but it takes its time: several minutes to start, and up to half a minute for each wallpaper. Everything else in the app works the same without it.`
    : problem || (app.setup.needs_program && state !== "ready"
      ? "First install llama.cpp, the program that runs the model. With Homebrew, that is: brew install llama.cpp" : "");

  $("setup-start").hidden = state === "ready" || state === "working";
  $("setup-start").textContent = weak ? `Set it up (${gigabytes(missing)})`
    : state === "partly" ? "Continue" : `Download and set up (${gigabytes(missing)})`;
  $("setup-pause").hidden = state !== "working" || step === "removing" || step === "unpacking";
  $("setup-test").hidden = state !== "ready";
  $("setup-remove").hidden = !(state === "partly" || (state === "ready" && app.setup.removable));
  $("setup-remove").textContent = state === "partly" ? "Delete what was downloaded" : "Remove the model";
  $("setup-space").textContent = missing ? `${gigabytes(missing + 150e6)} of free disk space. You have ${gigabytes(free)}.`
    : `${gigabytes(size)} of disk space, which it is using now.`;
  $("setup-program").hidden = app.setup.needs_program;
  $("setup-folder").textContent = folder;
}

$("open-model").addEventListener("click", () => show("model"));
$("setup-start").addEventListener("click", () => act(() => change("model", { action: app.setup.weak ? "anyway" : "start" })));
$("setup-pause").addEventListener("click", () => act(() => change("model", { action: "pause" })));
$("setup-test").addEventListener("click", () => act(() => change("model", { action: "test" })));
$("setup-remove").addEventListener("click", () => {
  if (confirm("Delete the model's files? You can download them again later. Your wallpapers and choices stay.")) {
    act(() => change("model", { action: "remove" }));
  }
});

// ---------- Statistics ----------

let statistics = null; // asked for again each time this page is opened

function paintStatistics() {
  if (!statistics) return;
  const { websites: sites, brands, least, too_few: tooFew } = statistics;
  const [decided, approved] = ["decided", "approved"].map((name) => sites.reduce((sum, site) => sum + site[name], 0));
  $("statistics-total").textContent = decided ? `You approved ${approved} of the ${decided} wallpapers you decided about, or ${percent({ decided, approved })}.`
    : "You have not decided about any wallpapers yet.";
  if (!decided) return $("rates").replaceChildren();
  // Both tables have the same scale, which ends just above the largest share
  const largest = Math.max(...[...sites, ...brands].map((one) => one.approved / one.decided));
  const end = [0.1, 0.25, 0.5, 1].find((step) => largest <= step);
  const about = document.createElement("p");
  about.className = "quiet";
  about.textContent = [
    brands.length ? "A car can count for more than one brand, such as a tuned Nissan." : `Brands appear here once you have decided about ${least} of their wallpapers.`,
    brands.length && tooFew ? `${tooFew} other ${tooFew === 1 ? "brand has" : "brands have"} fewer than ${least} decisions and ${tooFew === 1 ? "is" : "are"} left out.` : "",
  ].filter(Boolean).join(" ");
  $("rates").replaceChildren(rateTable("Websites", sites, end), ...(brands.length ? [rateTable("Brands", brands, end)] : []), about);
}

const percent = ({ decided, approved }) => {
  const share = 100 * approved / decided;
  return `${share && share < 10 ? share.toFixed(1) : Math.round(share)}%`;
};

function rateTable(title, rows, end) {
  const table = document.createElement("table");
  table.createCaption().textContent = title;
  const head = table.createTHead().insertRow();
  for (const text of [title.slice(0, -1), "", "Approved", ""]) {
    const cell = document.createElement(text ? "th" : "td");
    if (text) cell.scope = "col";
    cell.textContent = text;
    head.append(cell);
  }
  const scale = document.createElement("span");
  scale.className = "scale";
  scale.append(quiet("0%"), quiet(`${100 * end}%`));
  head.cells[1].append(scale);
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    line.title = `${row.name}: ${row.approved} approved and ${row.decided - row.approved} not`;
    line.insertCell().textContent = row.name;
    const bar = document.createElement("div"); // the number is in the next cell
    bar.className = "bar";
    bar.append(document.createElement("div"));
    bar.firstChild.style.width = `${(100 * row.approved) / row.decided / end}%`;
    line.insertCell().append(bar);
    line.insertCell().textContent = percent(row);
    line.insertCell().textContent = `${row.approved} of ${row.decided}`;
    line.cells[2].className = "share";
    line.cells[3].className = "of";
  }
  return table;
}

// ---------- Brands ----------

let brandChoice = { show: new Set(), hide: new Set() }; // in the dialog, until Done

function describeBrands() {
  const { brands: shown, hidden_brands: hidden } = app.settings;
  const names = app.brands.filter(({ id }) => shown.includes(id) && !hidden.includes(id)).map(({ name }) => name);
  if (!shown.length) return hidden.length ? `All brands except ${hidden.length}` : "All brands";
  return names.length > 3 ? `${names.length} brands` : names.join(", ") || "No brands";
}

function paintBrands() {
  const search = $("brand-search").value.trim().toLowerCase();
  $("brand-list").replaceChildren(...app.brands.filter(({ name }) => name.toLowerCase().includes(search)).map(({ id, name }) => {
    const row = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = name;
    const buttons = [["show", "Show"], ["hide", "Hide"]].map(([what, text]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = what;
      button.textContent = text;
      button.setAttribute("aria-label", `${text} ${name}`);
      button.addEventListener("click", () => {
        const on = !brandChoice[what].has(id);
        brandChoice.show.delete(id);
        brandChoice.hide.delete(id);
        if (on) brandChoice[what].add(id);
        paint();
      });
      return button;
    });
    const paint = () => buttons.forEach((button) => button.setAttribute("aria-pressed", brandChoice[button.className].has(id)));
    paint();
    row.append(label, ...buttons);
    return row;
  }));
}

$("open-brands").addEventListener("click", () => {
  if (!app.brands.length) return say("The list of brands is still being loaded.");
  brandChoice = { show: new Set(app.settings.brands), hide: new Set(app.settings.hidden_brands) };
  $("brand-search").value = "";
  paintBrands();
  $("brands").showModal();
  $("brand-search").focus();
});
$("brand-search").addEventListener("input", paintBrands);
$("brand-search").addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); }); // it would press Done
$("brands-clear").addEventListener("click", () => { brandChoice = { show: new Set(), hide: new Set() }; paintBrands(); });
$("brands-cancel").addEventListener("click", () => $("brands").close());
$("brands-form").addEventListener("submit", (event) => {
  event.preventDefault();
  $("brands").close();
  act(() => changeSettings({ brands: [...brandChoice.show], hidden_brands: [...brandChoice.hide] }));
});

// ---------- The user's own filters ----------

$("open-filters").addEventListener("click", () => {
  $("filter-error").textContent = "";
  paintedFilters = "";
  paintFilters();
  paintFilterHelp();
  $("filters").showModal();
  $("filter-words").focus();
});
$("filters-close").addEventListener("click", () => $("filters").close());
const DIALOGS = ["settings", "filters", "brands", "slideshow", "restore", "log", "welcome"];
let byKey = false; // whether the last button on the page itself was pressed with the keyboard
document.addEventListener("click", (event) => { if (!document.querySelector("dialog[open]")) byKey = event.detail === 0; }, true);
/** After a click, the focus goes back to the wallpapers, or Space would press the same button again. With the keyboard it stays where it was. */
function letGo() {
  if (byKey || document.querySelector("dialog[open]")) return;
  document.activeElement.blur();
  cards[current]?.node.focus({ preventScroll: true });
}
for (const id of DIALOGS) $(id).addEventListener("close", letGo);

const describe = ({ kind, keep, text }) => `${keep ? "Show only" : "Hide"} ${kind === "title" ? "titles with" : "pictures that show"} ${text}`;

let paintedFilters = "";
function paintFilters() {
  const now = JSON.stringify([app.filters, app.setup.state]);
  if (now === paintedFilters) return; // not every second, or a click could miss
  paintedFilters = now;
  $("no-filters").hidden = app.filters.length > 0;
  $("filter-list").replaceChildren(...app.filters.map((filter) => {
    const row = document.createElement("li");
    const label = document.createElement("label");
    label.className = "check";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = filter.used;
    box.addEventListener("change", () => changeFilters({ id: filter.id, used: box.checked }));
    label.append(box, ` ${describe(filter)}`);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove: ${describe(filter)}`);
    remove.addEventListener("click", () => changeFilters({ remove: filter.id }));
    const waits = filter.kind === "picture" && app.setup.state !== "ready";
    row.append(label, quiet(!filter.used ? "" : waits ? "needs the AI model" : `${filter.hidden} hidden`), remove);
    return row;
  }));
}

function paintFilterHelp() {
  const picture = $("filter-kind").value === "picture";
  $("filter-words").placeholder = picture ? "people" : "SUV, concept";
  $("filter-help").textContent = picture
    ? `${app.setup.state === "ready" ? "" : "This needs the AI model, which is not set up yet. "}Describe something that is plain to see, such as `
      + "“people”, “the inside of a car” or “the car from behind”. Vague words such as “a race car” catch too much. Hidden wallpapers are under Probably not."
    : "Separate several words with commas. Wallpapers that this hides are not even downloaded. Those from Wallhaven only have a number as their title.";
}
$("filter-kind").addEventListener("change", paintFilterHelp);

async function changeFilters(what) {
  $("filter-error").textContent = "";
  try {
    await change("filters", what);
    paintFilters();
    return true;
  } catch (error) {
    $("filter-error").textContent = error.message;
    return false;
  }
}

$("filter-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const add = { kind: $("filter-kind").value, keep: $("filter-keep").value === "keep", text: $("filter-words").value };
  if (await changeFilters({ add })) $("filter-words").value = "";
});

// ---------- Settings ----------

$("open-settings").addEventListener("click", () => act(() => openSettings()));
let removeKey = false;
async function openSettings(field) {
  if (!app || $("settings").open) return;
  await tellScreen(); // there may be another screen by now
  if ($("settings").open) return; // a double click
  $("folder-input").value = app.settings.folder;
  $("own-folder").hidden = !app.own_folder;
  $("existing-input").value = app.settings.existing;
  paintExisting();
  $("highest").checked = app.settings.highest;
  $("center").checked = app.settings.center;
  $("updates").checked = app.settings.updates;
  $("screen-automatic").textContent = `Automatic (${app.screen.largest.join(" × ")})`;
  $("screen-size").value = app.screen.chosen ? app.settings.screen.join("x") : "automatic";
  if ($("screen-size").selectedIndex < 0) $("screen-size").value = "custom";
  [$("screen-width").value, $("screen-height").value] = app.settings.screen;
  paintScreenChoice();
  $("settings-error").textContent = "";
  $("version").textContent = `Version ${app.version}`;
  $("report").href = `${$("report").href.split("&")[0]}&version=${app.version}`;
  removeKey = false;
  paintKey();
  $("settings").showModal();
  if (field) $(field).focus();
}
function paintExisting() {
  const { known, left } = app.existing;
  $("existing-found").textContent = left ? `${left} pictures are still to be looked at.` : known ? `It knows ${known} of them now.` : "";
}
function paintKey() {
  const saved = app.settings.has_alphacoders_key && !removeKey;
  $("alphacoders-key").value = "";
  $("alphacoders-key").placeholder = saved ? "A key is saved" : "";
  $("remove-key").hidden = !saved;
}
$("remove-key").addEventListener("click", () => { removeKey = true; paintKey(); });
/** The resolution makes no difference to what is downloaded while that is always the highest. */
function paintScreenChoice() {
  const custom = $("screen-size").value === "custom";
  $("screen-choice").disabled = $("highest").checked;
  $("screen-custom").hidden = !custom;
  for (const input of $("screen-custom").children) input.disabled = !custom; // a hidden one must not stop the form
  $("screen-help").textContent = $("highest").checked ? "Not needed while the highest resolution is always downloaded."
    : "Used to choose the version that fits best. Automatic takes the largest screen of this computer.";
}
$("highest").addEventListener("change", paintScreenChoice);
$("screen-size").addEventListener("change", () => {
  const size = $("screen-size").value, custom = size === "custom";
  if (!custom) [$("screen-width").value, $("screen-height").value] = size === "automatic" ? app.screen.largest : size.split("x"); // to start from
  paintScreenChoice();
  if (custom) $("screen-width").select();
});
$("use-own-folder").addEventListener("click", () => { $("folder-input").value = app.own_folder; });
$("settings-cancel").addEventListener("click", () => $("settings").close());
$("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const changes = { folder: $("folder-input").value.trim(), existing: $("existing-input").value.trim() || null, highest: $("highest").checked, center: $("center").checked, updates: $("updates").checked };
    if (!changes.highest) changes.screen = $("screen-size").value === "automatic" ? null : [Number($("screen-width").value), Number($("screen-height").value)];
    const key = $("alphacoders-key").value.trim();
    if (key || removeKey) changes.alphacoders_key = key || null;
    await changeSettings(changes);
    $("settings").close();
  } catch (error) {
    $("settings-error").textContent = error.message;
  }
});

// ---------- Slideshow ----------

const every = (minutes) => (minutes === 1 ? "minute" : minutes < 60 ? `${minutes} minutes` : minutes === 60 ? "hour" : minutes < 1440 ? `${minutes / 60} hours` : "day");

async function openSlideshow() {
  const now = await ask("/api/slideshow");
  paintSlideshow(now);
  $("slideshow-minutes").replaceChildren(...now.intervals.map((minutes) => new Option(every(minutes), minutes)));
  $("slideshow-minutes").value = now.intervals.includes(now.minutes) ? now.minutes : 60;
  $("slideshow-error").textContent = "";
  if (!$("slideshow").open) $("slideshow").showModal();
}

function paintSlideshow({ running, ours, folder, minutes, shuffle }) {
  $("slideshow-now").textContent = !running ? "Your desktop shows no slideshow now."
    : `Windows ${shuffle ? "shuffles" : "shows"} ${ours ? "your approved wallpapers" : folder || "pictures that you selected"} now, with a new one every ${every(minutes)}.`;
  $("slideshow-start").textContent = running && ours ? "Save" : "Start the slideshow";
}

$("open-slideshow").addEventListener("click", () => act(openSlideshow));
$("slideshow-close").addEventListener("click", () => $("slideshow").close());
$("slideshow-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    paintSlideshow(await ask("/api/slideshow", { minutes: Number($("slideshow-minutes").value) }));
    $("slideshow").close();
    say(`Windows now shuffles your approved wallpapers, with a new one every ${every(Number($("slideshow-minutes").value))}.`);
  } catch (error) {
    $("slideshow-error").textContent = error.message;
  }
});

// ---------- Backup and new versions ----------

const amount = (count, what) => `${count.toLocaleString("en")} ${what}${count === 1 ? "" : "s"}`;

$("backup").addEventListener("click", async (event) => {
  if (!app.window) return; // a browser downloads the file by itself
  event.preventDefault();
  if ($("backup").classList.contains("busy")) return; // the window that asks for the place is open
  $("backup").classList.add("busy");
  $("settings-error").textContent = "";
  try {
    const { saved } = await ask("/api/save-backup", {});
    if (saved) say(`Saved the backup as ${saved}.`);
  } catch (error) {
    $("settings-error").textContent = error.message;
  } finally {
    $("backup").classList.remove("busy");
  }
});
$("choose-backup").addEventListener("click", () => $("backup-file").click());
$("backup-file").addEventListener("change", async () => {
  const [file] = $("backup-file").files;
  $("backup-file").value = ""; // so that the same file can be chosen again
  if (!file) return;
  $("settings-error").textContent = "";
  $("choose-backup").disabled = true;
  $("choose-backup").textContent = "Checking the file…";
  try {
    const reply = await fetch("/api/restore", { method: "POST", headers: { "Content-Type": "application/zip" }, body: file });
    const found = await reply.json();
    if (!reply.ok) throw new Error(found.error);
    const made = new Date(found.made * 1000).toLocaleDateString("en", { dateStyle: "long" });
    $("restore-text").textContent = `This backup from ${made} has ${amount(found.decided, "decision")}, with ${found.approved} approved. `
      + `It replaces your settings and the ${amount(found.here, "decision")} that are here now. `
      + "Approved wallpapers that are not on this computer are downloaded again.";
    $("restore-close").hidden = true;
    $("restore-cancel").hidden = $("restore-now").hidden = false;
    $("settings").close();
    $("restore").showModal();
  } catch (error) {
    $("settings-error").textContent = error.message;
  } finally {
    $("choose-backup").disabled = false;
    $("choose-backup").textContent = "Restore a backup…";
  }
});
$("restore-cancel").addEventListener("click", () => $("restore").close());
$("restore-now").addEventListener("click", () => act(async () => {
  await ask("/api/restore-now", {});
  askToClose();
}));
/** The backup is put in place when the app starts. Decisions made before that would be lost, so this stays open. */
function askToClose() {
  $("restore-text").textContent = "The backup is ready. Close Concours and open it again to use it.";
  $("restore-cancel").hidden = $("restore-now").hidden = true;
  $("restore-close").hidden = !app.window;
  if (!$("restore").open) $("restore").showModal();
}
$("restore").addEventListener("cancel", (event) => { if ($("restore-now").hidden) event.preventDefault(); });
$("restore-close").addEventListener("click", () => act(() => ask("/api/close", {})));
$("update-now").addEventListener("click", () => act(async () => {
  app = await ask("/api/update", {});
  paint();
}));
$("update-skip").addEventListener("click", () => act(async () => {
  app = await ask("/api/settings", { skipped_update: app.update.version });
  paint();
}));

// ---------- Problems ----------

$("open-log").addEventListener("click", () => act(async () => {
  $("log-text").value = (await ask("/api/log")).text;
  $("log").showModal();
  $("log-text").scrollTop = $("log-text").scrollHeight; // the newest is at the end
}));
$("log-close").addEventListener("click", () => $("log").close());
$("log-copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("log-text").value);
  } catch { // not allowed in every window
    $("log-text").select();
    document.execCommand("copy");
  }
  say("Copied. You can paste it into your report.");
});

// ---------- The first start ----------

const ABOUT_WEBSITES = {
  wsupercars: "new and rare cars, mostly the manufacturers’ own pictures",
  "supercars.net": "galleries of new cars, cars for sale and motorsport",
  wallhaven: "added by its users: photos, but also art and game pictures",
};

let welcomed = false; // an answer from just before that may still be on its way
function openWelcome() {
  $("welcome-websites").replaceChildren(...app.websites.filter(({ ready }) => ready).map(({ name, title }) => {
    const label = document.createElement("label"), box = document.createElement("input"), text = document.createElement("span");
    label.className = "check";
    box.type = "checkbox";
    box.checked = true;
    box.dataset.name = name;
    text.append(title, " ", quiet(ABOUT_WEBSITES[name] ?? ""));
    label.append(box, text);
    return label;
  }));
  $("welcome-folder").value = app.settings.folder;
  $("welcome-error").textContent = "";
  $("welcome").showModal();
}
$("welcome").addEventListener("cancel", (event) => event.preventDefault()); // or the page would stay empty without a reason
$("welcome-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const boxes = [...$("welcome-websites").querySelectorAll("input")];
  if (!boxes.some(({ checked }) => checked)) {
    $("welcome-error").textContent = "Choose at least one website.";
    return;
  }
  const off = boxes.filter(({ checked }) => !checked).map(({ dataset }) => dataset.name);
  try {
    await changeSettings({ folder: $("welcome-folder").value.trim(), without: { review: off, hidden: off }, welcomed: true });
    welcomed = focusFirst = true;
    $("welcome").close();
  } catch (error) {
    $("welcome-error").textContent = error.message;
  }
});

// ---------- Buttons and keys ----------

/** Run an action and tell the user if it fails. */
async function act(action) {
  try {
    await action();
  } catch (error) {
    say(error.message);
  }
}

for (const button of $("views").children) button.addEventListener("click", () => show(button.dataset.view));
$("next").addEventListener("click", () => act(nextPage));
$("skip-others").addEventListener("click", () => act(skipOthers));
$("frame-all").addEventListener("click", () => act(frameAll));
for (const [id, name] of [["hide-white", "hide_white"], ["only-wide", "only_wide"], ["hide-renders", "hide_renders"], ["only-photos", "only_photos"], ["likely-first", "likely_first"]]) {
  $(id).addEventListener("change", (event) => {
    letGo();
    if (event.target.checked && ["hide_renders", "only_photos"].includes(name) && app.setup.state !== "ready") {
      event.target.checked = false;
      show("model");
      return say("This filter needs the AI model. You can set it up here.");
    }
    act(() => changeSettings({ [name]: event.target.checked }));
  });
}
$("open-folder").addEventListener("click", () => act(() => ask("/api/open-folder", {})));
$("retry").addEventListener("click", () => act(async () => { await ask("/api/retry", {}); emptyPage(); }));
$("end-button").addEventListener("click", () => act(async () => {
  await ask("/api/carry-on", {});
  await update();
}));
$("preview-approve").addEventListener("click", () => act(() => decideCurrent("approved")));
$("preview-reject").addEventListener("click", () => act(() => decideCurrent("rejected")));
$("preview-skip").addEventListener("click", () => act(skipOrForward));
$("preview-close").addEventListener("click", goBack);

const keys = {
  a: () => decideCurrent("approved"),
  x: () => decideCurrent("rejected"),
  s: () => (inPages() ? decideCurrent("skipped") : say("Cars can only be skipped while you review them.")),
  "shift s": skipOthers,
  u: undo,
  n: nextPage,
  " ": openPreview,
  Enter: () => $("preview").open || openPreview(),
  F11: () => ask("/api/full-screen", {}),
  ArrowLeft: () => moveTo(current - 1),
  ArrowRight: () => moveTo(current + 1),
  ArrowUp: () => moveRow(-1),
  ArrowDown: () => moveRow(1),
};
const previewKeys = {
  ...keys,
  n: undefined, // these two would decide about wallpapers that are not on the screen
  "shift s": undefined,
  s: undefined, // → does this here
  " ": openFull,
  Escape: goBack,
  ArrowUp: keys.a,
  ArrowDown: keys.x,
  ArrowLeft: () => (current ? moveTo(current - 1) : say("This is the first one.")),
  ArrowRight: skipOrForward,
};

document.addEventListener("keydown", (event) => {
  if (zoomWithKey(event)) return;
  if (event.ctrlKey || event.metaKey || event.altKey || DIALOGS.some((id) => $(id).open)) return;
  if (event.target.closest("select, input:not([type=checkbox])")) return;
  let key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
  if (key === "s" && event.shiftKey) key = "shift s";
  if (event.shiftKey && key.startsWith("Arrow") && fullOf !== null) { // and never a decision, also if there is nothing to move
    event.preventDefault();
    return cutWithKey(key);
  }
  if ((key === " " || key === "Enter") && event.target.closest("button, a, input")) return;
  const action = ($("preview").open ? previewKeys : keys)[key];
  if (!action || (key === "F11" && !app?.window)) return; // a browser has its own full screen
  if (!inList() && key !== "F11") return;
  event.preventDefault();
  const moves = $("preview").open ? (canSkip() ? ["ArrowLeft"] : ["ArrowLeft", "ArrowRight"]) : ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];
  if (event.repeat && !moves.includes(key)) return; // holding a key down must not decide about several wallpapers
  act(action);
});

/** Look for news every second, and more often while the user waits for wallpapers. */
async function watch() {
  if (!document.hidden) await update();
  const waiting = view === "review" && app?.loading === "working" && cards.length < app.batch;
  setTimeout(watch, waiting ? 250 : 1000);
}
watch();
