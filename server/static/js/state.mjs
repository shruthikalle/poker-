const seats = ["A", "B"];
export const moves = ["fold", "check", "call", "bet", "raise", "all_in"];
const phases = ["preflop", "flop", "turn", "river", "showdown", "finished"];
const handCategories = ["Royal Flush", "Straight Flush", "Four of a Kind", "Full House", "Flush", "Straight", "Three of a Kind", "Two Pair", "Pair", "High Card"];
const historyStreets = phases.slice(0, 4);
const historyFields = {
  hand_started: ["dealer"],
  blind_posted: ["seat", "blind", "amount", "pot"],
  action: ["seat", "action", "amount", "pot", "automatic"],
  uncalled_refunded: ["seat", "amount", "pot"],
  board_revealed: ["cards"],
  hand_settled: ["outcome", "winner", "pot", "payout_a", "payout_b"],
  match_ended: ["reason", "winner", "pot"],
};
const lifecycles = ["waiting", "awaiting_players", "active", "paused", "between_hands", "complete"];
const cardPattern = /^[2-9TJQKA][cdhs]$/;
const idPattern = /^[A-Za-z0-9_-]{1,64}$/;
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const count = value => Number.isSafeInteger(value) && value >= 0;
const positive = value => count(value) && value > 0;
const seatOrNull = value => value === null || seats.includes(value);
const pair = (value, check) => record(value) && seats.every(seat => check(value[seat]));
const signed = Number.isSafeInteger;
const seatValues = (value, check) => pair(value, check) && Object.keys(value).length === 2;
const cards = (value, min, max = min) =>
  Array.isArray(value) && value.length >= min && value.length <= max &&
  value.every(card => typeof card === "string" && cardPattern.test(card));
export const validUnit = unit => count(unit) && unit >= 2 && unit <= 20 && unit % 2 === 0;

function validResult(result) {
  if (result === null) return true;
  if (!record(result)) return false;
  if (result.kind === "showdown_tie") return result.winner === null;
  return ["showdown_win", "fold_win"].includes(result.kind) && seats.includes(result.winner);
}

function validHistoryEvent(event, street) {
  const {kind, seat, amount, pot, winner} = event;
  if (typeof kind !== "string" || !Object.hasOwn(historyFields, kind)) return false;
  const fields = historyFields[kind];
  if (Object.keys(event).length !== 4 + fields.length || !fields.every(key => Object.hasOwn(event, key))) return false;
  switch (kind) {
    case "hand_started":
      return street === 0 && seats.includes(event.dealer);
    case "blind_posted":
      return street === 0 && seats.includes(seat) && ["small", "big"].includes(event.blind) && positive(amount) && count(pot) && pot >= amount;
    case "action":
      return seats.includes(seat) && moves.includes(event.action) && count(amount) && count(pot) && pot >= amount &&
        (event.action === "fold" || event.action === "check" ? amount === 0 : amount > 0) &&
        typeof event.automatic === "boolean" && (!event.automatic || ["fold", "check"].includes(event.action));
    case "board_revealed":
      return street > 0 && cards(event.cards, street === 1 ? 3 : 1);
    case "uncalled_refunded":
      return seats.includes(seat) && positive(amount) && count(pot);
    case "hand_settled":
      return (event.outcome === "showdown" ? street === 3 && seatOrNull(winner) : event.outcome === "fold" && seats.includes(winner)) &&
        count(event.payout_a) && count(event.payout_b) && positive(pot) && event.payout_a + event.payout_b === pot;
    case "match_ended":
      return count(pot) && (["engine", "forfeit"].includes(event.reason) ? seats.includes(winner) :
        ["both_absent", "closed"].includes(event.reason) && winner === null);
  }
}

function validHistory(history, frame) {
  if (!Array.isArray(history) || history.length < 3 ||
      history.length > (frame.wager_limits ? 32 : 31)) return false;
  let latestRevision = 0, latestStreet = 0;
  let refundSeen = false;
  const board = [];
  for (const [index, event] of history.entries()) {
    if (!record(event) || event.seq !== index + 1 || !positive(event.revision) ||
        event.revision < latestRevision || event.revision > frame.revision) return false;
    const street = historyStreets.indexOf(event.street);
    if (street < latestStreet || !validHistoryEvent(event, street)) return false;
    if (event.kind === "uncalled_refunded") {
      const previous = history[index - 1];
      if (!frame.wager_limits || refundSeen || previous?.kind !== "action" ||
          previous.revision !== event.revision || previous.street !== event.street ||
          previous.pot !== event.pot + event.amount) return false;
      refundSeen = true;
    }
    latestRevision = event.revision;
    latestStreet = street;
    if (event.kind === "board_revealed") board.push(...event.cards);
  }
  const [start, small, big] = history;
  return start.kind === "hand_started" && start.dealer === frame.button &&
    small.kind === "blind_posted" && small.blind === "small" && small.seat === start.dealer &&
    big.kind === "blind_posted" && big.blind === "big" && big.seat !== start.dealer &&
    board.length === frame.board.length && board.every((card, index) => card === frame.board[index]);
}

function validArchive(frame) {
  const {completed_hands: hands, match_statistics: stats} = frame;
  if (hands === undefined && stats === undefined) return true;
  if (!Array.isArray(hands) || !record(stats) || !seatValues(stats.wins, count) ||
      !seatValues(stats.net, signed) || stats.net.A + stats.net.B !== 0) return false;
  const counters = ["completed", "ties", "showdowns", "folds", "automatic_folds", "largest_pot", "retained", "evicted"];
  if (Object.keys(stats).length !== counters.length + 2 || !counters.every(key => count(stats[key])) ||
      stats.completed !== stats.wins.A + stats.wins.B + stats.ties || stats.completed !== stats.showdowns + stats.folds ||
      stats.ties > stats.showdowns || stats.automatic_folds > stats.folds ||
      stats.retained !== Math.min(stats.completed, 50) || stats.retained !== hands.length || stats.evicted + stats.retained !== stats.completed) return false;
  return hands.every((hand, index) => {
    if (!record(hand) || Object.keys(hand).length !== (frame.wager_limits ? 14 : 13) ||
        (frame.wager_limits
          ? !seatValues(hand.refunds, count) || Boolean(hand.refunds.A && hand.refunds.B)
          : Object.hasOwn(hand, "refunds")) ||
        hand.hand_id !== stats.evicted + index + 1 || hand.hand_id > frame.hand_id ||
        !positive(hand.revision) || hand.revision > frame.revision || (index && hand.revision <= hands[index - 1].revision) ||
        !seats.includes(hand.dealer) || !historyStreets.includes(hand.street) || typeof hand.automatic !== "boolean" ||
        !positive(hand.pot) || hand.pot > stats.largest_pot || !seatValues(hand.payouts, count) || hand.payouts.A + hand.payouts.B !== hand.pot ||
        !seatValues(hand.starting_stacks, count) || !seatValues(hand.ending_stacks, count) ||
        !seatValues(hand.net, signed) || hand.net.A + hand.net.B !== 0 ||
        !seats.every(seat => hand.ending_stacks[seat] - hand.starting_stacks[seat] === hand.net[seat])) return false;
    const revealed = [0, 3, 4, 5][historyStreets.indexOf(hand.street)];
    return cards(hand.board, revealed) && (hand.outcome === "showdown"
      ? hand.street === "river" && seatOrNull(hand.winner) && !hand.automatic
      : hand.outcome === "fold" && seats.includes(hand.winner));
  });
}

export function readSnapshot(frame, seat) {
  if (!record(frame) || frame.type !== "snapshot" || frame.seat !== seat ||
      !validUnit(frame.bet_unit) || !count(frame.revision) || !count(frame.lifecycle_revision) ||
      !lifecycles.includes(frame.lifecycle) || !pair(frame.presence, value => typeof value === "boolean") ||
      !record(frame.turn_clock) || !["inactive", "paused", "running"].includes(frame.turn_clock.status) ||
      !seatOrNull(frame.turn_clock.acting_player) ||
      (frame.turn_clock.status === "inactive"
        ? frame.turn_clock.remaining_ms !== null || frame.turn_clock.acting_player !== null
        : !count(frame.turn_clock.remaining_ms) || !seats.includes(frame.turn_clock.acting_player)) ||
      !pair(frame.disconnect_grace, value => value === null || (record(value) && count(value.remaining_ms)))) {
    return null;
  }
  const terminal = frame.match_result;
  if (frame.lifecycle === "complete") {
    if (!record(terminal) || !["engine", "forfeit", "both_absent", "engine_error"].includes(terminal.reason) ||
        (["engine", "forfeit"].includes(terminal.reason)
          ? !seats.includes(terminal.winner) : terminal.winner !== null)) return null;
  } else if (terminal !== null) return null;
  const release = frame.room_release;
  if (release !== undefined && (!terminal || !record(release) ||
      !pair(release.acknowledged, value => typeof value === "boolean") ||
      typeof release.eligible !== "boolean" || !count(release.remaining_ms) ||
      release.remaining_ms > 60_000 || release.eligible !== (
        (release.acknowledged.A && release.acknowledged.B) ||
        ((release.acknowledged.A || release.acknowledged.B) && release.remaining_ms === 0)
      ))) return null;
  const automatic = frame.last_automatic_action;
  if (automatic !== null && (!record(automatic) || !positive(automatic.hand_id) ||
      !seats.includes(automatic.seat) || !["fold", "check"].includes(automatic.action) ||
      automatic.source !== "server" || automatic.reason !== "turn_timeout")) return null;
  if (frame.status === "waiting") {
    return frame.lifecycle === "waiting" && frame.revision === 0 && frame.hand_id === undefined &&
      frame.action_history === undefined && frame.completed_hands === undefined && frame.match_statistics === undefined ? frame : null;
  }
  if (frame.status !== "ready" || frame.lifecycle === "waiting" || !positive(frame.hand_id) ||
      !phases.includes(frame.phase) || !seats.includes(frame.button) || !seatOrNull(frame.actor) ||
      !pair(frame.stacks, count) || !pair(frame.contributions, count) || !count(frame.pot) ||
      !count(frame.raise_count) || !cards(frame.board, 0, 5) || !cards(frame.own_hole_cards, 2) ||
      !Array.isArray(frame.legal_actions) || !frame.legal_actions.every(move => moves.includes(move)) ||
      typeof frame.can_ready !== "boolean" || !pair(frame.ready_seats, value => typeof value === "boolean") ||
      !validResult(frame.result) || !seatOrNull(frame.match_winner)) return null;
  if (frame.bet_increment !== undefined &&
      frame.bet_increment !== (frame.phase === "turn" || frame.phase === "river" ? 20 : 10)) return null;
  if (frame.wager_limits !== undefined && (!record(frame.wager_limits) ||
      !["bet", "raise"].every(move => {
        const bounds = frame.wager_limits[move];
        return bounds === null || record(bounds) && positive(bounds.min) &&
          count(bounds.max) && bounds.max >= bounds.min && frame.legal_actions.includes(move);
      }))) return null;
  if (frame.result && Object.hasOwn(frame.result, "showdown_hole_cards") &&
      (frame.phase !== "showdown" || frame.pot !== 0 || frame.result.kind === "fold_win" ||
       (terminal && terminal.reason !== "engine") ||
       !pair(frame.result.showdown_hole_cards, value => cards(value, 2)))) return null;
  if (frame.result && Object.hasOwn(frame.result, "best_hands") &&
      (!frame.result.showdown_hole_cards || !pair(frame.result.best_hands, value =>
        record(value) && handCategories.includes(value.category) && cards(value.cards, 5) &&
        new Set(value.cards).size === 5) ||
       !seats.every(seat => frame.result.best_hands[seat].cards.every(card =>
         [...frame.board, ...frame.result.showdown_hole_cards[seat]].includes(card))))) return null;
  if (frame.action_history !== undefined && !validHistory(frame.action_history, frame)) return null;
  if (!validArchive(frame)) return null;
  return frame;
}

export function canCancelRoom(view, connected) {
  return connected && view?.seat === "A" && ["waiting", "awaiting_players"].includes(view.lifecycle);
}

export function terminalCommands(view, connected, pending) {
  if (!connected || pending || !view?.room_release) return [];
  const {acknowledged, eligible} = view.room_release;
  const commands = [];
  if (!acknowledged[view.seat]) commands.push("acknowledge_result");
  if (eligible) commands.push("release_room");
  return commands;
}

export function acceptsSnapshot(current, incoming) {
  if (!current) return true;
  return incoming.revision >= current.revision &&
    incoming.lifecycle_revision >= current.lifecycle_revision &&
    (incoming.match_statistics?.completed ?? -1) >= (current.match_statistics?.completed ?? -1) &&
    (incoming.hand_id ?? 0) >= (current.hand_id ?? 0) &&
    (incoming.hand_id !== current.hand_id || (incoming.action_history?.length ?? 0) >= (current.action_history?.length ?? 0)) &&
    (!current.match_result || incoming.match_result?.reason === current.match_result.reason &&
      incoming.match_result.winner === current.match_result.winner);
}

export function decode(text) {
  if (typeof text !== "string") return null;
  try {
    const frame = JSON.parse(text);
    return record(frame) && typeof frame.type === "string" ? frame : null;
  } catch {
    return null;
  }
}

export function wireCommand(move, snapshot, id = globalThis.crypto.randomUUID(), amount = null) {
  const command = {
    type: move === "ready" ? "ready" : "action",
    action_id: id,
    hand_id: snapshot.hand_id,
    expected_revision: snapshot.revision,
  };
  if (move !== "ready") command.action = move;
  if (amount !== null) command.amount = amount;
  return command;
}

export function readPending(wire) {
  const command = decode(wire);
  if (!command || !positive(command.hand_id) || !count(command.expected_revision) ||
      typeof command.action_id !== "string" || !idPattern.test(command.action_id)) return null;
  if (command.type === "ready" && Object.keys(command).length === 4 ||
      command.type === "action" && moves.includes(command.action) &&
        (Object.keys(command).length === 5 && command.amount === undefined ||
         Object.keys(command).length === 6 && ["bet", "raise"].includes(command.action) && positive(command.amount))) {
    return {command, wire, acceptedRevision: null};
  }
  return null;
}

export function readAck(frame) {
  return positive(frame.hand_id) && typeof frame.action_id === "string" && idPattern.test(frame.action_id) &&
    count(frame.outcome_revision) && typeof frame.accepted === "boolean" &&
    (frame.accepted ? frame.error_code === null : typeof frame.error_code === "string");
}

export function acknowledge(pending, frame, snapshot) {
  if (!pending || frame.hand_id !== pending.command.hand_id ||
      frame.action_id !== pending.command.action_id) return {pending, matched: false};
  const settled = !frame.accepted || snapshot?.revision >= frame.outcome_revision;
  return {
    matched: true,
    pending: settled ? null : {...pending, acceptedRevision: frame.outcome_revision},
    error: frame.accepted ? null : frame.error_code,
  };
}

export function settleSnapshot(pending, snapshot) {
  if (!pending || snapshot.match_result) return {pending: null, expired: false};
  const expired = pending.command.hand_id < snapshot.hand_id - 1;
  const confirmed = pending.acceptedRevision !== null && snapshot.revision >= pending.acceptedRevision;
  return {pending: expired || confirmed ? null : pending, expired};
}

export function offeredMoves(snapshot, connected, pending, recovering) {
  if (!snapshot || !connected || pending || recovering || snapshot.match_result) return [];
  if (snapshot.lifecycle === "active" && snapshot.actor === snapshot.seat) return snapshot.legal_actions;
  if (snapshot.lifecycle === "between_hands" && snapshot.can_ready) return ["ready"];
  return [];
}

export function remainingMs(sample, sampledAt, now, running = true) {
  return Math.max(0, sample - (running ? Math.max(0, now - sampledAt) : 0));
}

export function actionLabel(move, snapshot) {
  const label = move === "all_in" ? "All in" : move[0].toUpperCase() + move.slice(1);
  if (!snapshot?.contributions || !snapshot.legal_actions.includes(move)) return label;
  if (move === "all_in") return `All in · ${snapshot.stacks[snapshot.seat]}`;
  const owed = Math.max(snapshot.contributions.A, snapshot.contributions.B) -
    snapshot.contributions[snapshot.seat];
  if (move === "call") return `Call · ${owed}`;
  if (snapshot.wager_limits && (move === "bet" || move === "raise")) return `${label}…`;
  const increment = snapshot.bet_increment ?? snapshot.bet_unit;
  if (move === "bet") return `Bet · ${increment}`;
  if (move === "raise") return `Raise · ${owed + increment}`;
  return label;
}

export function wagerPayment(snapshot, move, percent) {
  const bounds = snapshot?.wager_limits?.[move];
  if (!bounds || !Number.isSafeInteger(percent) || percent < 1 || percent > 100) return null;
  const selected = Math.round(snapshot.stacks[snapshot.seat] * percent / 100);
  return Math.max(bounds.min, Math.min(bounds.max, selected));
}
