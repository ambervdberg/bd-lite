// Drag and drop of cards: a move to another lane changes the status, a drop at a spot sets the bead's rank.
// board.py inlines this file after board.js, so it uses that file's state and helpers.

let drag = null;
let suppressClick = false;
const GHOST_OFFSET = 18;

document.addEventListener('pointerdown', event => {
  // A drag whose pointerup never came ends here.
  endDrag();
  suppressClick = false;
  const card = event.target.closest && event.target.closest('.card');
  if (!card || !repoWritable(state.issues.get(card.dataset.id)?.repo)) return;
  // Touch and pen drag only by the handle, so a finger on a card still scrolls the column.
  if (event.pointerType !== 'mouse' && !event.target.closest('.handle')) return;
  drag = {card, x: event.clientX, y: event.clientY, moved: false, ghost: null};
});

document.addEventListener('pointermove', event => {
  if (!drag) return;
  // The mouse button came up outside the frame, so no pointerup will come.
  if (event.pointerType === 'mouse' && event.buttons === 0) {
    endDrag();
    return;
  }
  if (drag.cancelled) return;
  const dx = event.clientX - drag.x;
  const dy = event.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 6) return;
  drag.moved = true;
  if (!drag.ghost) startGhost();
  // The ghost hangs below and right of the pointer, so the drop line at the pointer stays in sight.
  const down = dy + drag.grabY + GHOST_OFFSET;
  drag.ghost.style.transform = 'translate(' + (dx + GHOST_OFFSET) + 'px,' + down + 'px)';
  showDropMarker(dropSpot(event.clientX, event.clientY, drag.card.dataset.id));
});

document.addEventListener('pointerup', event => {
  const ended = endDrag();
  // After a touch drag the browser sends a click to the handle, which must not open the panel.
  suppressClick = !!(ended && ended.moved);
  if (!suppressClick || ended.cancelled) return;

  const issue = state.issues.get(ended.card.dataset.id);
  const spot = dropSpot(event.clientX, event.clientY, ended.card.dataset.id);
  if (issue && spot) dropCard(issue, spot);
});
document.addEventListener('pointercancel', endDrag);
window.addEventListener('blur', endDrag);
window.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !drag || !drag.moved) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  // A held or repeated Escape does nothing either until the button is let go.
  if (drag.cancelled) return;
  showDropMarker(null);
  drag.card.classList.remove('dragging');
  if (drag.ghost) drag.ghost.remove();
  drag.ghost = null;
  drag.cancelled = true;
}, true);

// A fixed copy on the body, since the column's scroll box would clip the card itself.
function startGhost() {
  const box = drag.card.getBoundingClientRect();
  const ghost = drag.card.cloneNode(true);
  ghost.removeAttribute('data-id');
  ghost.removeAttribute('tabindex');
  ghost.setAttribute('aria-hidden', 'true');
  ghost.className = 'card ghost';
  Object.assign(ghost.style, {left: box.left + 'px', top: box.top + 'px', width: box.width + 'px'});
  document.body.append(ghost);
  drag.ghost = ghost;
  drag.grabY = drag.y - box.top;
  drag.card.classList.add('dragging');
}

function endDrag() {
  const ended = drag;
  drag = null;
  showDropMarker(null);

  if (ended) {
    ended.card.classList.remove('dragging');
    if (ended.ghost) ended.ghost.remove();
  }

  return ended;
}

// A redrawn card is a new element, so the dragged one hands its dimmed look and its drag to the new one.
function keepDragging(id) {
  if (!drag || drag.card.dataset.id !== id) return;
  const fresh = findCard(id);
  if (!fresh) return;
  if (drag.ghost) fresh.classList.add('dragging');
  drag.card = fresh;
}

// Where a drop lands: the lane, its card list and the cards above and below the spot.
// A column button at phone width takes a drop too, but it has no spot inside the lane.
function dropSpot(x, y, movingId) {
  // The ghost has pointer-events off, so this finds what lies under it.
  const target = document.elementFromPoint(x, y);
  const place = target && target.closest('.col, #colnav button[data-status]');
  if (!place) return null;

  const column = place.dataset.status;
  if (!place.classList.contains('col') || place.classList.contains('folded')) return {column, list: null, above: [], below: null};

  const list = byId('col-' + column);
  const cards = [...list.querySelectorAll('.card')].filter(card => card.dataset.id !== movingId);
  const at = cards.findIndex(card => {
    const box = card.getBoundingClientRect();
    return y < box.top + box.height / 2;
  });
  const split = at < 0 ? cards.length : at;

  return {column, list, above: cards.slice(0, split), below: cards[split] || null};
}

// A line between the cards where the drop would land. The Closed lane sorts itself, so it gets none.
function showDropMarker(spot) {
  const marker = dropMarker();
  if (!spot || !spot.list || spot.column === 'closed') {
    marker.hidden = true;
    return;
  }

  const lane = spot.list.getBoundingClientRect();
  const above = spot.above[spot.above.length - 1];
  const top = spot.below ? spot.below.getBoundingClientRect().top - 4
    : above ? above.getBoundingClientRect().bottom + 2 : lane.top + 2;
  Object.assign(marker.style, {left: lane.left + 'px', width: lane.width + 'px', top: top + 'px'});
  marker.hidden = false;
}

function dropMarker() {
  let marker = byId('drop-marker');
  if (marker) return marker;

  marker = document.createElement('div');
  marker.id = 'drop-marker';
  marker.setAttribute('aria-hidden', 'true');
  marker.hidden = true;
  document.body.append(marker);
  return marker;
}

// A drop in another lane moves the bead. A drop at a spot in an open lane also ranks it there.
function dropCard(issue, spot) {
  const from = columnOf(issue);
  const target = spot.column === 'ready' ? 'open' : spot.column;
  // Only the server can move an open bead between Open and Ready.
  if (spot.column !== from && target === issue.status) return;
  if (from === 'closed' && spot.column === 'closed') return;

  const place = spot.list && spot.column !== 'closed' ? dropPlace(issue, spot) : null;
  if (spot.column !== from || (spot.column === 'ready' && target !== issue.status)) {
    dropAcross(issue, spot.column, place);
    return;
  }

  if (place && changesOrder(issue, place)) reorderInLane(issue, place);
}

// The new order of the bead's lane and the priority the drop gives it, null when it keeps its own.
function dropPlace(issue, spot) {
  const neighbour = spot.above.length ? spot.above[spot.above.length - 1] : spot.below;
  const next = neighbour && state.issues.get(neighbour.dataset.id);
  const priority = next && next.priority !== issue.priority ? next.priority : null;

  return {ids: laneIds(issue, spot.column, spot.above), priority};
}

// The lane is every loaded bead of the same repo and status, hidden ones too, so their ranks stay in line.
// The moved bead goes right under the lowest card above the spot that is in its repo.
function laneIds(issue, column, aboveCards) {
  const ids = laneOthers(issue, column).map(other => other.id);
  const anchor = aboveCards.map(card => card.dataset.id).filter(id => ids.includes(id)).pop();
  ids.splice(anchor ? ids.indexOf(anchor) + 1 : 0, 0, issue.id);

  return ids;
}

// The other beads of the lane, in board order.
function laneOthers(issue, column) {
  return sortLane([...state.issues.values()].filter(other => other.id !== issue.id && other.repo === issue.repo
    && columnOf(other) === column && !!other.ephemeral === !!issue.ephemeral));
}

function changesOrder(issue, place) {
  if (place.priority !== null) return true;

  const now = sortLane([issue, ...laneOthers(issue, columnOf(issue))]).map(item => item.id);
  return now.join() !== place.ids.join();
}

// Shows the new order at once and sends it. A refused order puts the old one back and shows why.
async function reorderInLane(issue, place) {
  const saved = place.ids.map(id => state.issues.get(id));
  applyOrder(issue, place);
  keepPlace(renderBoard);

  try {
    await sendOrder(issue, place);
    showError('');
  }

  catch (error) {
    for (const item of saved) state.issues.set(item.id, item);
    keepPlace(renderBoard);
    showError(error.message);
  }

  await poll();
}

// The status change goes first, so the rank lands in the lane the bead is in by then.
async function dropAcross(issue, column, place) {
  try {
    await sendMove(issue, column);
    if (place) {
      await sendOrder(issue, place);
      applyOrder(issue, place);
    }
    showError('');
  }

  catch (error) {
    showError(error.message);
  }

  await poll();
}

function sendOrder(issue, place) {
  const body = {ids: place.ids, moved: issue.id};
  if (place.priority !== null) body.priority = place.priority;

  return post(repoPath(issue.repo, 'reorder'), body);
}

// Gives the loaded beads the ranks the server sets at once, before the changes feed brings them.
function applyOrder(issue, place) {
  place.ids.forEach((id, index) => state.issues.set(id, {...state.issues.get(id), rank: index + 1}));
  if (place.priority !== null) state.issues.set(issue.id, {...state.issues.get(issue.id), priority: place.priority});
}
