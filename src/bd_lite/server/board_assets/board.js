// The bd-lite board page. board.py inlines this file into page.html and fills in ALLOWED_PARENTS.
const ALLOWED_PARENTS = /*PARENTS*/[];
const STATUSES = ['deferred', 'open', 'in_progress', 'blocked', 'closed'];
const COLUMNS = ['deferred', 'open', 'ready', 'in_progress', 'blocked', 'closed'];
const byId = id => document.getElementById(id);
// Files picked for an item that does not exist yet. Nothing leaves the browser before Create.
let createFiles = {files: [], busy: false};
// A late failure of a closed New bead panel, kept until the user is back on the board.
let boardError = '';

const WEEK_MS = 7 * 24 * 3600 * 1000;
const REPO_KEY = 'bd-lite-board-repo';
const NEEDS_YOU_KEY = 'bd-lite-board-needs-you';
const FOLDS_KEY = 'bd-lite-board-folds';
// A bead with this label waits on the user.
const HUMAN_LABEL = 'human';
const state = {repos: [], repo: '', issues: new Map(), ready: new Set(), seq: 0, writable: false, serverWritable: false,
  beadsRepos: new Set(), actor: 'board', open: null, returnCard: null,
  parent: '', errorText: '', errorField: '', humanSaving: false, needsYou: false, base: null, polling: false, pollAgain: false,
  loaded: false, generation: 0, streaming: false, upgrading: false, newVersion: '', version: ''};

const UPGRADE_FAILURES = {
  start: 'The upgrade did not start: ',
  stopped: version => `The upgrade stopped. You still have ${version}. The end of its log:`,
  timeout: log => `The board did not come back after 10 minutes. On the computer that runs bd-lite, run bd-lite start, then read the log at ${log}.`
};

function applyTheme(theme) {
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
}
applyTheme(new URLSearchParams(location.search).get('theme'));
// A page that frames the board can be another origin, so it sends its theme by message.
window.addEventListener('message', event => {
  if (!ALLOWED_PARENTS.includes(event.origin)) return;
  if (event.data && event.data.type === 'bd-lite-theme') applyTheme(event.data.theme);
});

const repoPath = (repo, route) => '/api/r/' + encodeURIComponent(repo) + '/' + route;

// A proxy in front (tailscale serve) answers a failed backend with an empty body, which is no JSON. The text
// is read first, so that shows as its HTTP status.
async function readAnswer(response) {
  const text = await response.text();
  const answer = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const error = new Error((answer && answer.error) || 'HTTP ' + response.status);
    error.status = response.status;
    throw error;
  }
  return answer;
}

async function getJson(path) {
  return readAnswer(await fetch(path));
}

async function post(path, body, {readonlyOnConflict = true} = {}) {
  const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-BD-Lite': '1'},
    body: JSON.stringify({actor: state.actor, ...body})});
  if (response.status === 409 && readonlyOnConflict) setWritable(false);
  return readAnswer(response);
}

// `field` is the input whose action failed. It takes focus now and again when the error is dismissed.
function showError(text, field = '') {
  state.errorText = text;
  state.errorField = text ? field : '';
  syncError();
  if (!text || !field) return;
  const input = byId(field);
  input.focus();
  // Enter leaves focus in place, so focus() does not scroll to a field the error line pushed away.
  if (input.closest('#d-body')) keepClear(input);
}

function clearFieldError(event) {
  const field = event.currentTarget;
  field.removeAttribute('aria-invalid');
  if (state.errorField === field.id) showError('');
}

// Hides the error and hands focus back to the field that caused it, with its text kept for a fix.
function dismissError() {
  const field = state.errorField;
  showError('');
  if (field) byId(field).focus();
  else if (!byId('detail').hidden) byId('d-heading').focus({preventScroll: true});
  else if (!byId('create').hidden) byId('c-heading').focus({preventScroll: true});
  else focusBoardAction();
}

function focusBoardAction() {
  byId(document.body.classList.contains('readonly') ? 'f-text' : 'new').focus();
}

// An open panel covers the page error at phone width, so the error shows inside that panel.
function syncError() {
  const text = state.errorText;
  const place = !byId('detail').hidden ? 'd-error' : !byId('create').hidden ? 'c-error' : 'error';
  for (const id of ['error', 'd-error', 'c-error']) {
    byId(id).querySelector('.msg').textContent = text;
    byId(id).hidden = !text || id !== place;
  }
}

function setWritable(on, beadsRepos = []) {
  state.serverWritable = !!on;
  state.beadsRepos = new Set(beadsRepos);
  syncWritable();
}

// A repo in beads mode takes no writes on the server, so its beads are read only here too.
function repoWritable(repo) {
  return state.serverWritable && !state.beadsRepos.has(repo);
}

// The board follows the chosen repo, the open bead follows its own repo, which matters in the all repos view.
function syncWritable() {
  state.writable = state.repo ? repoWritable(state.repo) : state.serverWritable;
  const open = state.open && state.issues.get(state.open);
  const detailWritable = open ? repoWritable(open.repo) : state.writable;
  document.body.classList.toggle('readonly', !state.writable || !detailWritable);
  byId('banner').hidden = state.writable;
  byId('d-readonly-note').hidden = detailWritable;
  for (const control of document.querySelectorAll('.edit-ctl')) control.disabled = !detailWritable;
  const closingCreate = !state.writable && !byId('create').hidden;
  if (closingCreate) byId('create').hidden = true;
  syncOpenPanel();
  if (closingCreate) focusBoardAction();
}

// Only the create panel needs a dim layer.
function syncOpenPanel() {
  if (byId('create').hidden && (createFiles.files.length || createFiles.busy)) resetCreateFiles();
  byId('backdrop').hidden = byId('create').hidden;
  if (boardError && byId('create').hidden && byId('detail').hidden) showBoardError(boardError);
  syncError();
}

function showBoardError(text) {
  boardError = text;
  if (byId('create').hidden && byId('detail').hidden) {
    showError(boardError);
    boardError = '';
  }
}

// The top bar and error bar of an opened item are sticky and change height, so focus scrolling keeps both free.
function sizeBars() {
  for (const [name, bar] of [['head', document.querySelector('#detail .panel-head')], ['error', byId('d-error')]]) {
    document.documentElement.style.setProperty('--detail-' + name + '-height', bar.getBoundingClientRect().height + 'px');
  }
}
if (typeof ResizeObserver !== 'undefined') {
  const observer = new ResizeObserver(sizeBars);
  observer.observe(document.querySelector('#detail .panel-head'));
  observer.observe(document.getElementById('d-error'));
}

function columnOf(issue) {
  return state.ready.has(issue.id) ? 'ready' : statusOf(issue);
}

function statusOf(issue) {
  return STATUSES.includes(issue.status) ? issue.status : 'open';
}

// The board never shows ephemeral items, an old saved Signals toggle is not read any more.
function inView(issue) {
  if (!issue || issue.ephemeral) return false;
  return !state.repo || issue.repo === state.repo;
}

const needsUser = issue => issue.status !== 'closed' && (issue.labels || []).includes(HUMAN_LABEL);

// The four filter inputs. Needs you is a view with its own lane text, so they are not here.
const FILTER_INPUTS = ['f-text', 'f-label', 'f-type', 'f-priority'];

// Search folds are temporary so clearing restores the user's own folds.
const search = {key: '', auto: new Set(), manual: {}, older: new Set(), asked: '', answered: '', total: 0,
  run: 0, pending: false, failed: false, timer: 0, closedTotal: 0, slow: false, slowTimer: 0,
  left: null, home: '', tapped: '', phoneKey: '', decide: false};
const FOLDING = ['deferred', 'closed'];
const CLOSED_SHOWN = 20;
const SEARCH_WAIT_MS = 250;
const searchText = () => byId('f-text').value.trim().toLowerCase();
const laneSize = status => status === 'closed' && searchText()
  ? state.needsYou ? 0 : Math.max(search.closedTotal, search.answered === closedKey() ? search.total : 0)
  : byId('col-' + status).children.length;

function closedKey() {
  if (!searchText() || state.needsYou || !state.loaded) return '';
  return [state.repo, searchText(), ...FILTER_INPUTS.slice(1).map(id => byId(id).value.trim())].join('\n');
}

// A redraw makes new cards, so the focused card and the scroll of each lane are put back. The sideways scroll
// survives by itself, and putting it back would hide a lane that the search just opened and scrolled into view.
function keepPlace(draw) {
  const focused = document.activeElement?.closest?.('.card')?.dataset.id;
  const tops = COLUMNS.map(status => byId('col-' + status).scrollTop);
  draw();
  COLUMNS.forEach((status, index) => {
    const lane = byId('col-' + status);
    if (lane.scrollTop === 0) lane.scrollTop = tops[index];
  });
  const card = focused && findCard(focused);
  if (card && card !== document.activeElement) card.focus({preventScroll: true});
  if (drag) keepDragging(drag.card.dataset.id);
}

const isRecentClose = issue => Date.parse(issue.closed_at || '') >= Date.now() - WEEK_MS;

function dropOlder() {
  for (const id of search.older) {
    const issue = state.issues.get(id);
    if (issue?.status === 'closed' && !isRecentClose(issue) && id !== state.open && id !== drag?.card.dataset.id) {
      state.issues.delete(id);
    }
  }
  search.older.clear();
}

// The board holds closed items of the last 7 days, so older ones come from the server while the user types.
function askOlder(force) {
  const asked = closedKey();
  if (!force && asked === search.asked) return;
  const changed = asked !== search.asked;
  search.asked = asked;
  clearTimeout(search.timer);
  const run = ++search.run;
  if (!asked) {
    clearTimeout(search.slowTimer);
    search.slowTimer = 0;
    search.pending = search.failed = search.slow = false;
    search.answered = '';
    search.total = 0;
    return dropOlder();
  }
  if (changed) {
    clearTimeout(search.slowTimer);
    search.slowTimer = 0;
    search.slow = false;
    search.answered = '';
  }
  search.pending = true;
  // Only a slow answer gets a line of its own, so a quick one does not blink.
  if (!search.slowTimer && !search.slow) {
    search.slowTimer = setTimeout(() => {
      search.slowTimer = 0;
      search.slow = search.pending;
      updateCounts();
    }, 500);
  }
  const names = state.repo ? [state.repo] : state.repos.map(item => item.name);
  const params = new URLSearchParams({q: searchText(), label: byId('f-label').value.trim(),
    type: byId('f-type').value, priority: byId('f-priority').value, limit: String(CLOSED_SHOWN)});
  search.timer = setTimeout(async () => {
    let found = null;
    let total = 0;
    try {
      const lists = await Promise.all(names.map(async name => {
        const answer = await getJson(repoPath(name, 'closed-search') + '?' + params);
        return {items: answer.items.map(item => ({...item, repo: name})), total: answer.total};
      }));
      found = lists.flatMap(list => list.items).sort((a, b) => closedBefore(a, b) ? -1 : closedBefore(b, a) ? 1 : 0)
        .slice(0, CLOSED_SHOWN);
      total = lists.reduce((sum, list) => sum + list.total, 0);
    } catch (error) { /* The search error bar reports the failed request. */ }
    if (run !== search.run || closedKey() !== asked) return;
    clearTimeout(search.slowTimer);
    search.slowTimer = 0;
    search.pending = false;
    search.slow = false;
    // The bar goes with its focused button, so focus moves to the field.
    if (found && document.activeElement === byId('search-again')) byId('f-text').focus();
    search.failed = !found;
    if (found) {
      search.decide = search.answered !== asked;
      search.answered = asked;
      search.total = total;
      dropOlder();
      for (const item of found) {
        search.older.add(item.id);
        if (!state.issues.has(item.id)) state.issues.set(item.id, item);
      }
    }
    keepPlace(() => { drawLane('closed'); updateCounts(); });
  }, force ? 0 : SEARCH_WAIT_MS);
}

// A new filter text decides again which folded lanes open. A poll only adds, so a lane never folds under the user.
function syncSearch() {
  const active = filtersSet();
  const key = FILTER_INPUTS.map(id => byId(id).value.trim()).join('\n') + '\n' + state.repo;
  if (key !== search.key) {
    search.key = key;
    search.decide = true;
    search.auto.clear();
    // A fold belongs to the word it was made for, else the next word's only match stays hidden.
    for (const status of FOLDING) if (search.manual[status]) delete search.manual[status];
  }
  // Only a new text or its answer opens a lane. A live change just colours it, so lanes do not move while the user reads.
  const decide = search.decide;
  search.decide = false;
  const board = document.querySelector('.board');
  if (active && search.left === null) search.left = board.scrollLeft;
  if (!active) search.manual = {};
  const wantsOpen = status => status in search.manual ? !search.manual[status] : folds[status] === false;
  if (active && decide) {
    const seen = COLUMNS.some(status => laneSize(status) && (!FOLDING.includes(status)
      || wantsOpen(status) || (search.auto.has(status) && !(status in search.manual))));
    if (!seen) for (const status of FOLDING) if (laneSize(status) && !(status in search.manual)) search.auto.add(status);
  }
  for (const status of FOLDING) {
    const column = byId('col-' + status).closest('.col');
    const folded = !(wantsOpen(status) || (active && search.auto.has(status) && !(status in search.manual)));
    applyFold(status, folded);
    const rail = column.querySelector('.rail');
    const hit = active && laneSize(status) > 0;
    rail.classList.toggle('has-matches', hit);
    rail.querySelector('.rail-unit').textContent = !hit ? '' : laneSize(status) === 1 ? 'match' : 'matches';
  }
  if (active && decide) showMatchLane(board);
  if (!active && search.left !== null) { board.scrollLeft = search.left; search.left = null; }
  syncPhoneSearch(active);
}

// Lanes scroll sideways on a narrow window, so the only match can sit outside it, also in a lane the user keeps open.
function showMatchLane(board) {
  const lanes = COLUMNS.filter(laneSize).map(status => byId('col-' + status).closest('.col')).filter(column => !column.classList.contains('folded'));
  const edges = board.getBoundingClientRect();
  // A folded lane with matches is pinned over the lanes at its own side.
  const pinned = status => byId('rail-' + status).closest('.rail.has-matches')?.closest('.col.folded')?.getBoundingClientRect();
  const from = pinned('deferred')?.right ?? edges.left;
  const to = pinned('closed')?.left ?? edges.right;
  const inSight = lanes.some(column => {
    const {left, right} = column.getBoundingClientRect();
    return left >= from - 1 && right <= to + 1;
  });
  if (!inSight && lanes[0]?.scrollIntoView) lanes[0].scrollIntoView({block: 'nearest', inline: 'nearest'});
}

function showPhoneTab(status) {
  const tab = document.querySelector('#colnav button[data-status="' + status + '"]');
  if (tab.scrollIntoView) tab.scrollIntoView({block: 'nearest', inline: 'nearest'});
}

// On a phone a search shows only the tabs with a match, work lanes first, and a cleared one goes back to the user's tab.
function syncPhoneSearch(active) {
  const withMatch = COLUMNS.filter(laneSize);
  for (const button of document.querySelectorAll('#colnav button')) button.hidden = active && withMatch.length > 0 && !withMatch.includes(button.dataset.status);
  const current = document.querySelector('.col.shown')?.dataset.status;
  if (!active) {
    if (search.home) { showPhoneColumn(search.home); showPhoneTab(search.home); }
    search.home = search.tapped = '';
    search.phoneKey = '';
    return;
  }
  search.home ||= current;
  if (!withMatch.length) return;
  const wanted = [search.tapped, search.home, 'open', 'ready', 'in_progress', 'blocked', 'deferred', 'closed'].find(status => withMatch.includes(status));
  if (search.phoneKey !== search.key || !withMatch.includes(current)) { showPhoneColumn(wanted); showPhoneTab(wanted); }
  search.phoneKey = search.key;
}

function filtersSet() {
  return FILTER_INPUTS.some(id => byId(id).value.trim() !== '');
}

function shown(issue) {
  if (!inView(issue)) return false;
  if (state.needsYou && !needsUser(issue)) return false;
  if (issue.status === 'closed' && !isRecentClose(issue) && !(searchText() && search.older.has(issue.id))) return false;
  const text = byId('f-text').value.trim().toLowerCase();
  const label = byId('f-label').value.trim().toLowerCase();
  const type = byId('f-type').value;
  const priority = byId('f-priority').value;
  if (type && issue.issue_type !== type) return false;
  if (priority !== '' && issue.priority !== Number(priority)) return false;
  if (label && !(issue.labels || []).some(name => name.toLowerCase().includes(label))) return false;
  const haystack = (issue.id + ' ' + issue.title + ' ' + (issue.description || '')).toLowerCase();
  return !text || haystack.includes(text);
}

// The server's list order: lower priority number first, then ranked beads by rank, then the newest first.
// Ties go by id, so a poll and a reload place cards of two repos the same way.
function before(a, b) {
  if (a.priority !== b.priority) return a.priority < b.priority;
  const rankA = a.rank ?? Infinity;
  const rankB = b.rank ?? Infinity;
  if (rankA !== rankB) return rankA < rankB;
  const createdA = a.created_at || '';
  const createdB = b.created_at || '';
  if (createdA !== createdB) return createdA > createdB;

  return a.id < b.id;
}

// Mirrors the ORDER BY of reads.ready so polls and loads keep bd ready's order.
function readyBefore(a, b) {
  if (a.priority !== b.priority) return a.priority < b.priority;
  const rankA = a.rank ?? Infinity;
  const rankB = b.rank ?? Infinity;
  if (rankA !== rankB) return rankA < rankB;
  const createdA = a.created_at || '';
  const createdB = b.created_at || '';
  if (createdA !== createdB) return createdA < createdB;

  return a.id < b.id;
}

// The Closed lane shows the newest close on top. Ties go by id, so the order never flickers.
function closedBefore(a, b) {
  const closedA = a.closed_at || '';
  const closedB = b.closed_at || '';
  if (closedA !== closedB) return closedA > closedB;

  return a.id < b.id;
}

const laneBefore = (a, b) => (columnOf(a) === 'closed' ? closedBefore(a, b)
  : columnOf(a) === 'ready' ? readyBefore(a, b) : before(a, b));

function sortLane(issues) {
  return issues.sort((a, b) => (laneBefore(a, b) ? -1 : laneBefore(b, a) ? 1 : 0));
}

function span(className, text) {
  const element = document.createElement('span');
  element.className = className;
  element.textContent = text;
  return element;
}

function avatarFor(name) {
  const words = name.trim().split(/\s+/).map(word => word.replace(/^[^\p{L}\p{N}]+/u, '')).filter(Boolean);
  const initials = words.length > 1 ? words[0][0] + words[1][0] : (words[0] || '').slice(0, 2);
  const avatar = span('avatar', initials.toUpperCase());
  avatar.setAttribute('role', 'img');
  avatar.setAttribute('aria-label', name);
  avatar.title = name;
  const palette = ['#AF3029', '#BC5215', '#66800B', '#24837B', '#205EA6', '#5E409D'];
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  avatar.style.backgroundColor = palette[hash % palette.length];
  return avatar;
}

// Only loaded blockers count, since closed beads older than 7 days are not loaded and hold nothing.
function openBlockers(issue) {
  return (issue.dependencies || []).filter(dep => {
    const blocker = state.issues.get(dep.depends_on_id);
    return dep.type === 'blocks' && blocker && blocker.status !== 'closed';
  }).length;
}

// The role:<x> and source:<y> labels of a signal show as plain chips after the signal tag.
const isSignalLabel = (issue, name) => issue.issue_type === 'signal' && /^(role|source):/.test(name);

function signalChips(issue) {
  if (issue.issue_type !== 'signal') return [];
  const value = prefix => ((issue.labels || []).find(name => name.startsWith(prefix)) || '').slice(prefix.length);
  const parts = [span('chip signal-tag', 'signal'), span('chip', value('role:')), span('chip', value('source:'))];
  return parts.filter(chip => chip.textContent);
}

// The Human badge stands for the human label, so that label gets no chip of its own on such a card.
function cardChips(issue) {
  const waiting = needsUser(issue);
  const labels = (issue.labels || []).filter(name => !isSignalLabel(issue, name) && !(waiting && name === HUMAN_LABEL));
  // defer_until is an ISO timestamp, the card shows its date part like the history does.
  // The date goes before the labels and looks unlike them, so many labels do not hide it.
  const until = issue.status === 'deferred' && issue.defer_until ? [span('chip until-tag', 'until ' + issue.defer_until.slice(0, 10))] : [];
  const chips = [...(waiting ? [span('chip needs-you-tag', 'Human')] : []), ...until, ...signalChips(issue),
    ...labels.map(name => span('chip', name))];
  const waits = openBlockers(issue);
  if (waits) chips.push(span('chip', 'waits on ' + waits));

  return chips;
}

function cardFor(issue) {
  const card = document.createElement('div');
  card.className = 'card';
  card.dataset.id = issue.id;
  card.tabIndex = 0;
  card.setAttribute('role', 'button');
  const count = issue.attachment_count;
  const filesLabel = count ? count + (count === 1 ? ' attachment' : ' attachments') : '';
  card.setAttribute('aria-label', issue.id + ' ' + issue.title + (filesLabel ? ', ' + filesLabel : ''));
  const meta = document.createElement('div');
  meta.className = 'meta';
  const badge = issue.priority <= 1 ? 'prio-slot prio prio' + issue.priority : 'prio-slot';
  meta.append(span(badge, 'P' + issue.priority));
  // A signal shows its type as the chip below, so the meta line leaves it out.
  if (issue.issue_type !== 'signal') {
    const kind = issue.issue_type;
    const typeClass = kind === 'bug' ? 'chip type-chip bug-chip' : ['epic', 'feature'].includes(kind) ? 'chip type-chip' : '';
    meta.append(span(typeClass, kind));
  }
  meta.append(span('bead-id', issue.id));
  const title = document.createElement('div');
  title.className = 'title';
  // renderInlineMarkdown escapes the title and adds only code, bold and italic tags.
  title.innerHTML = renderInlineMarkdown(issue.title);
  card.append(meta, title);
  const chips = cardChips(issue);
  if (chips.length) {
    const row = document.createElement('div');
    row.className = 'chips';
    row.append(...chips);
    card.append(row);
  }
  if (issue.assignee || count) {
    const who = document.createElement('div');
    who.className = 'who';
    if (count) {
      const files = span('files', count);
      files.title = filesLabel;
      const ns = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(ns, 'svg');
      for (const [name, value] of Object.entries({
        width: '14', height: '14', viewBox: '0 0 24 24', stroke: 'currentColor', fill: 'none',
        'stroke-width': '2', 'stroke-linecap': 'round', 'aria-hidden': 'true',
      })) svg.setAttribute(name, value);
      const path = document.createElementNS(ns, 'path');
      path.setAttribute('d', 'M15 7l-7 7a2.1 2.1 0 0 0 3 3l8-8a4.25 4.25 0 0 0-6-6l-9 9a6.36 6.36 0 0 0 9 9l8-8');
      svg.append(path);
      files.prepend(svg);
      who.append(files);
    }
    if (issue.assignee) who.append(avatarFor(issue.assignee));
    card.append(who);
  }
  const handle = span('handle edit', '⠿');
  handle.setAttribute('aria-hidden', 'true');
  card.append(handle);
  return card;
}

function findCard(id) {
  return [...document.querySelectorAll('.card')].find(card => card.dataset.id === id) || null;
}

function placeCard(issue) {
  const list = byId('col-' + columnOf(issue));
  const next = [...list.children].find(card => laneBefore(issue, state.issues.get(card.dataset.id)));
  list.insertBefore(cardFor(issue), next || null);
}

// A screen reader reads a live region again when its text is set, so the same text is left alone.
function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

function updateCounts() {
  const noMatch = filtersSet() && COLUMNS.every(status => !byId('col-' + status).children.length);
  // A wait for the server keeps the note as it is, so it does not blink on each key.
  if (!noMatch || !search.pending || search.slow) {
    setText(byId('no-match-text'), state.needsYou ? 'No matches that need you.'
      : search.failed ? 'No matches. Closed shows the last 7 days.'
      : search.slow ? 'Searching closed items...'
      : searchText() ? 'No matches, open or closed.' : 'No matches. Closed shows the last 7 days.');
    byId('no-match').hidden = !noMatch;
  }
  byId('search-failed').hidden = !search.failed;
  byId('search-again').setAttribute('aria-busy', String(search.pending));
  setText(byId('search-again'), search.pending ? 'Trying...' : 'Try again');
  byId('closed-name').textContent = searchText() ? 'Closed' : 'Closed, 7 days';
  document.body.classList.toggle('no-match', noMatch);
  for (const status of COLUMNS) {
    const cards = byId('col-' + status).children.length;
    const count = String(laneSize(status));
    const shownCount = cards < laneSize(status) ? cards + ' of ' + count : count;
    byId('count-' + status).textContent = shownCount;
    byId('nav-' + status).textContent = shownCount;
    const rail = byId('rail-' + status);
    if (rail) rail.textContent = count;
    byId('col-' + status).dataset.empty = emptyLaneText();
  }
  // After the counts, since a longer count moves the phone tab that has to scroll into view.
  syncSearch();

  // The count ignores the other filters, so it always says how many beads wait on the user.
  const waiting = [...state.issues.values()].filter(issue => !issue.ephemeral && needsUser(issue)
    && (!state.repo || issue.repo === state.repo)).length;
  byId('needs-you-count').textContent = '(' + waiting + ')';
  // With nothing to show the button is off, but a pressed one stays usable so it can be turned off.
  byId('needs-you').disabled = !waiting && !state.needsYou;
}

// The line an empty lane shows under the Needs you view. CSS shows it only when the lane is empty.
function emptyLaneText() {
  return filtersSet() ? 'No matches here.' : state.needsYou ? 'Nothing needs you here.' : '';
}

function drawLane(status) {
  const lane = [...state.issues.values()].filter(issue => shown(issue) && columnOf(issue) === status);
  const all = sortLane(lane);
  if (status === 'closed') search.closedTotal = all.length;
  byId('col-' + status).replaceChildren(...(status === 'closed' && searchText() ? all.slice(0, CLOSED_SHOWN) : all).map(cardFor));
}

function renderBoard() {
  askOlder(false);
  for (const status of COLUMNS) drawLane(status);
  updateCounts();
}

function closedAfter() {
  return new Date(Date.now() - WEEK_MS).toISOString().slice(0, 19) + 'Z';
}

async function loadRepo(name) {
  // Separate lists keep recent closes and the server's ready membership together.
  const [live, closed, ready] = await Promise.all([
    getJson(repoPath(name, 'list') + '?status=open,in_progress,blocked,deferred&limit=0' ),
    getJson(repoPath(name, 'list') + '?all=1&closed_after=' + encodeURIComponent(closedAfter()) + '&limit=0'),
    getJson(repoPath(name, 'ready') + '?limit=0'),
  ]);
  return {items: [...live, ...closed].map(item => ({...item, repo: name})), ready: ready.map(item => item.id)};
}

// Each load and each repo switch starts a new generation. An answer from an older one is dropped, so a slow
// old-repo answer never overwrites the board or moves the seq.
async function loadBoard() {
  const generation = ++state.generation;
  try {
    const settings = await getJson('/api/settings');
    showNewVersion(settings.new_version, settings.version);
    // Reload to show the off page when the saved switch changes.
    if (settings.board === false) {
      location.reload();
      return;
    }
    if (generation !== state.generation) return;
    state.actor = settings.board_actor || 'board';
    setWritable(settings.writable, settings.beads_repos);
    const names = state.repo ? [state.repo] : state.repos.map(repo => repo.name);
    const lists = await Promise.all(names.map(loadRepo));
    if (generation !== state.generation) return;
    search.older.clear();
    search.asked = '';
    search.answered = '';
    state.issues = new Map(lists.flatMap(list => list.items).map(item => [item.id, item]));
    state.ready = new Set(lists.flatMap(list => list.ready));
    // The seq is read before the lists, so a change made in between comes again in the next poll and is never lost.
    state.seq = settings.seq;
    state.loaded = true;
    renderBoard();
    // Only the current generation gets here, so a stale load never clears the error of the current one.
    showError('');
  } catch (error) {
    // A failure of an older generation is for a repo the user already left.
    if (generation === state.generation) throw error;
  }
}

function storedRepo() {
  try { return localStorage.getItem(REPO_KEY); } catch (error) { return null; }
}

function storeRepo(name) {
  try { localStorage.setItem(REPO_KEY, name); } catch (error) { /* site data is blocked, the pick is not kept */ }
}

// Needs you is a view, not a setting: an old saved value is dropped so every load starts with it off.
function forgetNeedsYou() {
  try { localStorage.removeItem(NEEDS_YOU_KEY); } catch (error) { /* site data is blocked, nothing to drop */ }
}

function storedFolds() {
  try { return JSON.parse(localStorage.getItem(FOLDS_KEY)) || {}; } catch (error) { return {}; }
}

function applyFold(status, folded) {
  const column = byId('col-' + status).closest('.col');
  column.classList.toggle('folded', folded);
  column.querySelector('.rail').setAttribute('aria-expanded', String(!folded));
}

const folds = storedFolds();
for (const status of ['deferred', 'closed']) applyFold(status, folds[status] !== false);
for (const button of document.querySelectorAll('[data-fold]')) {
  button.addEventListener('click', () => {
    const status = button.dataset.fold;
    const folded = button.classList.contains('fold');
    applyFold(status, folded);
    const column = button.closest('.col');
    // An opened column can land past the edge of the sideways lane scroll.
    if (!folded && column.scrollIntoView) column.scrollIntoView({block: 'nearest', inline: 'nearest'});
    column.querySelector(folded ? '.rail' : '.fold').focus({preventScroll: true});
    if (filtersSet()) {
      search.manual[status] = folded;
      updateCounts();
      return;
    }
    const saved = {};
    for (const name of ['deferred', 'closed']) saved[name] = byId('col-' + name).closest('.col').classList.contains('folded');
    Object.assign(folds, saved);
    try { localStorage.setItem(FOLDS_KEY, JSON.stringify(saved)); } catch (error) { /* Blocked storage keeps this visit's pick. */ }
  });
}

function setNeedsYou(on) {
  state.needsYou = on;
  byId('needs-you').setAttribute('aria-pressed', String(on));
}

// The page URL without its hash, so ?repo= and the rest of the query stay.
const boardUrl = () => location.pathname + location.search;
const beadUrl = id => boardUrl() + '#bead=' + encodeURIComponent(id);

// The id a #bead=<id> hash names, or '' for no hash or a broken one.
function hashBeadId() {
  const match = /^#bead=(.+)$/.exec(location.hash);
  try {
    return match ? decodeURIComponent(match[1]) : '';
  } catch (error) {
    return '';
  }
}

// A card adds a history entry. A page loaded with the hash has none, so closing replaces the URL.
function dropBeadHash() {
  if (history.state && history.state.boardFull) history.back();
  else history.replaceState(null, '', boardUrl());
}

// Back returns to the board and Forward reopens the bead.
async function followBeadHash() {
  const id = hashBeadId();
  if (!id) {
    // Only an open bead closes. Closing on load would clear a load error.
    if (state.open) closePanels();
    return;
  }

  if (state.open !== id) await openLinked(id, repoOfId(id));

  // openLinked already shows why the bead did not open.
  if (state.open !== id) dropBeadHash();
}

// Growing text boxes keeps the window as the only scroll area.
function growEditors() {
  for (const id of ['d-title', 'd-comment', ...Object.values(MARKDOWN_INPUTS)]) {
    const box = byId(id);
    box.style.height = 'auto';
    box.style.height = (box.scrollHeight + box.offsetHeight - box.clientHeight) + 'px';
  }
}

// A resize changes the text width, so the height is set again, once per frame.
let growFrame = 0;
function growEditorsOnNextFrame() {
  cancelAnimationFrame(growFrame);
  growFrame = requestAnimationFrame(growEditors);
}

function showPhoneColumn(status) {
  for (const column of document.querySelectorAll('.col')) column.classList.toggle('shown', column.dataset.status === status);
  for (const button of document.querySelectorAll('#colnav button')) {
    button.setAttribute('aria-pressed', String(button.dataset.status === status));
  }
}

function movePhoneColumnToShownCards() {
  if (!state.needsYou || filtersSet()) return;
  if (document.querySelector('.col.shown .card')) return;
  const status = COLUMNS.find(status => byId('col-' + status).children.length);
  if (!status) return;
  showPhoneColumn(status);
  // The tab row scrolls sideways and the pressed tab is the only name of the shown column.
  const tab = document.querySelector('#colnav button[data-status="' + status + '"]');
  if (tab.scrollIntoView) tab.scrollIntoView({block: 'nearest', inline: 'nearest'});
}

let initRun = null;

// A slow first load outlasts a poll tick, and that poll must join it instead of starting a second load.
function init() {
  initRun ??= initOnce().finally(() => { initRun = null; });
  return initRun;
}

async function initOnce() {
  try {
    state.repos = await getJson('/api/repos');
    const select = byId('repo');
    // poll() runs init again after a failed load, and that retry must not add the repos twice.
    if (select.options.length === 1) {
      for (const repo of state.repos) select.append(new Option(repo.name, repo.name));
      const asked = new URLSearchParams(location.search).get('repo');
      const wanted = asked ?? storedRepo() ?? '';
      state.repo = state.repos.some(repo => repo.name === wanted) ? wanted : '';
      select.value = state.repo;
      showRepoNote(asked && !state.repo ? 'No repo named ' + asked + ' here, so the board shows all repos.' : '');
    }
    await loadBoard();
    movePhoneColumnToShownCards();
    // A reload or a link with #bead=<id> opens that bead full screen once the board is in.
    if (state.loaded) await followBeadHash();
  } catch (error) {
    showError('Could not load the board: ' + error.message);
  }
}

function showRepoNote(text) {
  byId('repo-note').textContent = text;
  byId('repo-note').hidden = !text;
}

// The address carries the repo, so a copied link, a bookmark or a frame opens the same repo. An empty value
// means all repos, and it wins over the repo stored for this browser.
function writeRepoToAddress(name) {
  const url = new URL(location.href);
  url.searchParams.set('repo', name);
  history.replaceState(history.state, '', url.pathname + url.search + url.hash);
}

byId('repo').addEventListener('change', async () => {
  closePanels();
  state.repo = byId('repo').value;
  storeRepo(state.repo);
  writeRepoToAddress(state.repo);
  showRepoNote('');
  try {
    await loadBoard();
  } catch (error) {
    showError(error.message);
  }
});
byId('needs-you').addEventListener('click', () => {
  setNeedsYou(!state.needsYou);
  renderBoard();
  movePhoneColumnToShownCards();
});
for (const id of FILTER_INPUTS) byId(id).addEventListener('input', renderBoard);
byId('search-again').addEventListener('click', () => {
  if (search.pending) return;
  askOlder(true);
  updateCounts();
});
// Chrome leaves a card alone that is partly in view, also when a folded lane with matches covers the rest.
document.querySelector('.board').addEventListener('focusin', event => {
  if (!event.target.matches('.card:focus-visible') || !document.querySelector('.col.folded .rail.has-matches')) return;
  event.target.closest('.col').scrollIntoView({block: 'nearest', inline: 'nearest'});
});
byId('clear-filters').addEventListener('click', () => {
  for (const id of FILTER_INPUTS) byId(id).value = '';
  renderBoard();
  byId('f-text').focus();
});
byId('colnav').addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  if (search.home) search.tapped = button.dataset.status;
  showPhoneColumn(button.dataset.status);
});
byId('colnav').addEventListener('focusin', event => {
  const button = event.target.closest('button');
  if (button && button.matches(':focus-visible')) button.scrollIntoView({block: 'nearest', inline: 'nearest'});
});

function showNewVersion(version, running) {
  if (state.upgrading) return;
  state.newVersion = version;
  state.version = running;
  const notice = byId('new-version');
  const note = byId('new-version-note');
  document.querySelectorAll('#new-version .v, #new-version-note .v').forEach(element => {
    element.textContent = version || '';
  });
  note.querySelector('.running').textContent = running || '';
  notice.querySelector('.out').textContent = ' out';
  notice.setAttribute('aria-label', `${version || ''} out, new bd-lite version`);
  notice.hidden = !version;
  if (!version && typeof note.hidePopover === 'function') {
    try {
      if (note.matches(':popover-open')) note.hidePopover();
    } catch {}
  }
}

async function startUpgrade() {
  if (state.upgrading) return;
  const version = state.newVersion;
  const running = state.version;
  const notice = byId('new-version');
  const button = byId('upgrade');
  let interval;
  let timeout;
  let finished = false;
  let checking = false;
  let sawDown = false;
  let log = '';
  let answer;

  function finish(message) {
    finished = true;
    clearInterval(interval);
    clearTimeout(timeout);
    state.upgrading = false;
    notice.classList.remove('busy');
    button.textContent = 'Upgrade';
    button.disabled = false;
    button.removeAttribute('aria-busy');
    byId('upgrade-progress').hidden = true;
    showNewVersion(version, running);
    byId('upgrade-failure').textContent = message;
    byId('upgrade-failure').hidden = false;
    byId('upgrade-log').textContent = log;
    byId('upgrade-log').hidden = !log;
    // The repair line is at the end of the log.
    byId('upgrade-log').scrollTop = byId('upgrade-log').scrollHeight;
  }

  state.upgrading = true;
  button.disabled = true;
  byId('upgrade-failure').hidden = true;
  byId('upgrade-log').hidden = true;
  try {
    answer = await post('/api/admin/upgrade', {}, {readonlyOnConflict: false});
  } catch (error) {
    finish(UPGRADE_FAILURES.start + error.message);
    return;
  }
  button.textContent = 'Upgrading';
  button.setAttribute('aria-busy', 'true');
  notice.classList.add('busy');
  notice.querySelector('.v').textContent = 'Upgrading';
  notice.querySelector('.out').textContent = '';
  notice.setAttribute('aria-label', 'Upgrading bd-lite');
  byId('upgrade-progress').textContent = `Upgrading to ${version}. The board comes back by itself.`;
  byId('upgrade-progress').hidden = false;
  timeout = setTimeout(() => finish(UPGRADE_FAILURES.timeout(answer.log)), 10 * 60 * 1000);
  interval = setInterval(async () => {
    if (checking) return;
    checking = true;
    try {
      const answer = await getJson('/api/upgrade');
      if (finished) return;
      if (answer.log) log = answer.log;
      if (answer.version !== running) {
        finished = true;
        clearInterval(interval);
        clearTimeout(timeout);
        location.reload();
      } else if (sawDown || answer.running === false) {
        finish(UPGRADE_FAILURES.stopped(running));
      }
    } catch (error) {
      sawDown = true;
    } finally {
      checking = false;
    }
  }, 2000);
}
byId('upgrade').addEventListener('click', startUpgrade);

// Reads settings and changes after stream notifications and on fallback poll ticks.
async function poll() {
  if (document.hidden) return;
  // One poll at a time. A write that asks for a poll during one gets it right after.
  if (state.polling) {
    state.pollAgain = true;
    return;
  }
  state.polling = true;
  const generation = state.generation;
  try {
    // A failed first load is tried again here, so the board recovers without a reload.
    if (!state.loaded) {
      await init();
      return;
    }
    const settings = await getJson('/api/settings');
    showNewVersion(settings.new_version, settings.version);
    if (settings.board === false) {
      location.reload();
      return;
    }
    if (generation !== state.generation) return;
    setWritable(settings.writable, settings.beads_repos);
    state.actor = settings.board_actor || state.actor;
    const query = '?since=' + state.seq + (state.repo ? '&repo=' + encodeURIComponent(state.repo) : '');
    const answer = await getJson('/api/changes' + query);
    if (generation !== state.generation) return;
    const deleted = answer.deleted || [];
    let extraIds = [];
    if (answer.issues.length || deleted.length) {
      const names = state.repo ? [state.repo] : state.repos.map(repo => repo.name);
      const lists = await Promise.all(names.map(name => getJson(repoPath(name, 'ready') + '?limit=0')));
      if (generation !== state.generation) return;
      const ready = new Set(lists.flat().map(item => item.id));
      extraIds = [...new Set([...state.ready, ...ready])].filter(id => state.ready.has(id) !== ready.has(id));
      state.ready = ready;
    }
    applyChanges(answer.issues, extraIds, deleted);
    state.seq = Math.max(state.seq, answer.seq);
    byId('offline').hidden = true;
  } catch (error) {
    byId('offline').textContent = 'Lost the tracker server, the board shows the last state: ' + error.message;
    byId('offline').hidden = false;
  } finally {
    state.polling = false;
    if (state.pollAgain) {
      state.pollAgain = false;
      await poll();
    }
  }
}

// Redraws only the cards the changes touch, so a card the user looks at does not jump on each poll.
function applyChanges(changed, extraIds = [], deleted = []) {
  const touched = new Set(extraIds);
  let refreshClosed = deleted.length > 0;
  for (const id of deleted) {
    state.issues.delete(id);
    state.ready.delete(id);
    touched.add(id);
  }
  for (const item of changed) {
    if (state.repo && item.repo !== state.repo) continue;
    const before = state.issues.get(item.id);
    refreshClosed ||= !before || before.status === 'closed' || item.status === 'closed';
    state.issues.set(item.id, item);
    touched.add(item.id);
  }
  // The "waits on" chip counts blockers, so a card that waits on a touched bead is redrawn too.
  for (const item of state.issues.values()) {
    if ((item.dependencies || []).some(dep => touched.has(dep.depends_on_id))) touched.add(item.id);
  }
  refreshClosed ||= [...touched].some(id => !state.issues.has(id) || state.issues.get(id).status === 'closed');
  if (searchText() && refreshClosed) askOlder(true);
  keepPlace(() => {
    // Removing all touched cards first avoids placing one against another's stale rank.
    for (const id of touched) findCard(id)?.remove();
    for (const id of touched) {
      const item = state.issues.get(id);
      if (item && shown(item) && !(searchText() && columnOf(item) === 'closed')) placeCard(item);
    }
    if (searchText() && touched.size) drawLane('closed');
    updateCounts();
  });
  if (state.open && state.issues.has(state.open) && touched.has(state.open)) refreshDetail(state.issues.get(state.open));
}

function updateBody(ids, set, addLabels = [], removeLabels = []) {
  return {ids, claim: false, if_assignee: null, if_status: null, set, add_labels: addLabels, remove_labels: removeLabels};
}

// Moves a bead to another lane, then polls. A refused move shows the server's error.
async function moveTo(issue, status) {
  try {
    await sendMove(issue, status);
    showError('');
  } catch (error) {
    showError(error.message);
  }

  await poll();
}

// Sends the writes that give a bead the status of a lane. Throws when the server refuses one.
async function sendMove(issue, column) {
  const status = column === 'ready' ? 'open' : column;
  const ids = [issue.id];

  // The user closes from the board on purpose, so a bead an agent holds closes too, like bd close --force.
  if (status === 'closed') {
    await post(repoPath(issue.repo, 'close'), {ids, reason: 'Closed', force: true});
  }

  // defer leaves closed_at set, so a closed bead reopens first.
  else if (status === 'deferred') {
    if (issue.status === 'closed') await post(repoPath(issue.repo, 'reopen'), {ids});
    await post(repoPath(issue.repo, 'defer'), {ids, until: null});
  }

  // An update to open clears the defer date too. Reopen parked beads before moving them to other lanes.
  else {
    const parked = issue.status === 'closed' || issue.status === 'deferred';
    if (parked) await post(repoPath(issue.repo, 'reopen'), {ids});
    if (!(parked && status === 'open')) await post(repoPath(issue.repo, 'update'), updateBody(ids, {status}));
  }
}

function splitLabels(text) {
  return [...new Set(text.split(',').map(name => name.trim()).filter(Boolean))];
}

function fillDetailStatus(issue) {
  byId('d-id').textContent = issue.id;
  byId('d-repo').textContent = 'in ' + issue.repo;
  byId('d-status').value = statusOf(issue);
  // Read only. The date part of defer_until, like the card chip. Only a deferred bead shows it.
  const until = issue.status === 'deferred' && issue.defer_until ? issue.defer_until.slice(0, 10) : '';
  byId('d-defer').hidden = !until;
  byId('d-defer').textContent = until ? 'Deferred until ' + until : '';
}

const SAVE_CLASH_PREFIX = 'Changed elsewhere while you edited: ';
const DETAIL_INPUTS = {title: 'd-title', description: 'd-description', acceptance_criteria: 'd-acceptance',
  assignee: 'd-assignee', priority: 'd-priority', issue_type: 'd-type', labels: 'd-labels'};
// The fields that show their text rendered, with an Edit button that swaps in the text box.
const MARKDOWN_INPUTS = {description: 'd-description', acceptance_criteria: 'd-acceptance'};
// Read only fields, shown rendered when they hold text.
const MARKDOWN_TEXTS = {design: 'd-design', notes: 'd-notes'};

// The edit fields as strings in input form, so the base, the inputs and the server compare as plain text.
function detailValues(issue) {
  return {title: issue.title, description: issue.description || '', acceptance_criteria: issue.acceptance_criteria || '',
    assignee: issue.assignee || '', priority: String(issue.priority), issue_type: issue.issue_type,
    labels: withoutHuman(issue.labels || []).sort().join(', ')};
}

// The human label has its own For human box, so the labels field never shows, adds or removes it.
const withoutHuman = names => names.filter(name => name !== HUMAN_LABEL);

// What the inputs hold now, in the same form as detailValues.
function inputValues() {
  const typed = {};
  for (const [field, id] of Object.entries(DETAIL_INPUTS)) typed[field] = byId(id).value;
  typed.title = typed.title.trim();
  typed.labels = withoutHuman(splitLabels(typed.labels)).sort().join(', ');
  return typed;
}

// An imported bead or old decision item can hold a type the select does not list. It gets its own option while open,
// so the select shows it and Save does not send an empty type.
function syncTypeOptions(type) {
  const select = byId('d-type');
  for (const option of [...select.options]) if (option.dataset.extra) option.remove();
  if ([...select.options].some(option => option.value === type)) return;
  const extra = document.createElement('option');
  extra.textContent = type;
  extra.dataset.extra = '1';
  select.append(extra);
}

function fillDetail(issue) {
  renderAttachments(null);
  fillDetailStatus(issue);
  syncTypeOptions(issue.issue_type);
  state.base = detailValues(issue);
  for (const [field, id] of Object.entries(DETAIL_INPUTS)) byId(id).value = state.base[field];
  syncHumanBox(issue);
  closeHumanNote();
  byId('d-reason').value = '';
  byId('d-comment').value = '';
  for (const id of ['d-dep-id', 'd-parent-id', 'd-child-id']) {
    byId(id).value = '';
    byId(id).removeAttribute('aria-invalid');
  }
  for (const id of ['d-parent', 'd-children', 'd-deps', 'd-comments', 'd-events']) byId(id).replaceChildren();
  for (const button of document.querySelectorAll('#detail .add-link')) {
    byId(button.getAttribute('aria-controls')).hidden = true;
    button.setAttribute('aria-expanded', 'false');
  }
  showParent('');
  closeEditors();
  renderTexts(issue);
  syncSave();
}

// Renders the read only texts and hides the ones that are empty.
function renderTexts(issue) {
  for (const [field, id] of Object.entries(MARKDOWN_TEXTS)) {
    byId(id).innerHTML = renderMarkdown(issue[field]);
    byId(id + '-block').hidden = !issue[field];
  }
}

// Renders what each text box holds into its view.
function renderViews() {
  for (const id of Object.values(MARKDOWN_INPUTS)) byId(id + '-view').innerHTML = renderMarkdown(byId(id).value);
}

function showEditor(id, editing) {
  byId(id).hidden = !editing;
  byId(id + '-view').hidden = editing;
  byId(id + '-edit').hidden = editing;
}

// Opens a text box with the caret at the start and its heading at the top of the view.
function editField(id) {
  const box = byId(id);
  showEditor(id, true);
  growEditors();
  box.focus({preventScroll: true});
  box.setSelectionRange(0, 0);
  box.scrollTop = 0;
  // The heading row sits two places above the box: heading, rendered view, box.
  const head = box.previousElementSibling.previousElementSibling;
  if (head.scrollIntoView) head.scrollIntoView({block: 'start'});
}

function closeEditors() {
  for (const id of Object.values(MARKDOWN_INPUTS)) showEditor(id, false);
  renderViews();
}

// Discard restores all fields so the saved view and inputs agree.
function cancelEdits() {
  for (const [field, id] of Object.entries(DETAIL_INPUTS)) byId(id).value = state.base[field];
  byId('d-title').removeAttribute('aria-invalid');
  if (state.errorField === 'd-title' || state.errorText.startsWith(SAVE_CLASH_PREFIX)) showError('');
  growEditors();
  closeEditors();
  syncSave();
  // A field changed elsewhere takes its new value, so the next Save does not clash again.
  const issue = state.issues.get(state.open);
  if (issue) refreshDetail(issue);
}

// Save is on only while a field differs from the saved value.
function syncSave() {
  const typed = inputValues();
  const bar = byId('d-save').closest('.save-bar');
  const hidden = !state.base || Object.keys(DETAIL_INPUTS).every(field => typed[field] === state.base[field]);
  const moveFocus = hidden && !bar.hidden && bar.contains(document.activeElement);
  bar.hidden = hidden;
  if (moveFocus) byId('d-heading').focus({preventScroll: true});
}

// A poll brought a new version of the open bead. Fields the user has not touched take the server value.
function refreshDetail(issue) {
  fillDetailStatus(issue);
  const server = detailValues(issue);
  const typed = inputValues();
  if (typed.issue_type === state.base.issue_type) syncTypeOptions(issue.issue_type);
  for (const [field, id] of Object.entries(DETAIL_INPUTS)) {
    if (typed[field] !== state.base[field]) continue;
    byId(id).value = server[field];
    state.base[field] = server[field];
  }
  syncHumanBox(issue);
  renderViews();
  renderTexts(issue);
  growEditors();
  syncSave();
}

// The box shows the saved label. While its own write runs a poll leaves it alone, so it does not flick back.
function syncHumanBox(issue) {
  if (!state.humanSaving) byId('d-human').checked = (issue.labels || []).includes(HUMAN_LABEL);
}

// Ticking For human adds the human label and unticking removes it, at once and with no Save.
// The box is off while the write runs. Afterwards it shows the saved state, so a refused write puts it back.
async function saveHuman() {
  const box = byId('d-human');
  const focused = document.activeElement === box;
  const label = [HUMAN_LABEL];
  state.humanSaving = true;
  box.disabled = true;
  await detailWrite('update', updateBody([state.open], {}, box.checked ? label : [], box.checked ? [] : label));
  state.humanSaving = false;
  const issue = state.issues.get(state.open);
  if (issue) syncHumanBox(issue);
  syncWritable();
  if (focused) box.focus();
}

// The For human note is a native popover. Returns whether it was open.
function closeHumanNote() {
  const note = byId('d-human-note');
  if (!note.matches(':popover-open')) return false;
  note.hidePopover();
  return true;
}

function repoOfId(id) {
  const owner = state.repos.find(repo => id.startsWith(repo.prefix + '-'));
  return owner ? owner.name : '';
}

const isFamily = dep => dep.dependency_type === 'parent-child';

function removeButton(thing, id, onRemove) {
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'edit link-remove';
  remove.textContent = '✕';
  remove.title = 'Remove';
  remove.setAttribute('aria-label', 'Remove ' + thing + ' ' + id);
  // The rebuilt list loses focus, so it goes to the row now in this place, or to + Add.
  remove.addEventListener('click', async () => {
    const open = state.open;
    const list = remove.closest('ul');
    const index = [...list.children].indexOf(remove.closest('li'));
    // A failed removal keeps the row, so focus stays where it is.
    if (!(await onRemove()) || state.open !== open) return;
    // The user may have moved on while the write ran.
    const links = list.closest('.links');
    if (document.activeElement !== document.body && !links.contains(document.activeElement)) return;
    const buttons = [...list.querySelectorAll('.link-remove')];
    const rows = [...list.children];
    const next = buttons.find(button => rows.indexOf(button.closest('li')) >= index) || buttons.at(-1);
    (next || links.querySelector('.add-link')).focus();
  });
  return remove;
}

// Keeping metadata separate lets the full title wrap below it.
function relationText(word, dep, openRepo, summary, type = '') {
  const meta = document.createElement('div');
  meta.className = 'link-meta';
  if (word) meta.append(span('rel-word', word));
  meta.append(idLink(dep.id, homeRepo(dep.id, openRepo)));
  if (type) meta.append(span('rel-type', type));
  meta.append(span('state state-' + dep.status, summary.replaceAll('_', ' ')));
  const title = document.createElement('div');
  title.className = 'link-title';
  title.textContent = dep.title;
  const row = document.createElement('li');
  row.className = 'link-row';
  row.append(meta, title);
  return row;
}

// `repo` is where the dep lives, '' when no known repo has the bead's prefix, and then the row has no Remove.
// `openRepo` is where the open bead lives.
function depRow(dep, relation, issueId, dependsOn, repo, openRepo) {
  const summary = (dep.dependency_type === 'blocks' ? '' : dep.dependency_type + ', ') + dep.status;
  const row = relationText(relation, dep, openRepo, summary);
  if (repo) {
    row.firstChild.append(removeButton('dependency', dep.id, () => changeDep('remove', issueId, dependsOn, dep.dependency_type, repo)));
  }
  return row;
}

// The repo that holds a bead: the loaded one, else the one its prefix names, else `fallback`.
function homeRepo(id, fallback) {
  const loaded = state.issues.get(id);
  return (loaded && loaded.repo) || repoOfId(id) || fallback;
}

// A chip button that opens the bead in this panel.
function idLink(id, repo) {
  const link = document.createElement('button');
  link.type = 'button';
  link.className = 'chip id-link';
  link.textContent = id;
  link.addEventListener('click', () => openLinked(id, repo));
  return link;
}

// A Parent or Children row: the id chip opens that bead, then its title and status. The heading says the relation.
// `repo` is where the edge lives and `openRepo` is where the open bead lives.
function familyRow(dep, thing, issueId, dependsOn, repo, openRepo) {
  const row = relationText('', dep, openRepo, dep.status, dep.issue_type);
  if (repo) row.firstChild.append(removeButton(thing, dep.id, () => changeDep('remove', issueId, dependsOn, dep.dependency_type, repo)));
  return row;
}

// Parent-child edges get the Parent and Children lists, so the Dependencies list leaves them out.
function renderDeps(item, repo) {
  const focused = document.activeElement;
  const list = focused.matches('.link-remove') ? focused.closest('ul') : null;
  const label = list && focused.getAttribute('aria-label');
  renderFamily(item, repo);
  const dependencies = (item.dependencies || []).filter(dep => !isFamily(dep));
  const dependents = (item.dependents || []).filter(dep => !isFamily(dep));
  byId('d-deps').replaceChildren(
    ...dependencies.map(dep => depRow(dep, 'Waits on', item.id, dep.id, repo, repo)),
    // A "needed by" dep belongs to the dependent, so its removal goes to the dependent's repo.
    ...dependents.map(dep => depRow(dep, 'Needed by', dep.id, item.id, repoOfId(dep.id), repo)));
  if (list) {
    const replacement = [...list.querySelectorAll('.link-remove')].find(button => button.getAttribute('aria-label') === label);
    if (replacement) replacement.focus({preventScroll: true});
  }
}

function renderFamily(item, repo) {
  const parents = (item.dependencies || []).filter(isFamily);
  const children = (item.dependents || []).filter(isFamily);
  byId('d-parent').replaceChildren(...parents.map(dep => familyRow(dep, 'parent', item.id, dep.id, repo, repo)));
  // A child edge belongs to the child, so its removal goes to the child's repo.
  byId('d-children').replaceChildren(...children.map(dep => familyRow(dep, 'child', dep.id, item.id,
    repoOfId(dep.id), repo)));
  showParent(parents.length ? parents[0].id : '');
}

// Keeps the current parent for a replace, and names the button after what it will do.
function showParent(id) {
  state.parent = id;
  byId('d-parent-set').textContent = id ? 'Change' : 'Set';
}

function renderComments(comments) {
  byId('d-comments').replaceChildren(...comments.map(comment => {
    const row = document.createElement('li');
    const head = document.createElement('div');
    head.className = 'sub';
    const author = document.createElement('b');
    author.textContent = comment.author;
    head.append(avatarFor(comment.author), author, span('', comment.created_at.replace('T', ' ').slice(0, 16)));
    const text = document.createElement('div');
    text.className = 'md';
    text.innerHTML = renderMarkdown(comment.text);
    row.append(head, text);
    return row;
  }));
}

async function loadDetailExtras(issue) {
  try {
    const query = '?id=' + encodeURIComponent(issue.id);
    const [items, comments] = await Promise.all([
      getJson(repoPath(issue.repo, 'show') + query + '&include_dependents=1'),
      getJson(repoPath(issue.repo, 'comments') + query),
    ]);
    if (state.open !== issue.id) return;
    renderDeps(items[0] || {}, issue.repo);
    renderAttachments(items[0] || {});
    renderComments(comments);
  } catch (error) {
    showError(error.message);
  }
}

// Opens a bead linked from the panel. One that the board did not load is read from its repo first.
async function openLinked(id, repo) {
  if (!state.issues.has(id)) {
    try {
      // An id with no known repo prefix has no repo to ask.
      const items = repo ? await getJson(repoPath(repo, 'show') + '?id=' + encodeURIComponent(id)) : [];
      if (!items[0]) throw new Error('No bead found with id ' + id + '.');
      state.issues.set(id, {...items[0], repo});
    } catch (error) {
      showError(error.message);
      return;
    }
  }

  // Full screen stays on and the hash follows the bead, with no new history entry.
  history.replaceState(history.state, '', beadUrl(id));
  await openDetail(id);
}

async function openDetail(id) {
  const issue = state.issues.get(id);
  if (!issue) return;
  state.open = id;
  syncWritable();
  byId('create').hidden = true;
  showError('');
  byId('d-title').removeAttribute('aria-invalid');
  fillDetail(issue);
  byId('detail').hidden = false;
  window.scrollTo(0, 0);
  growEditors();
  syncOpenPanel();
  // The heading takes focus, since a focused input pops the phone keyboard.
  byId('d-heading').focus();
  await loadDetailExtras(issue);
}

function openCard(id) {
  state.returnCard = id;
  // A card behind an open bead can still get a key. A second entry would make close land on the first bead.
  if (hashBeadId()) history.replaceState(history.state, '', beadUrl(id));
  else history.pushState({boardFull: true}, '', beadUrl(id));
  return openDetail(id);
}

// A full screen bead closes to the board, and its hash goes too.
function closePanels() {
  const creating = !byId('create').hidden;
  const id = state.returnCard || state.open;
  closeHumanNote();
  if (hashBeadId()) dropBeadHash();
  state.returnCard = null;
  state.open = null;
  byId('detail').hidden = true;
  byId('create').hidden = true;
  showError('');
  syncWritable();
  const card = id && findCard(id);
  if (creating) focusBoardAction();
  else if (card) card.focus();
}

// Sends one write about the open bead. `repo` is only set for a dep that lives in another repo.
function detailWrite(route, body, repo = '', fail = {}) {
  return detailRun(issue => post(repoPath(repo || issue.repo, route), body), fail);
}

// Plain words for the server refusals of the parent and child actions. Other texts pass through.
function familyError(message, kind, id) {
  if (/no issue found matching/.test(message)) return 'No bead found with id ' + id + '.';
  if (kind === 'dependency') return message;
  if (/would create a cycle/.test(message)) {
    return 'Cannot ' + (kind === 'parent' ? 'set this parent' : 'add this child') + '. It would make a loop.';
  }
  const second = /^(\S+) already has parent/.exec(message);
  return second ? second[1] + ' already has a parent. Remove it first.' : message;
}

// Runs `send` for the open bead, then polls and reloads its deps and comments. False when it failed.
// `fail` names the input to focus and a function that words the error.
async function detailRun(send, fail = {}) {
  const issue = state.issues.get(state.open);
  if (!issue) return false;
  const field = fail.field && byId(fail.field);
  const value = field?.value;
  const base = state.base;
  field?.removeAttribute('aria-invalid');
  try {
    await send(issue);
    showError('');
  } catch (error) {
    if (field && state.open === issue.id && state.base === base && field.value === value &&
        (/no issue found matching|would create a cycle|cannot depend on itself/.test(error.message) ||
         (fail.field === 'd-child-id' && /already has parent/.test(error.message)))) {
      field.setAttribute('aria-invalid', 'true');
    }
    showError(fail.explain ? fail.explain(error.message) : error.message, fail.field);
    return false;
  }
  await poll();
  await loadDetailExtras(state.issues.get(issue.id) || issue);
  return true;
}

async function saveDetail() {
  const issue = state.issues.get(state.open);
  if (!issue) return;
  const typed = inputValues();
  if (!typed.title) {
    byId('d-title').setAttribute('aria-invalid', 'true');
    showError('A bead needs a title.', 'd-title');
    return;
  }
  // Diff against the panel's base, not the live bead, so fields the user left alone never undo a change from elsewhere.
  const changed = Object.keys(DETAIL_INPUTS).filter(field => typed[field] !== state.base[field]);
  if (!changed.length) {
    closeEditors();
    return;
  }
  const server = detailValues(issue);
  const clash = changed.filter(field => server[field] !== state.base[field]);
  if (clash.length) {
    showError(SAVE_CLASH_PREFIX + clash.join(', ') + '. Reopen the bead.');
    return;
  }
  const set = {};
  for (const field of changed) {
    if (field !== 'labels') set[field] = field === 'priority' ? Number(typed.priority) : typed[field];
  }
  const before = splitLabels(state.base.labels);
  const after = splitLabels(typed.labels);
  const add = after.filter(name => !before.includes(name));
  const remove = before.filter(name => !after.includes(name));
  if (!(await detailWrite('update', updateBody([issue.id], set, add, remove)))) return;
  // The sent values are the new base, unless the user typed on while the write ran.
  const now = inputValues();
  for (const field of changed) {
    if (now[field] === typed[field]) state.base[field] = typed[field];
  }
  closeEditors();
  syncSave();
}

async function addComment() {
  const text = byId('d-comment').value.trim();
  if (!text) return;
  if (await detailWrite('comment', {id: state.open, text})) {
    byId('d-comment').value = '';
    growEditors();
  }
}

function changeDep(op, issueId, dependsOn, type, repo = '', fail = {}) {
  return detailWrite('dep', {op, issue: issueId, depends_on: dependsOn, type}, repo, fail);
}

async function addDependency() {
  const target = byId('d-dep-id').value.trim();
  if (target && await changeDep('add', state.open, target, byId('d-dep-type').value, '',
    {field: 'd-dep-id', explain: text => familyError(text, 'dependency', target)})) {
    byId('d-dep-id').value = '';
  }
}

// Sets the open bead's parent, or replaces the one it has. The field clears once the server took it.
async function setParent() {
  const target = byId('d-parent-id').value.trim();
  const old = state.parent;
  if (!target || target === old) return;
  const done = await detailRun(issue => (old ? replaceParent(issue, old, target)
    : postDep(issue.repo, 'add', issue.id, target)),
  {field: 'd-parent-id', explain: text => familyError(text, 'parent', target)});
  if (done) byId('d-parent-id').value = '';
}

// The server keeps one parent per bead, so the old edge goes first. A refused new parent puts the old one back.
async function replaceParent(issue, old, target) {
  await postDep(issue.repo, 'remove', issue.id, old);
  try {
    await postDep(issue.repo, 'add', issue.id, target);
  } catch (error) {
    // The refusal is what the user needs to see, so a failed put-back stays quiet.
    await postDep(issue.repo, 'add', issue.id, old).catch(() => {});
    throw error;
  }
}

function postDep(repo, op, child, parent) {
  return post(repoPath(repo, 'dep'), {op, issue: child, depends_on: parent, type: 'parent-child'});
}

// The edge belongs to the child, so it goes to the child's repo.
async function addChild() {
  const child = byId('d-child-id').value.trim();
  const fail = {field: 'd-child-id', explain: text => familyError(text, 'child', child)};
  if (child && await changeDep('add', child, state.open, 'parent-child', repoOfId(child), fail)) {
    byId('d-child-id').value = '';
  }
}

function closeBead() {
  return detailWrite('close', {ids: [state.open], reason: byId('d-reason').value.trim() || 'Closed', force: true});
}

function historyRow(event) {
  let text = event.ts.replace('T', ' ').slice(0, 16) + ' ' + event.op + (event.actor ? ' by ' + event.actor : '');
  if (event.dep) text += ': ' + event.dep.kind + ' ' + event.dep.target;
  if (event.comment) text += ': ' + event.comment.text.split('\n')[0];
  if (event.attachment) text += ': ' + event.attachment.name;
  if ((event.op === 'update' || event.op === 'close') && event.issue && event.issue.status) text += ': ' + event.issue.status;
  const row = document.createElement('li');
  row.textContent = text;
  return row;
}

async function showHistory() {
  const issue = state.issues.get(state.open);
  if (!issue) return;
  try {
    const events = await getJson(repoPath(issue.repo, 'events') + '?since=0&issue=' + encodeURIComponent(issue.id));
    byId('d-events').replaceChildren(...events.filter(event => event.issue_id === issue.id).reverse().map(historyRow));
  } catch (error) {
    showError(error.message);
  }
}

document.addEventListener('click', event => {
  if (suppressClick) {
    suppressClick = false;
    return;
  }
  const card = event.target.closest && event.target.closest('.card');
  if (card) openCard(card.dataset.id);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    // The browser would also close the note on this key, but the item stays open under it.
    if (closeHumanNote()) return;
    closePanels();
    return;
  }
  // Only the card itself, so a key pressed in something inside the card does not also open it.
  const card = event.target.classList && event.target.classList.contains('card') ? event.target : null;
  if (card && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault();
    openCard(card.dataset.id);
  }
});
for (const [field, id] of Object.entries(MARKDOWN_INPUTS)) {
  byId(id).addEventListener('input', growEditors);
  byId(id + '-edit').addEventListener('click', () => editField(id));
  byId(id).addEventListener('blur', () => {
    if (byId(id).value === state.base[field]) showEditor(id, false);
  });
}
for (const id of ['d-title', 'd-comment']) byId(id).addEventListener('input', growEditors);
byId('d-title').addEventListener('input', clearFieldError);
byId('d-title').addEventListener('keydown', event => {
  if (event.key === 'Enter') event.preventDefault();
});
for (const button of document.querySelectorAll('#detail .add-link')) {
  button.addEventListener('click', () => {
    const form = byId(button.getAttribute('aria-controls'));
    form.hidden = !form.hidden;
    button.setAttribute('aria-expanded', String(!form.hidden));
    if (!form.hidden) form.querySelector('input').focus();
  });
}
byId('d-cancel-edit').addEventListener('click', cancelEdits);
for (const id of Object.values(DETAIL_INPUTS)) {
  byId(id).addEventListener('input', syncSave);
  byId(id).addEventListener('change', syncSave);
}
window.addEventListener('resize', growEditorsOnNextFrame);
window.addEventListener('popstate', followBeadHash);
byId('d-close-panel').addEventListener('click', closePanels);
byId('backdrop').addEventListener('click', closePanels);
byId('d-save').addEventListener('click', saveDetail);
byId('d-comment-add').addEventListener('click', addComment);
byId('d-dep-add').addEventListener('click', addDependency);
// Chrome can leave a tall text box under the sticky bars or past the window bottom when its caret already shows.
byId('create').addEventListener('keyup', event => {
  // The scroll margins in the CSS keep clear of the bars.
  if (event.key === 'Tab') event.target.scrollIntoView?.({block: 'nearest'});
});
// Scrolls a control of an opened item out from under the sticky bars.
function keepClear(target) {
  sizeBars();
  // A hidden error bar measures 0. The 4px is the focus ring.
  const bottom = Math.max(...[document.querySelector('#detail .panel-head'), byId('d-error')].map(bar => bar.getBoundingClientRect().bottom));
  let rect = target.getBoundingClientRect();
  if (rect.top < bottom + 4 || rect.bottom > window.innerHeight - 4) {
    target.scrollIntoView?.({block: 'nearest'});
    rect = target.getBoundingClientRect();
  }
  // The save bar floats over the middle only, so a control beside it stays put. A tall box stops at the top bars.
  const save = document.querySelector('#detail .save-bar');
  const bar = save.getBoundingClientRect();
  if (!save.hidden && rect.left - 4 < bar.right && rect.right + 4 > bar.left) {
    const covered = Math.min(rect.bottom + 4 - bar.top, rect.top - 4 - bottom);
    if (covered > 0) window.scrollBy(0, covered);
  }
}
byId('d-body').addEventListener('keyup', event => {
  if (event.key === 'Tab') keepClear(event.target.closest('.attachment-error') || event.target);
});
byId('d-parent-set').addEventListener('click', setParent);
byId('d-child-add').addEventListener('click', addChild);
// Enter in an id field runs that field's action.
for (const [id, action] of [['d-parent-id', setParent], ['d-child-id', addChild], ['d-dep-id', addDependency]]) {
  byId(id).addEventListener('input', clearFieldError);
  byId(id).addEventListener('keydown', event => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    action();
  });
}
for (const id of ['error-dismiss', 'd-error-dismiss', 'c-error-dismiss']) byId(id).addEventListener('click', dismissError);
byId('d-close').addEventListener('click', closeBead);
byId('d-human').addEventListener('change', saveHuman);
// The note is fixed on screen and does not follow a scroll, so it would drift off its icon over other fields.
addEventListener('scroll', closeHumanNote, true);
addEventListener('resize', closeHumanNote);
byId('d-history').addEventListener('click', showHistory);
byId('d-status').addEventListener('change', () => {
  const issue = state.issues.get(state.open);
  if (issue && byId('d-status').value !== statusOf(issue)) moveTo(issue, byId('d-status').value);
});

// Opens the create panel with the current repo selected and the fields reset.
function openCreate() {
  if (!state.writable) return;
  byId('detail').hidden = true;
  state.open = null;
  const select = byId('c-repo');
  const open = state.repos.filter(repo => repoWritable(repo.name));
  select.replaceChildren(new Option('Choose a repo', ''), ...open.map(repo => new Option(repo.name, repo.name)));
  select.value = state.repo;
  for (const id of ['c-title', 'c-labels', 'c-assignee', 'c-parent', 'c-deps', 'c-description', 'c-acceptance']) byId(id).value = '';
  resetCreateFiles();
  for (const id of ['c-title', 'c-repo', 'c-deps', 'c-parent']) byId(id).removeAttribute('aria-invalid');
  byId('c-type').value = 'task';
  byId('c-priority').value = '2';
  byId('create').hidden = false;
  showError('');
  syncOpenPanel();
  byId('c-title').focus();
}

// Sends the new bead to the server. The panel stays open on error so the text is not lost.
async function submitCreate() {
  if (!state.writable || createFiles.busy) return;
  const title = byId('c-title').value.trim();
  if (!title) {
    byId('c-title').setAttribute('aria-invalid', 'true');
    showError('A bead needs a title.', 'c-title');
    return;
  }
  if (!byId('c-repo').value) {
    byId('c-repo').setAttribute('aria-invalid', 'true');
    showError('Pick a repo for the new bead.', 'c-repo');
    return;
  }
  const spec = {title, description: byId('c-description').value, acceptance_criteria: byId('c-acceptance').value,
    design: '', notes: '', priority: Number(byId('c-priority').value), issue_type: byId('c-type').value,
    labels: splitLabels(byId('c-labels').value), assignee: byId('c-assignee').value.trim(), parent: byId('c-parent').value.trim(), ephemeral: false,
    deps: splitLabels(byId('c-deps').value), external_ref: ''};
  const run = createFiles;
  const repo = byId('c-repo').value;
  showError('');
  lockCreate(run, true);
  let made;
  try {
    [made] = await post(repoPath(repo, 'create'), {owner: '', issues: [spec]});
  } catch (error) {
    lockCreate(run, false);
    if (createFiles === run) showCreateError(error, spec);
    else showBoardError('The new item was not created. ' + plainReason(error));
    return;
  }
  const failed = await sendCreateFiles(run, repo, made.id);
  lockCreate(run, false);
  if (createFiles !== run) {
    // The user closed the panel during the upload, so no item opens over what they do now.
    if (failed.length) showBoardError(made.id + ': ' + failedLine(failed.length));
  } else if (failed.length) {
    openWithFailedFiles(made, repo, failed);
  } else {
    showError('');
    byId('create').hidden = true;
    syncOpenPanel();
    focusBoardAction();
  }
  await poll();
}

// The server names only the unknown id. It checks the parent before the dependencies.
function showCreateError(error, spec) {
  const missing = /^no issue found matching "(.+)"$/.exec(error.message)?.[1];
  const field = !missing ? '' : spec.parent === missing ? 'c-parent'
    : spec.deps.some(dep => dep.split(':').pop().trim() === missing) ? 'c-deps' : '';
  if (!field) {
    showError(plainReason(error), 'c-submit');
    return;
  }
  byId(field).setAttribute('aria-invalid', 'true');
  showError((field === 'c-deps' ? 'Dependencies: ' : 'Parent id: ') + missing + ' does not exist.', field);
}

byId('new').addEventListener('click', openCreate);
byId('c-cancel').addEventListener('click', closePanels);
byId('c-submit').addEventListener('click', submitCreate);
for (const id of ['c-title', 'c-deps', 'c-parent']) byId(id).addEventListener('input', clearFieldError);
byId('c-repo').addEventListener('change', clearFieldError);

let streamBackoff = 2000;
function connectStream() {
  if (!window.EventSource) return;
  const source = new window.EventSource('/api/stream');
  source.onopen = () => {
    state.streaming = true;
    streamBackoff = 2000;
  };
  source.addEventListener('change', () => poll());
  source.onerror = () => {
    source.close();
    state.streaming = false;
    poll();
    setTimeout(connectStream, streamBackoff);
    streamBackoff = Math.min(streamBackoff * 2, 60000);
  };
}

setInterval(() => {
  if (!state.streaming) poll();
}, 5000);
// poll() skips a hidden tab, so a stream change seen while hidden is read when the tab shows again.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) poll();
});
connectStream();

forgetNeedsYou();
setNeedsYou(false);
showPhoneColumn('open');
init();
