// Rewind - Upload: a video from elsewhere (a phone, the camera's own app), kept with one of the cameras.
'use strict';

let uploadRequest = null;

function openUpload() {
    const cameras = app.cameras || [];
    if (!cameras.length) {
        toast('No camera to link a video to yet', 'error');
        return;
    }
    const select = document.getElementById('up-camera');
    // The camera picked in the recorder, else the one used last time
    const wanted = rec.camera || lsGet('upload_camera') || '';
    select.innerHTML = cameras.map(c => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}${c.gone ? ' (gone)' : ''}</option>`).join('');
    document.getElementById('upload-form').reset();
    document.getElementById('up-starred').checked = true;
    if (cameras.some(c => c.id === wanted)) select.value = wanted;
    setUploadBusy(false);
    document.getElementById('upload').showModal();
}

function uploadFilePicked() {
    const file = document.getElementById('up-file').files[0];
    const hint = document.getElementById('up-when-hint');
    hint.textContent = file
        ? `${file.name} · ${fmtBytes(file.size)}. Empty: the time inside the video, else the file's date (${fmtOsdDate(Math.floor(file.lastModified / 1000))}).`
        : 'Empty: the time inside the video, else the file\'s own date.';
}

function setUploadBusy(busy, share) {
    const bar = document.getElementById('up-progress');
    bar.hidden = !busy;
    document.getElementById('up-send').disabled = busy;
    document.querySelectorAll('#upload-form .input, #upload-form .select, #up-starred').forEach(el => { el.disabled = busy; });
    if (!busy) return;
    bar.querySelector('i').style.width = `${(share || 0) * 100}%`;
    bar.querySelector('span').textContent = share === undefined || share >= 1
        ? 'Converting and making the preview…' : `Uploading ${num(share * 100)}%`;
}

function sendUpload(ev) {
    ev.preventDefault();
    const file = document.getElementById('up-file').files[0];
    const camera = document.getElementById('up-camera').value;
    if (!file || !camera) return;
    const when = document.getElementById('up-when').value;
    const form = new FormData();
    // The fields first: the server reads them before it stores the file
    form.append('camera_id', camera);
    if (when) form.append('ts', String(Math.floor(new Date(when).getTime() / 1000)));
    if (file.lastModified) form.append('modified', String(Math.floor(file.lastModified / 1000)));
    form.append('label', document.getElementById('up-label').value);
    form.append('note', document.getElementById('up-note').value);
    form.append('starred', document.getElementById('up-starred').checked ? '1' : '0');
    form.append('file', file);
    lsSet('upload_camera', camera);

    // XMLHttpRequest rather than fetch: it reports how far the upload is
    const xhr = new XMLHttpRequest();
    uploadRequest = xhr;
    xhr.open('POST', 'api/upload');
    xhr.upload.onprogress = e => { if (e.lengthComputable) setUploadBusy(true, e.loaded / e.total); };
    xhr.upload.onload = () => setUploadBusy(true, 1);
    xhr.onload = () => {
        uploadRequest = null;
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch (e) { /* not JSON: a proxy's error page */ }
        if (xhr.status !== 200 || !data.event) {
            setUploadBusy(false);
            toast(data.error || `Upload failed (HTTP ${xhr.status})`, 'error');
            return;
        }
        document.getElementById('upload').close();
        toast(data.event.starred ? 'Uploaded and starred: kept until you delete it' : 'Uploaded', 'success');
        // Show it straight away: its day in the recorder
        rec.day = isoDay(new Date(data.event.ts * 1000));
        switchTab('recorder');
        openEvent(data.event.id, false);
        loadStatus();
    };
    xhr.onerror = () => {
        uploadRequest = null;
        setUploadBusy(false);
        toast('Upload failed: the connection broke off', 'error');
    };
    setUploadBusy(true, 0);
    xhr.send(form);
}

function cancelUpload() {
    if (uploadRequest) {
        uploadRequest.abort();
        uploadRequest = null;
    }
    document.getElementById('upload').close();
}

// Escape closes the dialog: stop the upload with it
document.getElementById('upload').addEventListener('cancel', () => {
    if (uploadRequest) { uploadRequest.abort(); uploadRequest = null; }
});
