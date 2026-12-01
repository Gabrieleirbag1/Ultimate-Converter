// Real-time progress bar of the conversions (convert page) and downloads (web page).
// The form is posted with XMLHttpRequest (to follow the upload), the server answers
// with the id of a background job, then /progress/<job_id>/ is polled until the job ends.

const POLL_INTERVAL_MS = 500;

function progressElements() {
    return {
        container: document.getElementById('progress'),
        track: document.getElementById('progress-track'),
        fill: document.getElementById('progress-fill'),
        stage: document.getElementById('progress-stage'),
        percent: document.getElementById('progress-percent'),
        detail: document.getElementById('progress-detail'),
        submit: document.getElementById('submit-button'),
    };
}

function showProgress(stage, percent, detail) {
    const el = progressElements();
    el.container.hidden = false;
    el.submit.style.display = 'none';
    el.stage.textContent = stage;
    el.detail.textContent = detail || '';

    if (percent === null || percent === undefined) {
        // Unknown progress: animated indeterminate bar
        el.track.classList.add('indeterminate');
        el.fill.style.width = '';
        el.percent.textContent = '';
        el.track.removeAttribute('aria-valuenow');
    } else {
        el.track.classList.remove('indeterminate');
        el.fill.style.width = percent + '%';
        el.percent.textContent = Math.floor(percent) + '%';
        el.track.setAttribute('aria-valuenow', Math.floor(percent));
    }
}

function hideProgress() {
    const el = progressElements();
    el.container.hidden = true;
    el.submit.style.display = '';
    el.fill.style.width = '0%';
}

function progressError(message) {
    hideProgress();
    displayFlashMessage(message || 'An error occurred. Please try again.');
}

function pollProgress(jobId) {
    fetch(`/progress/${jobId}/`, { headers: { 'Accept': 'application/json' } })
        .then(response => response.json())
        .then(job => {
            if (job.status === 'done' && job.redirect) {
                showProgress('Done', 100, '');
                window.location.href = job.redirect;
            } else if (job.status === 'running') {
                showProgress(job.stage, job.percent, job.detail);
                setTimeout(() => pollProgress(jobId), POLL_INTERVAL_MS);
            } else {
                progressError(job.error);
            }
        })
        .catch(() => setTimeout(() => pollProgress(jobId), POLL_INTERVAL_MS * 4));
}

function submitWithProgress(event) {
    const form = event.target;
    event.preventDefault();

    const request = new XMLHttpRequest();
    request.open(form.method, form.action);
    request.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
    request.responseType = 'json';

    const hasFile = form.querySelector('input[type="file"]') !== null;
    showProgress(hasFile ? 'Uploading' : 'Starting', hasFile ? 0 : null, '');

    if (hasFile) {
        request.upload.addEventListener('progress', e => {
            if (e.lengthComputable) {
                showProgress('Uploading', e.loaded / e.total * 100, '');
            }
        });
        request.upload.addEventListener('load', () => showProgress('Starting', null, ''));
    }

    request.addEventListener('load', () => {
        const body = request.response || {};
        if (request.status === 202 && body.job_id) {
            pollProgress(body.job_id);
        } else if (request.status === 413) {
            progressError('The file is too large.');
        } else {
            progressError(body.error);
        }
    });
    request.addEventListener('error', () => progressError('Could not reach the server. Please try again.'));

    request.send(new FormData(form));
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('form[data-progress]').forEach(form => {
        form.addEventListener('submit', submitWithProgress);
    });
});
