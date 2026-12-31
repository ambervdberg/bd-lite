let attachmentState = null;
let viewerTile = null;
let viewerVersion = 0;

function renderAttachments(item) {
  if (!item) {
    closeViewer();
    const issue = state.issues.get(state.open);
    attachmentState = {id: issue.id, repo: issue.repo, files: [], removed: new Set(), rows: [], queue: Promise.resolve()};
    byId('d-attachment-input').value = '';
    byId('d-attachment-drop').hidden = true;
  } else {
    // A late show response must keep local uploads and leave deleted files out.
    const files = (item.attachments || []).filter(file => !attachmentState.removed.has(file.name));
    attachmentState.files = [...files, ...attachmentState.files.filter(file => !files.some(other => other.name === file.name))];
  }
  drawAttachments(attachmentState);
}

function drawAttachments(current) {
  if (current !== attachmentState || state.open !== current.id) return;
  byId('d-attachments-count').textContent = current.files.length;
  byId('d-attachments-empty').hidden = !!(current.files.length || current.rows.length);
  const list = byId('d-attachments');
  const tiles = new Map([...list.querySelectorAll('.attachment-tile')].map(tile => [tile.title, tile.parentElement]));
  keepChildren(list, [...current.files.map(file => tiles.get(file.name) || attachmentTile(file)), ...current.rows]);
}

function keepChildren(list, wanted) {
  for (const child of [...list.children]) if (!wanted.includes(child)) child.remove();
  wanted.forEach((child, index) => {
    if (list.children[index] !== child) list.insertBefore(child, list.children[index] || null);
  });
}

function attachmentIcon(kind) {
  const icon = document.createElement('span');
  icon.className = 'attachment-icon';
  icon.setAttribute('aria-hidden', 'true');
  icon.textContent = kind;
  return icon;
}

function attachmentTile(file, removal = {label: 'Delete ', action: confirmAttachmentDelete}) {
  const entry = document.createElement('div');
  entry.className = 'attachment-entry';
  const tile = document.createElement(file.url || file.content_type.startsWith('image/') ? 'button' : 'div');
  if (tile.tagName === 'BUTTON') tile.type = 'button';
  tile.className = 'attachment-tile';
  tile.title = file.name;
  if (file.content_type.startsWith('image/')) {
    const image = document.createElement('img');
    if (file.url) image.src = file.url;
    image.setAttribute('loading', 'lazy');
    // The caption names the file, so a named image would be read twice.
    image.alt = '';
    tile.append(image);
  } else {
    tile.append(attachmentIcon(file.content_type === 'application/pdf' ? 'PDF' : 'MD'));
  }
  const name = document.createElement('span');
  name.className = 'attachment-name';
  name.textContent = file.name;
  tile.append(name);
  if (file.content_type === 'application/pdf') tile.setAttribute('aria-label', file.name + ', opens in a new tab');
  tile.addEventListener('click', () => {
    if (!file.url) return;
    if (file.content_type === 'application/pdf') window.open(file.url, '_blank', 'noopener');
    else openViewer(file, tile);
  });
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'attachment-delete edit';
  remove.setAttribute('aria-label', removal.label + file.name);
  remove.textContent = '✕';
  remove.addEventListener('click', () => removal.action(file, remove));
  entry.append(tile, remove);
  return entry;
}

function confirmAttachmentDelete(file, opener) {
  if (!canAttach()) return;
  const current = attachmentState;
  const version = ++viewerVersion;
  viewerTile = opener;
  byId('viewer-name').textContent = 'Delete attachment';
  const message = document.createElement('p');
  message.id = 'attachment-confirm-text';
  message.textContent = 'Delete ' + file.name + '? You cannot get it back.';
  const error = document.createElement('p');
  error.setAttribute('role', 'alert');
  error.className = 'danger';
  error.hidden = true;
  const actions = document.createElement('div');
  actions.className = 'actions';
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.id = 'attachment-confirm';
  remove.className = 'danger';
  remove.textContent = 'Delete';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.id = 'attachment-cancel';
  cancel.textContent = 'Cancel';
  cancel.addEventListener('click', closeViewer);
  remove.addEventListener('click', async () => {
    if (remove.disabled || !canAttach() || current !== attachmentState) return;
    remove.disabled = true;
    error.hidden = true;
    try {
      await post(repoPath(current.repo, 'attachment-delete'), {id: current.id, name: file.name}, {readonlyOnConflict: false});
      current.files = current.files.filter(other => other.name !== file.name);
      current.removed.add(file.name);
      if (version === viewerVersion) closeViewer();
      drawAttachments(current);
      if (current === attachmentState && state.open === current.id && byId('viewer').hidden) {
        (byId('d-attachments').querySelector('.attachment-tile') || byId('d-attachment-add')).focus();
      }
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      remove.disabled = false;
    }
  });
  actions.append(remove, cancel);
  byId('viewer-body').replaceChildren(message, error, actions);
  byId('viewer').classList.add('attachment-confirming');
  byId('viewer').setAttribute('role', 'alertdialog');
  byId('viewer').setAttribute('aria-describedby', 'attachment-confirm-text');
  byId('viewer').hidden = false;
  cancel.focus();
}

function closeViewer() {
  viewerVersion++;
  byId('viewer').hidden = true;
  byId('viewer').classList.remove('attachment-confirming');
  byId('viewer').setAttribute('role', 'dialog');
  byId('viewer').removeAttribute('aria-describedby');
  byId('viewer-body').replaceChildren();
  if (viewerTile && viewerTile.isConnected) viewerTile.focus();
  viewerTile = null;
}

async function openViewer(file, tile) {
  const version = ++viewerVersion;
  viewerTile = tile;
  const body = byId('viewer-body');
  body.replaceChildren();
  byId('viewer-name').textContent = file.name;
  byId('viewer').hidden = false;
  byId('viewer-close').focus();
  if (file.content_type.startsWith('image/')) {
    const image = document.createElement('img');
    image.src = file.url;
    image.alt = file.name;
    body.append(image);
    return;
  }
  body.textContent = 'Loading…';
  try {
    const response = await fetch(file.url);
    const text = await response.text();
    if (!response.ok) {
      let message = 'HTTP ' + response.status;
      try { message = JSON.parse(text).error || message; } catch {}
      throw new Error(message);
    }
    if (version !== viewerVersion) return;
    const markdown = document.createElement('div');
    markdown.className = 'md';
    markdown.innerHTML = renderMarkdown(text);
    body.replaceChildren(markdown);
  } catch (error) {
    if (version === viewerVersion) body.textContent = 'Could not read ' + file.name + ': ' + error.message;
  }
}

byId('viewer-close').addEventListener('click', closeViewer);
byId('viewer').addEventListener('click', event => {
  if (event.target === byId('viewer')) closeViewer();
});
// Capture Escape before the board's handler closes the item panel.
document.addEventListener('keydown', event => {
  const panel = !byId('viewer').hidden ? byId('viewer') : !byId('create').hidden ? byId('create') : null;
  if (!panel) return;
  if (event.key === 'Escape') {
    if (panel !== byId('viewer')) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    closeViewer();
  } else if (event.key === 'Tab') {
    trapTab(event, panel);
  }
}, true);

function trapTab(event, panel) {
  const controls = [...panel.querySelectorAll('button,input,textarea,select,a[href],[tabindex]')]
    .filter(control => !control.disabled && control.tabIndex >= 0 && !control.closest('[hidden]'));
  const at = controls.indexOf(document.activeElement);
  if (at < 0 || (event.shiftKey ? at === 0 : at === controls.length - 1)) {
    event.preventDefault();
    controls[event.shiftKey ? controls.length - 1 : 0]?.focus();
  }
}

function attachmentError(file, current) {
  if (file.size > 10 * 1024 * 1024) return file.name + ' is ' + (file.size / (1024 * 1024)).toFixed(1) + ' MB. The limit is 10 MB.';
  if (!file.name || [...file.name].length > 200 || /^[.]|[/\\\x00-\x1f\x7f-\x9f]/.test(file.name)) {
    return file.name + ': Use a file name of 1 to 200 characters with no leading dot, slashes or control characters.';
  }
  if (!/\.(png|jpe?g|gif|webp|pdf|md)$/i.test(file.name)) {
    return file.name + ' is not a PNG, JPEG, WebP, GIF, PDF or Markdown file.';
  }
  if (current.files.some(other => other.name === file.name)) return file.name + ' is already on this item. Rename the file first.';
  return '';
}

function fileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(reader.error || new Error('Could not read file'));
    reader.readAsDataURL(file);
  });
}

function canAttach() {
  return attachmentState && state.open === attachmentState.id && !byId('detail').hidden && state.writable && repoWritable(attachmentState.repo);
}

function uploadAttachments(files) {
  if (!canAttach()) return;
  const current = attachmentState;
  const batch = [...files].map(file => uploadRow(current, file));
  drawAttachments(current);
  current.queue = current.queue.then(async () => {
    for (const entry of batch) await entry.send(true);
  });
}

byId('d-attachment-add').addEventListener('click', () => {
  if (canAttach()) byId('d-attachment-input').click();
});
byId('d-attachment-input').addEventListener('change', event => {
  uploadAttachments(event.target.files);
  event.target.value = '';
});
for (const type of ['dragenter', 'dragover']) {
  byId('detail').addEventListener(type, event => {
    if (!canAttach() || !byId('viewer').hidden || !Array.from(event.dataTransfer?.types || []).includes('Files')) return;
    event.preventDefault();
    byId('d-attachment-drop').textContent = 'Drop files to attach to ' + attachmentState.id;
    byId('d-attachment-drop').hidden = false;
  });
}
byId('detail').addEventListener('dragleave', event => {
  if (!event.relatedTarget || !byId('detail').contains(event.relatedTarget)) byId('d-attachment-drop').hidden = true;
});
byId('detail').addEventListener('drop', event => {
  byId('d-attachment-drop').hidden = true;
  const files = event.dataTransfer?.files;
  if (!files?.length) return;
  // Without this a file dropped on a read only board opens in the tab and leaves the board.
  event.preventDefault();
  if (canAttach() && byId('viewer').hidden) uploadAttachments(files);
});

const plainReason = error => error instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(error.message)
  ? 'The server gave no answer.' : error.message;
const failedLine = count => 'The item was created, but ' + (count === 1 ? '1 file was' : count + ' files were') + ' not added.';
// A file the server refuses for good has no Try again button.
const groupLine = rows => rows.length
  ? failedLine(rows.length) + (rows.some(row => row.querySelector('.edit')) ? ' Try again below.' : '') : '';

function rowButton(label, name, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.setAttribute('aria-label', label + ': ' + name);
  button.addEventListener('click', action);
  return button;
}

// The text and the buttons of a file that waits or failed.
function fileRow(className, text) {
  const row = document.createElement('div');
  row.className = className;
  const status = document.createElement('span');
  status.className = 'attachment-status';
  status.textContent = text;
  const actions = document.createElement('span');
  actions.className = 'row-actions';
  row.append(status, actions);
  return {row, status, actions};
}

// One file on its way to the open item. The row stays the same element from the first try to the last, so a
// button in it keeps focus. `group` holds the rows that failed right after Create and the line at the top about them.
function uploadRow(current, file, group = null) {
  const {row, status, actions} = fileRow('attachment-pending', file.name + ' Uploading…');
  current.rows.push(row);
  let busy = false;
  const visible = () => current === attachmentState && state.open === current.id;
  const updateLine = () => {
    if (!group?.line) return;
    const old = group.line;
    group.line = groupLine(group.rows);
    if (group.line !== old && visible() && state.errorText === old) showError(group.line);
  };
  const end = () => {
    const focused = row.contains(document.activeElement);
    const rows = current.rows.filter(other => other.classList.contains('attachment-error'));
    const at = rows.indexOf(row);
    current.rows = current.rows.filter(other => other !== row);
    if (group) group.rows = group.rows.filter(other => other !== row);
    updateLine();
    drawAttachments(current);
    if (focused && visible()) {
      const left = rows.filter(other => other !== row);
      (left[Math.min(at, left.length - 1)]?.querySelector('button') || byId('d-attachment-add')).focus({preventScroll: true});
    }
  };
  const dismiss = rowButton('Dismiss', file.name, () => { if (!busy) end(); });
  const retry = rowButton('Try again', file.name, () => { if (canAttach()) send(); });
  retry.className = 'edit';
  const fail = (error, client = false) => {
    busy = false;
    row.className = 'attachment-error';
    const kinds = {png: 'PNG', jpg: 'JPEG', jpeg: 'JPEG', gif: 'GIF', webp: 'WebP', pdf: 'PDF', md: 'Markdown'};
    const reason = error.status === 415 ? 'It is not a valid ' + kinds[file.name.split('.').pop().toLowerCase()] + ' file.' : plainReason(error);
    const text = reason.charAt(0).toUpperCase() + reason.slice(1);
    status.textContent = client ? error.message : file.name + ' was not added. ' + text + (/[.!?]$/.test(text) ? '' : '.');
    const permanent = client || [400, 413, 415].includes(error.status) || error.status === 409 && /already exists/i.test(error.message);
    const moveFocus = permanent && document.activeElement === retry && visible();
    if (moveFocus && !dismiss.isConnected) actions.append(dismiss);
    if (moveFocus) dismiss.focus({preventScroll: true});
    keepChildren(actions, permanent ? [dismiss] : [retry, dismiss]);
    for (const button of [retry, dismiss]) button.removeAttribute('aria-disabled');
    updateLine();
    drawAttachments(current);
  };
  const send = async (check = false) => {
    if (busy) return;
    if (check) {
      const error = attachmentError(file, current);
      if (error) { fail(new Error(error), true); return; }
    }
    busy = true;
    status.textContent = file.name + ' Uploading…';
    for (const button of [retry, dismiss]) button.setAttribute('aria-disabled', 'true');
    try {
      const answer = await post(repoPath(current.repo, 'attach'), {id: current.id, name: file.name, data: await fileBase64(file)}, {readonlyOnConflict: false});
      current.files = current.files.filter(other => other.name !== answer.name);
      current.removed.delete(answer.name);
      current.files.push({...answer, url: repoPath(current.repo, 'attachment') + '?id=' + encodeURIComponent(current.id) + '&name=' + encodeURIComponent(answer.name)});
      busy = false;
      end();
    } catch (error) {
      fail(error);
    }
  };
  return {row, send, fail};
}

function resetCreateFiles() {
  createFiles = {files: [], busy: false};
  lockCreate(createFiles, false);
  drawCreateFiles();
}

function lockCreate(run, on) {
  run.busy = on;
  if (run !== createFiles) return;
  for (const control of byId('create').querySelectorAll('input,select,textarea,button:not(#c-cancel,#c-error-dismiss)')) control.disabled = on;
  byId('create').toggleAttribute('data-busy', on);
  byId('c-submit').textContent = on ? 'Creating…' : 'Create';
  if (on) byId('c-heading').focus({preventScroll: true});
  byId('c-drop').hidden = true;
}

function drawCreateFiles() {
  keepChildren(byId('c-files'), createFiles.files.map(entry => entry.element));
  const good = createFiles.files.filter(entry => !entry.error).length;
  const bad = createFiles.files.length - good;
  const files = count => count === 1 ? '1 file' : count + ' files';
  byId('c-files-note').textContent = [good && files(good) + ' added.', bad && files(bad) + ' will not be added.'].filter(Boolean).join(' ');
}

function addCreateFiles(files, scroll = true) {
  const run = createFiles;
  if (run.busy || byId('create').hidden || !state.writable || !byId('viewer').hidden) return;
  for (const file of files) {
    const duplicate = run.files.some(other => !other.error && other.file.name === file.name);
    const entry = {file, error: duplicate ? 'A file named ' + file.name + ' is already added. To add both, rename one.'
      : attachmentError(file, {files: []})};
    const drop = () => {
      if (run.busy) return;
      run.files = run.files.filter(other => other !== entry);
      drawCreateFiles();
      byId('c-file-add').focus();
    };
    if (entry.error) {
      const {row, actions} = fileRow('attachment-error', entry.error);
      actions.append(rowButton('Dismiss', file.name, drop));
      entry.element = row;
    } else {
      const type = /\.pdf$/i.test(file.name) ? 'application/pdf' : /\.md$/i.test(file.name) ? 'text/markdown' : 'image/png';
      const shown = {name: file.name, content_type: type, url: ''};
      const tile = attachmentTile(shown, {label: 'Remove ', action: drop});
      const open = tile.firstElementChild;
      if (type === 'image/png') {
        // Only the preview waits for the read, so Create right after a pick still sends the file.
        const image = open.querySelector('img');
        // An unreadable image opens nothing, so its tile is no button, the same as a PDF here.
        const plain = () => {
          const box = document.createElement('div');
          box.className = open.className;
          box.title = open.title;
          box.append(attachmentIcon(file.name.split('.').pop().toUpperCase()), open.querySelector('.attachment-name'));
          open.replaceWith(box);
        };
        image.addEventListener('error', plain, {once: true});
        fileBase64(file).then(data => { shown.url = 'data:' + (file.type || type) + ';base64,' + data; image.src = shown.url; })
          .catch(error => { plain(); console.error(error); });
      }
      entry.element = tile;
    }
    run.files.push(entry);
  }
  drawCreateFiles();
  if (scroll) byId('c-files-block').scrollIntoView?.({block: 'end'});
}

async function sendCreateFiles(run, repo, id) {
  const failed = [];
  const files = run.files.filter(entry => !entry.error);
  for (const [index, {file}] of files.entries()) {
    if (run === createFiles) byId('c-files-note').textContent = 'Adding file ' + (index + 1) + ' of ' + files.length + '…';
    try {
      await post(repoPath(repo, 'attach'), {id, name: file.name, data: await fileBase64(file)}, {readonlyOnConflict: false});
    } catch (failure) {
      failed.push({file, error: failure});
    }
  }
  return failed;
}

function openWithFailedFiles(made, repo, failed) {
  const id = made.id;
  if (!state.issues.has(id)) state.issues.set(id, {...made, repo});
  const opened = openCard(id);
  const current = attachmentState;
  const group = {rows: [], line: ''};
  const rows = group.rows = failed.map(({file, error}) => {
    const entry = uploadRow(current, file, group);
    entry.fail(error);
    return entry.row;
  });
  drawAttachments(current);
  group.line = groupLine(rows);
  showError(group.line);
  rows[0].querySelector('button').focus({preventScroll: true});
  const scroll = () => byId('d-attachments-block').scrollIntoView?.({block: 'start'});
  scroll();
  opened.then(() => {
    if (current === attachmentState && state.open === id && rows.some(row => row.contains(document.activeElement))) scroll();
  });
}

byId('c-file-add').addEventListener('click', () => byId('c-file-input').click());
byId('c-file-input').addEventListener('change', event => {
  addCreateFiles([...event.target.files]);
  event.target.value = '';
});

// The panel is narrow, so the whole window takes the drop while it is open.
const holdsFiles = event => Array.from(event.dataTransfer?.types || []).includes('Files');
for (const type of ['dragenter', 'dragover']) {
  window.addEventListener(type, event => {
    if (byId('create').hidden || !holdsFiles(event)) return;
    event.preventDefault();
    byId('c-drop').hidden = createFiles.busy || !byId('viewer').hidden || !state.writable;
  });
}
window.addEventListener('dragleave', event => { if (!event.relatedTarget) byId('c-drop').hidden = true; });
window.addEventListener('drop', event => {
  byId('c-drop').hidden = true;
  if (byId('create').hidden || !holdsFiles(event)) return;
  event.preventDefault();
  addCreateFiles([...event.dataTransfer.files]);
});

let pasteCount = 0;
// A paste that also holds text stays a text paste, such as cells copied from a sheet.
document.addEventListener('paste', event => {
  const data = event.clipboardData;
  if (!data?.files.length || Array.from(data.types || []).includes('text/plain') || data.getData('text/plain') || !byId('viewer').hidden) return;
  const creating = !byId('create').hidden;
  if (creating ? createFiles.busy || !state.writable : !canAttach()) return;
  event.preventDefault();
  const stamp = new Date().toTimeString().slice(0, 8).replaceAll(':', '');
  const files = [...data.files].map(file => file.type.startsWith('image/') && /^image\.\w+$/.test(file.name)
    ? new File([file], 'screenshot-' + stamp + '-' + ++pasteCount + file.name.slice(5), {type: file.type}) : file);
  // The field in use stays in view. The line by Create says the image is in.
  if (creating) addCreateFiles(files, !document.activeElement.matches('input,textarea,select'));
  else {
    uploadAttachments(files);
    if (!document.activeElement.matches('input,textarea,select')) byId('d-attachments-block').scrollIntoView?.({block: 'nearest'});
  }
});
