// The Emails page: the list of emails, the placeholder buttons, and the text that was not saved.
(function () {
    'use strict';

    // The list of emails loads the page of the chosen email.
    document.querySelectorAll('[data-submit-on-change]').forEach(function (field) {
        field.addEventListener('change', function () { field.form.submit(); });
    });

    const form = document.getElementById('emailTexts');
    if (!form) return;

    const fields = Array.from(form.querySelectorAll('[data-passage]'));
    const notice = form.querySelector('[data-draft-notice]');
    const key = form.dataset.draftKey;

    // The preview and the draft follow an input event.
    function changed(field) {
        field.dispatchEvent(new Event('input', {bubbles: true}));
    }

    // A placeholder goes to the cursor of the field that was used last.
    let last = fields.find(function (field) { return field.name === 'opening'; });
    fields.forEach(function (field) {
        field.addEventListener('focus', function () { last = field; });
    });
    form.querySelectorAll('[data-insert]').forEach(function (button) {
        button.addEventListener('click', function () {
            last.focus();
            last.setRangeText(button.dataset.insert, last.selectionStart, last.selectionEnd, 'end');
            changed(last);
        });
    });

    form.querySelectorAll('[data-confirm]').forEach(function (button) {
        button.addEventListener('click', function (event) {
            if (!window.confirm(button.dataset.confirm)) event.preventDefault();
        });
    });

    // Nothing is saved until the user saves. Until then the browser keeps the texts, one entry
    // for each organization, email and language. localStorage can fail (private mode): the
    // form works without it.
    function storage(action) {
        try { return action(window.localStorage); } catch (error) { return null; }
    }

    function keep() {
        const texts = {};
        fields.forEach(function (field) { texts[field.name] = field.value; });
        storage(function (store) { store.setItem(key, JSON.stringify(texts)); });
    }

    function forget() {
        storage(function (store) { store.removeItem(key); });
        notice.hidden = true;
    }

    const draft = storage(function (store) { return JSON.parse(store.getItem(key)); });
    const differs = draft && fields.some(function (field) {
        return typeof draft[field.name] === 'string' && draft[field.name] !== field.value;
    });

    if (differs) notice.hidden = false;
    else if (draft) forget();

    // The page came back with a problem: the texts in the fields are not saved.
    if (form.hasAttribute('data-unsaved')) keep();

    form.addEventListener('input', function (event) {
        if (!event.target.matches('[data-passage]')) return;
        // The texts in the fields are the draft now. A user who types past the notice does not want the older one.
        notice.hidden = true;
        keep();
    });
    form.addEventListener('submit', forget);

    notice.querySelector('[data-draft-restore]').addEventListener('click', function () {
        fields.forEach(function (field) {
            if (typeof draft[field.name] === 'string') field.value = draft[field.name];
        });
        // The preview follows, and the restored texts are the draft until the user saves.
        changed(fields[0]);
    });
    notice.querySelector('[data-draft-forget]').addEventListener('click', forget);
})();
