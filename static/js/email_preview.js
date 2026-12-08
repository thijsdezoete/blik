// Email previews, and the dialog that asks for the sender's names before a form sends email.
(function () {
    'use strict';

    // The fields that change the email are in the same form or dialog as the preview.
    function scopeOf(box) {
        return box.closest('form, dialog') || document;
    }

    function refresh(box) {
        const url = new URL(box.dataset.emailPreview, location.href);
        const scope = scopeOf(box);
        const options = {headers: {'Accept': 'application/json'}};
        // Texts that do not fit in a URL go as a POST, with the CSRF token of their form.
        const data = box.hasAttribute('data-email-preview-post') ? new FormData() : url.searchParams;
        scope.querySelectorAll('[data-preview-field]').forEach(function (field) {
            if (field.value) data.set(field.name, field.value);
        });
        if (data instanceof FormData) {
            data.set('csrfmiddlewaretoken', scope.querySelector('[name="csrfmiddlewaretoken"]').value);
            options.method = 'POST';
            options.body = data;
        }
        fetch(url, options)
            .then(function (response) { return response.json(); })
            .then(function (email) {
                box.querySelector('[data-email-subject]').textContent = email.subject;
                box.querySelector('iframe').srcdoc = email.html;
                const text = box.querySelector('[data-email-text]');
                if (text) text.textContent = email.text;
            })
            .catch(function () { /* The preview is a help. The form works without it. */ });
    }

    // Binds the preview boxes inside an element. A box is bound once, so a second call for the same box does nothing.
    // The pages that put a dialog on the screen after load (a search) call it for that dialog.
    function bindPreviews(root) {
        root.querySelectorAll('[data-email-preview]').forEach(function (box) {
            if (box.dataset.emailPreviewBound) return;
            box.dataset.emailPreviewBound = '1';
            let timer;
            function later(event) {
                if (!event.target.matches('[data-preview-field]')) return;
                clearTimeout(timer);
                timer = setTimeout(function () { refresh(box); }, 250);
            }
            scopeOf(box).addEventListener('input', later);
            scopeOf(box).addEventListener('change', later);
            // The HTML version or the plain-text version of the email.
            box.querySelectorAll('[data-email-view]').forEach(function (button) {
                button.addEventListener('click', function () {
                    const asText = button.dataset.emailView === 'text';
                    box.querySelector('iframe').hidden = asText;
                    box.querySelector('[data-email-text]').hidden = !asText;
                    box.querySelectorAll('[data-email-view]').forEach(function (other) {
                        if (other === button) other.setAttribute('aria-current', 'true');
                        else other.removeAttribute('aria-current');
                    });
                });
            });
            if (box.hasAttribute('data-email-preview-shown')) {
                // A box in a closed dialog or a hidden element is not on the screen: fill it the first time it is.
                if (!('IntersectionObserver' in window)) {
                    refresh(box);
                } else {
                    const observer = new IntersectionObserver(function (entries) {
                        if (!entries.some(function (entry) { return entry.isIntersecting; })) return;
                        observer.disconnect();
                        refresh(box);
                    });
                    observer.observe(box);
                }
            } else if (!box.hasAttribute('data-email-preview-lazy')) {
                refresh(box);
            }
        });
    }

    window.bindEmailPreviews = bindPreviews;
    bindPreviews(document);

    const dialog = document.getElementById('senderIdentityDialog');
    if (!dialog) return;

    const box = dialog.querySelector('[data-email-preview]');
    const error = dialog.querySelector('[data-identity-error]');
    let waiting = null;
    let saved = false;

    // In the capture phase, so that no other handler of the form runs before the names are saved.
    document.addEventListener('submit', function (event) {
        const form = event.target;
        const kind = (event.submitter && event.submitter.dataset.sendsMail) || form.dataset.sendsMail;
        if (saved || !kind || dialog.contains(form)) return;
        event.preventDefault();
        event.stopPropagation();
        waiting = {form: form, submitter: event.submitter};
        const url = new URL(box.dataset.emailPreview, location.href);
        url.searchParams.set('kind', kind);
        box.dataset.emailPreview = url.pathname + url.search;
        refresh(box);
        dialog.showModal();
    }, true);

    dialog.querySelector('[data-identity-cancel]').addEventListener('click', function () { dialog.close(); });

    dialog.querySelector('form').addEventListener('submit', function (event) {
        event.preventDefault();
        fetch(event.target.action, {method: 'POST', body: new FormData(event.target)})
            .then(function (response) {
                if (!response.ok) throw new Error(response.status);
                saved = true;
                dialog.close();
                waiting.form.requestSubmit(waiting.submitter);
            })
            .catch(function () { error.hidden = false; });
    });
})();
