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
  list.replaceChildren(...current.files.map(file => tiles.get(file.name) || attachmentTile(file)), ...current.rows);
}

function attachmentTile(file) {
  const entry = document.createElement('div');
  entry.className = 'attachment-entry';
  const tile = document.createElement('button');
  tile.type = 'button';
  tile.className = 'attachment-tile';
  tile.title = file.name;
  if (file.content_type.startsWith('image/')) {
    const image = document.createElement('img');
    image.src = file.url;
    image.setAttribute('loading', 'lazy');
    // The caption names the file, so a named image would be read twice.
    image.alt = '';
    tile.append(image);
  } else {
    const icon = document.createElement('span');
    icon.className = 'attachment-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = file.content_type === 'application/pdf' ? 'PDF' : 'MD';
    tile.append(icon);
  }
  const name = document.createElement('span');
  name.className = 'attachment-name';
  name.textContent = file.name;
  tile.append(name);
  if (file.content_type === 'application/pdf') tile.setAttribute('aria-label', file.name + ', opens in a new tab');
  tile.addEventListener('click', () => {
    if (file.content_type === 'application/pdf') window.open(file.url, '_blank', 'noopener');
    else openViewer(file, tile);
  });
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'attachment-delete edit';
  remove.setAttribute('aria-label', 'Delete ' + file.name);
  remove.textContent = '✕';
  remove.addEventListener('click', () => confirmAttachmentDelete(file, remove));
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
  if (byId('viewer').hidden) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopImmediatePropagation();
    closeViewer();
  } else if (event.key === 'Tab') {
    const controls = [...byId('viewer').querySelectorAll('button:not(:disabled),a[href]')];
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}, true);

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
  return attachmentState && state.open === attachmentState.id && !byId('detail').hidden && repoWritable(attachmentState.repo);
}

function uploadAttachments(files) {
  if (!canAttach()) return;
  const current = attachmentState;
  const batch = [...files].map(file => {
    const row = document.createElement('div');
    row.className = 'attachment-pending';
    const status = document.createElement('span');
    status.className = 'attachment-status';
    status.textContent = file.name + ' Uploading…';
    row.append(status);
    current.rows.push(row);
    return {file, row, status};
  });
  drawAttachments(current);
  current.queue = current.queue.then(async () => {
    for (const {file, row, status} of batch) {
      try {
        const error = attachmentError(file, current);
        if (error) throw new Error(error);
        const data = await fileBase64(file);
        let answer;
        try {
          answer = await post(repoPath(current.repo, 'attach'), {id: current.id, name: file.name, data}, {readonlyOnConflict: false});
        } catch (error) {
          throw new Error(file.name + ': ' + error.message);
        }
        current.files = current.files.filter(other => other.name !== answer.name);
        current.removed.delete(answer.name);
        current.files.push({...answer, url: repoPath(current.repo, 'attachment') + '?id=' + encodeURIComponent(current.id) + '&name=' + encodeURIComponent(answer.name)});
        current.rows = current.rows.filter(other => other !== row);
      } catch (error) {
        row.className = 'attachment-error';
        status.textContent = error.message;
        const dismiss = document.createElement('button');
        dismiss.type = 'button';
        dismiss.textContent = 'Dismiss';
        dismiss.setAttribute('aria-label', 'Dismiss error for ' + file.name);
        dismiss.addEventListener('click', () => {
          current.rows = current.rows.filter(other => other !== row);
          drawAttachments(current);
        });
        row.append(dismiss);
      }
      drawAttachments(current);
    }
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
    if (!canAttach() || !Array.from(event.dataTransfer?.types || []).includes('Files')) return;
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
  if (canAttach()) uploadAttachments(files);
});
