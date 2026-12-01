import {actionLabel, offeredMoves, remainingMs, terminalCommands} from "./state.mjs";

const ranks = {A: "Ace", K: "King", Q: "Queen", J: "Jack", T: "Ten"};
const suits = {c: ["♣", "clubs"], d: ["♦", "diamonds"], h: ["♥", "hearts"], s: ["♠", "spades"]};
const streets = {preflop: "Preflop", flop: "Flop", turn: "Turn", river: "River",
  showdown: "Showdown", finished: "Hand settled"};
const connectionLabels = {
  idle: "Disconnected", connecting: "Connecting", authenticating: "Authenticating",
  connected: "Connected", reconnecting: "Reconnecting", replaced: "Session replaced",
  unauthorized: "Session expired", offline: "Offline", protocol: "Synchronization unavailable",
};
const connectionNotices = {
  replaced: "This seat is open in another tab. Reconnect here only if you want to take it back.",
  unauthorized: "This session is no longer valid. Leave the table to start again.",
};
const lifecycleLabels = {
  waiting: "Waiting room", awaiting_players: "Table forming", active: "Hand in play",
  paused: "Hand paused", between_hands: "Between hands", complete: "Match complete",
};
const cardGroups = new WeakMap();
const historyMoves = {check: "checked", call: "called", bet: "bet", raise: "raised", fold: "folded", all_in: "went all in"};
let renderedHistoryHand = null;
let renderedHistoryCount = 0;
let renderedCardHand = null;

export const byId = id => document.getElementById(id);
function text(id, value) {
  const node = byId(id);
  if (node.textContent !== value) node.textContent = value;
}

function card(value, kind) {
  const node = document.createElement("span");
  node.className = `card ${kind}`;
  if (kind === "empty") {
    node.setAttribute("aria-hidden", "true");
    return node;
  }
  node.setAttribute("role", "img");
  if (kind === "back") {
    node.setAttribute("aria-label", "Face-down card");
    return node;
  }
  const [rank, suit] = value;
  node.setAttribute("aria-label", `${ranks[rank] ?? rank} of ${suits[suit][1]}`);
  if ("dh".includes(suit)) node.classList.add("red");
  const corner = document.createElement("span");
  corner.textContent = rank === "T" ? "10" : rank;
  const symbol = document.createElement("span");
  symbol.className = "suit";
  symbol.textContent = suits[suit][0];
  node.append(corner, symbol);
  return node;
}

function updateCards(id, values, slots, hiddenStyle) {
  const group = byId(id);
  const signature = values.join(",");
  if (group.childElementCount === slots && cardGroups.get(group) === signature) return;
  const previous = cardGroups.get(group)?.split(",") ?? [];
  const old = [...group.children];
  group.replaceChildren(...Array.from({length: slots}, (_, i) => {
    if (old[i] && previous[i] === (values[i] ?? "")) return old[i];
    const node = card(values[i], values[i] ? "face" : hiddenStyle);
    if (values[i] || hiddenStyle === "back" && !previous.length) {
      node.classList.add(id === "board" ? "board-in" : "deal-in");
      node.style.animationDelay = `${id === "board"
        ? previous.some(Boolean) ? 0 : [0, 110, 220, 650, 1050][i]
        : i * 130}ms`;
    }
    return node;
  }));
  cardGroups.set(group, signature);
}

function markers(view, seat, acting) {
  const indicators = [];
  if (view.button === seat) indicators.push("Dealer");
  if (view.phase === "preflop" && !view.match_result) {
    indicators.push(view.button === seat ? "Small blind seat" : "Big blind seat");
  }
  if (acting) indicators.push("Acting");
  if (view.ready_seats[seat]) indicators.push("Ready");
  return indicators.join(" · ");
}

function handResult(view) {
  const winning = view.result?.best_hands?.[view.result.winner];
  const handName = winning?.category.toLowerCase();
  if (view.match_result) {
    const {reason, winner} = view.match_result;
    if (reason === "forfeit") return [
      `Player ${winner} wins the match by forfeit`,
      view.result ? "The last hand had already settled." : "Hand interrupted. The outstanding pot remains unawarded.",
    ];
    if (reason === "both_absent") return [
      "Match closed without a winner",
      view.result ? "Both players were absent after the last hand settled." :
        "Both players were absent. The interrupted hand’s pot remains unawarded.",
    ];
    if (reason === "engine") return [`Player ${winner} wins the match`, handName
      ? `The last hand won with ${handName === "pair" || handName === "straight" || handName === "flush" || handName === "full house" || handName === "royal flush" ? "a " : ""}${handName}. Highlighted cards show the best five.`
      : "The match has ended."];
    return ["Match closed", "The server ended the match before it could continue."];
  }
  if (view.result?.kind === "fold_win") return [`Player ${view.result.winner} wins by fold`, "The hand is settled."];
  if (view.result?.kind === "showdown_tie") return ["Showdown tie", view.result.best_hands
    ? `Both players have ${view.result.best_hands.A.category.toLowerCase()}. Highlighted cards show your best five.` : "The pot was split."];
  if (view.result?.kind === "showdown_win") return [winning
    ? `Player ${view.result.winner} wins with ${winning.category}` : `Player ${view.result.winner} wins at showdown`, winning
    ? "Highlighted cards show the winning five." : "The hand is settled."];
  return null;
}

function historyLabel(event) {
  const {seat, kind, amount, pot, winner} = event;
  switch (kind) {
    case "hand_started": return [`Player ${event.dealer} started as dealer`];
    case "blind_posted": return [`Player ${seat} posted the ${event.blind} blind`, `${amount} chips paid · Pot ${pot}`];
    case "uncalled_refunded": return [`Player ${seat} received ${amount} uncalled chips`, `Pot ${pot}`];
    case "action": return [
      `Player ${seat} ${historyMoves[event.action]}${event.automatic ? " (automatic)" : ""}`,
      `${amount ? `${amount} chips paid · ` : ""}Pot ${pot}`,
    ];
    case "board_revealed": return [`${streets[event.street]} revealed`, event.cards.map(([rank, suit]) => `${ranks[rank] ?? rank} of ${suits[suit][1]}`).join(", ")];
    case "hand_settled": return [
      winner ? `Player ${winner} won ${event.outcome === "fold" ? "by fold" : "at showdown"}` : "Showdown tie",
      `${pot} chips awarded · Player A +${event.payout_a} · Player B +${event.payout_b}`,
    ];
    case "match_ended": return [
      winner ? `Player ${winner} won the match${event.reason === "forfeit" ? " by forfeit" : ""}` : "Match closed without a winner",
      pot ? `${pot} chips remain unawarded` : "",
    ];
  }
}

function renderHistory(view, status) {
  const history = view?.action_history;
  const panel = byId("action-history");
  const region = byId("history-scroll");
  panel.hidden = !history;
  if (!history || renderedHistoryHand !== view.hand_id) {
    if (renderedHistoryHand !== null) region.replaceChildren();
    renderedHistoryHand = history ? view.hand_id : null;
    renderedHistoryCount = 0;
    region.scrollTop = 0;
  }
  if (!history) {
    text("history-title", "Action history");
    return;
  }
  text("history-title", `Action history · Hand ${view.hand_id}`);
  byId("history-status").hidden = status === "connected";
  for (const event of history.slice(renderedHistoryCount)) {
    let group = region.lastElementChild;
    if (group?.dataset.street !== event.street) {
      group = document.createElement("section");
      group.className = "history-street";
      group.dataset.street = event.street;
      const heading = document.createElement("h3");
      heading.textContent = streets[event.street];
      const list = document.createElement("ol");
      list.setAttribute("role", "list");
      group.append(heading, list);
      region.append(group);
    }
    const entry = document.createElement("li");
    const [label, detail] = historyLabel(event);
    entry.textContent = label;
    if (detail) {
      const meta = document.createElement("span");
      meta.className = "history-meta";
      meta.textContent = ` · ${detail}`;
      entry.append(meta);
    }
    group.lastElementChild.append(entry);
  }
  renderedHistoryCount = history.length;
}

const signedChips = value => value > 0 ? `+${value}` : String(value);

function renderMatchHistory(view, status) {
  const stats = view?.match_statistics;
  const list = byId("match-hands");
  const scroll = byId("match-scroll");
  byId("match-history").hidden = !stats;
  if (!stats) {
    if (list.childElementCount) list.replaceChildren();
    scroll.scrollTop = 0;
    for (const detail of byId("match-score").querySelectorAll("dd")) detail.textContent = "";
    return;
  }
  const seat = view.seat, opponent = seat === "A" ? "B" : "A";
  byId("match-history-status").hidden = status === "connected";
  byId("match-retention").hidden = stats.evicted === 0;
  byId("match-empty").hidden = stats.completed !== 0;
  scroll.hidden = stats.retained === 0;
  text("match-completed", String(stats.completed));
  text("match-your-wins", String(stats.wins[seat]));
  text("match-opponent-wins", String(stats.wins[opponent]));
  text("match-ties", String(stats.ties));
  text("match-net", signedChips(stats.net[seat]));
  text("match-largest", String(stats.largest_pot));
  const first = view.completed_hands[0]?.hand_id;
  if (first === undefined || Number(list.lastElementChild?.dataset.hand) === stats.completed) return;
  while (list.firstElementChild && Number(list.firstElementChild.dataset.hand) < first) list.firstElementChild.remove();
  const last = Number(list.lastElementChild?.dataset.hand ?? 0);
  for (const hand of view.completed_hands) {
    if (hand.hand_id <= last) continue;
    const row = document.createElement("li");
    row.dataset.hand = hand.hand_id;
    const heading = document.createElement("strong");
    const result = hand.winner === null ? "Split pot" : `${hand.winner === seat ? "You" : "Opponent"} won ${hand.outcome === "fold" ? "by fold" : "at showdown"}`;
    heading.textContent = `Hand ${hand.hand_id} · ${result}${hand.automatic ? " (automatic fold)" : ""}`;
    const detail = document.createElement("span");
    detail.className = "history-meta";
    detail.textContent = `Dealer ${hand.dealer} · ${hand.pot} chips awarded · Your net ${signedChips(hand.net[seat])}`;
    const refunded = ["A", "B"].filter(player => hand.refunds?.[player])
      .map(player => `${hand.refunds[player]} uncalled chips returned to Player ${player}`);
    if (refunded.length) detail.textContent += ` · ${refunded.join(" · ")}`;
    row.append(heading, detail);
    if (hand.board.length) {
      const board = document.createElement("span");
      board.className = "history-meta";
      board.textContent = hand.board.map(([rank, suit]) => `${ranks[rank] ?? rank} of ${suits[suit][1]}`).join(", ");
      row.append(board);
    }
    list.append(row);
  }
}

export function renderTable(state) {
  const {session, snapshot: view, status, pending, recovering} = state;
  renderHistory(session ? view : null, status);
  renderMatchHistory(session ? view : null, status);
  byId("landing").hidden = Boolean(session);
  byId("game").hidden = !session;
  byId("connection-label").hidden = !session;
  const connectionNotice = status === "offline" && !view?.match_result
    ? navigator.onLine === false
      ? "The browser reports that it is offline. Reconnect to your network first."
      : "The server is unreachable. Reconnect to check your seat."
    : connectionNotices[status];
  text("notice", (session && connectionNotice) || state.notice);
  if (!session) {
    for (const id of ["announcements", "automatic", "room-code", "game-title", "game-meta",
      "result-title", "result-detail", "release-status", "release-countdown", "action-status",
      "connection-label", "lifecycle", "turn-status", "turn-clock", "presence", "grace-a", "grace-b",
      "your-stack", "opponent-stack", "your-markers", "opponent-markers", "pot"]) text(id, "");
    byId("result").hidden = true;
    byId("room-release").hidden = true;
    byId("turn-progress").value = 0;
    for (const id of ["board", "your-cards", "opponent-cards"]) byId(id).replaceChildren();
    return;
  }

  text("connection-label", connectionLabels[status]);
  text("room-code", session.room_code);
  text("game-meta", view?.bet_increment !== undefined
    ? `PLAYER ${session.seat} · 5 / 10 BLINDS · PDF RULES`
    : view?.wager_limits ? `PLAYER ${session.seat} · ${session.bet_unit / 2} / ${session.bet_unit} BLINDS · STACK % WAGERS`
      : `PLAYER ${session.seat} · BET UNIT ${session.bet_unit}`);
  const retry = ["offline", "replaced", "protocol"].includes(status);
  byId("reconnect").hidden = !retry;
  const hasHand = Boolean(view?.hand_id);
  byId("waiting").hidden = hasHand;
  byId("table-layout").hidden = !hasHand;
  if (!hasHand) {
    text("game-title", "Private table");
    const waiting = byId("waiting");
    const waitingForOpponent = status === "connected" && view;
    waiting.querySelector("h2").textContent = waitingForOpponent ? "Waiting for opponent" : connectionLabels[status];
    waiting.querySelector("p").textContent = waitingForOpponent
      ? "Share the room code. On this device, join from a separately opened tab or browser profile. The first turn starts when both players connect."
      : status === "unauthorized" ? "Leave this table to clear the expired session." : "Room status will update when this seat reconnects.";
    text("announcements", waitingForOpponent ? "Waiting for opponent." : "");
    return;
  }

  const opponent = view.seat === "A" ? "B" : "A";
  if (renderedCardHand !== view.hand_id) {
    renderedCardHand = view.hand_id;
    for (const id of ["your-cards", "opponent-cards", "board"]) {
      cardGroups.delete(byId(id));
      byId(id).replaceChildren();
    }
  }
  const actor = status === "connected" && view.lifecycle === "active" ? view.actor : null;
  text("game-title", `Hand ${view.hand_id} · ${streets[view.phase]}`);
  text("your-name", `You · Player ${view.seat}`);
  text("opponent-name", `Opponent · Player ${opponent}`);
  text("your-markers", markers(view, view.seat, actor === view.seat));
  text("opponent-markers", markers(view, opponent, actor === opponent));
  text("your-stack", `${view.stacks[view.seat]} chips`);
  text("opponent-stack", `${view.stacks[opponent]} chips`);
  text("pot", `${view.pot} chips`);
  byId("you").classList.toggle("acting", actor === view.seat);
  byId("opponent").classList.toggle("acting", actor === opponent);
  updateCards("your-cards", view.own_hole_cards, 2, "empty");
  const revealed = view.result?.showdown_hole_cards?.[opponent] ?? [];
  updateCards("opponent-cards", revealed, 2, "back");
  updateCards("board", view.board, 5, "empty");
  const winner = view.result?.winner;
  const shown = view.result?.best_hands;
  byId("you").classList.toggle("winner", Boolean(winner && winner === view.seat));
  byId("opponent").classList.toggle("winner", Boolean(winner && winner === opponent));
  for (const [id, selected] of [["your-cards", !winner || winner === view.seat ? shown?.[view.seat]?.cards : []],
    ["opponent-cards", winner === opponent ? shown?.[opponent]?.cards : []],
    ["board", shown?.[winner ?? view.seat]?.cards]]) {
    const evidence = new Set(selected ?? []);
    for (const [index, node] of [...byId(id).children].entries()) {
      const value = id === "board" ? view.board[index] : id === "your-cards" ? view.own_hole_cards[index] : revealed[index];
      node.classList.toggle("winning-card", Boolean(value && evidence.has(value)));
    }
  }

  const terminal = Boolean(view.match_result);
  const authoritative = status === "connected" || terminal;
  text("lifecycle", authoritative ? lifecycleLabels[view.lifecycle] : "Last known table");
  const turn = {
    awaiting_players: "Waiting for both players",
    active: view.actor === view.seat ? "Your turn" : `Player ${view.actor}’s turn`,
    paused: "Waiting for reconnection",
    between_hands: "Ready for the next hand",
    complete: "Play has ended",
  }[view.lifecycle];
  text("turn-status", status === "connected" || terminal ? turn : connectionLabels[status]);
  byId("presence").hidden = terminal;
  text("presence", !authoritative ? "Current opponent status is unknown." :
    view.presence[opponent] ? "Opponent connected" : "Opponent disconnected");
  if (authoritative) {
    const automatic = view.last_automatic_action;
    text("automatic", automatic
      ? `Player ${automatic.seat} timed out. The server applied ${automatic.action}.` : "");
  }

  const result = handResult(view);
  byId("result").hidden = !result;
  if (result) {
    text("result-title", result[0]);
    const lastHand = terminal && view.result
      ? view.result.winner ? ` Player ${view.result.winner} won the last hand.` : " The last hand was a tie."
      : "";
    text("result-detail", result[1] + lastHand);
  }
  const release = view.room_release;
  byId("room-release").hidden = !release;
  if (release) {
    const allowed = terminalCommands(view, status === "connected", state.terminalPending);
    byId("acknowledge-result").disabled = !allowed.includes("acknowledge_result");
    byId("release-room").disabled = !allowed.includes("release_room");
    const mine = release.acknowledged[view.seat] ? "You acknowledged." : "Acknowledge to confirm you saw the result.";
    const theirs = release.acknowledged[opponent] ? "Opponent acknowledged." : "Opponent acknowledgment pending.";
    const availability = state.terminalPending === "release_room" ? "Confirming room release…" :
      status !== "connected" ? "Reconnect to use the room controls." :
        release.eligible ? "The room can be released." : "Room release is unavailable.";
    text("release-status", `${mine} ${theirs} ${availability}`);
  }
  const presence = view.presence[opponent] ? "Opponent connected." : "Opponent disconnected.";
  text("announcements", terminal ? result[0] : status !== "connected" ? "" :
    `${presence} ${result?.[0] ?? turn}`);
  const moves = offeredMoves(view, status === "connected", pending, recovering);
  text("action-status", pending ? "Waiting for server confirmation…" : recovering ? "Synchronizing…" :
    terminal ? "This match is complete." : view.ready_seats[view.seat] ? "Waiting for the other player to Ready." :
      moves.length ? "Choose an available action." : "Actions are unavailable.");
  for (const button of byId("actions").querySelectorAll("[data-action]")) {
    const move = button.dataset.action;
    button.disabled = !moves.includes(move);
    button.hidden = move === "ready" ? !view.result || terminal :
      move === "all_in" && !view.wager_limits || view.lifecycle === "between_hands" || terminal;
    button.textContent = actionLabel(move, view);
  }
  renderTimers(state, performance.now());
}

export function renderTimers({snapshot: view, sampledAt, status}, now) {
  const release = view?.room_release;
  const retention = status === "connected" && release && !release.eligible && release.remaining_ms > 0;
  byId("release-countdown").hidden = !retention;
  if (retention) {
    const seconds = Math.ceil(remainingMs(release.remaining_ms, sampledAt, now) / 1000);
    text("release-countdown", seconds ? `One-seat retention: ${seconds}s` : "Checking release availability…");
  }
  const clock = view?.turn_clock;
  const show = status === "connected" && clock && !view.match_result && clock.status !== "inactive";
  byId("turn-clock").hidden = !show;
  byId("turn-progress").hidden = !show;
  if (show) {
    const remaining = remainingMs(clock.remaining_ms, sampledAt, now, clock.status === "running");
    const seconds = Math.ceil(remaining / 1000);
    byId("turn-progress").value = remaining;
    text("turn-clock", `${seconds}s${clock.status === "paused" ? " · paused" : ""}`);
  }
  const grace = status !== "connected" || view?.match_result ? null : view?.disconnect_grace;
  byId("grace").hidden = !grace || !(grace.A || grace.B);
  for (const seat of ["A", "B"]) {
    const entry = grace?.[seat], id = `grace-${seat.toLowerCase()}`;
    byId(id).hidden = !entry;
    if (entry) text(id, `Player ${seat} can return for ${Math.ceil(remainingMs(entry.remaining_ms, sampledAt, now) / 1000)}s`);
  }
}
