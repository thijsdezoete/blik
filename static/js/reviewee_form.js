(function () {
    'use strict';

    const reviewers = JSON.parse(document.querySelector('[data-field-name="email"]').dataset.options);
    const button = document.getElementById('saveReviewee');
    const buttonText = button.textContent;
    const help = document.getElementById('reviewerHelp');
    const field = id => document.getElementById(id);

    function set(id, value) {
        field(id).value = value;
        if (id === 'department') {
            field(id).dispatchEvent(new Event('input', { bubbles: true }));
            field(id).closest('[data-suggest-field]')._pickerInstance._stopSearch();
        }
    }

    function show() {
        const email = field('email').value.trim().toLowerCase();
        const person = reviewers.find(r => r.email === email);
        button.textContent = person ? interpolate(gettext('Make %(name)s a reviewee'), person, true) : buttonText;
        help.textContent = person ? interpolate(
            gettext('%(name)s is already in Blik as a reviewer. Earlier answers stay as they are.'), person, true) : '';
        help.hidden = !person;
        return person;
    }

    document.addEventListener('suggest-field:choose', e => {
        if (!e.detail.email) return;
        ['name', 'email', 'department', 'language'].forEach(id => set(id, e.detail[id]));
        show();
    });
    document.addEventListener('input', e => {
        if (e.target.id !== 'email') return;
        const person = show();
        if (person) ['name', 'department', 'language'].forEach(id => { if (!field(id).value) set(id, person[id]); });
    });
    window.addEventListener('pageshow', show);
})();
