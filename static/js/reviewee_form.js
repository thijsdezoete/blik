/**
 * The form that adds a reviewee, when the organization has people who only review others.
 *
 * The email says who it is: with the email of a reviewer, the form makes that reviewer a reviewee.
 * Choosing a reviewer from the suggestions fills in the form. The server decides by the email too.
 */
(function () {
    'use strict';

    const reviewers = JSON.parse(document.querySelector('[data-field-name="email"]').dataset.options);
    const button = document.getElementById('saveReviewee');
    const buttonText = button.textContent;
    const help = document.getElementById('reviewerHelp');
    const field = id => document.getElementById(id);

    function set(id, value) {
        field(id).value = value;
        // The department field forgets a new department that was made for another text.
        if (id === 'department') field(id).dispatchEvent(new Event('input', { bubbles: true }));
    }

    function show() {
        const email = field('email').value.trim().toLowerCase();
        const person = reviewers.find(r => r.email === email);
        button.textContent = person ? interpolate(gettext('Make %(name)s a reviewee'), person, true) : buttonText;
        help.textContent = person ? interpolate(
            gettext('%(name)s already gives feedback as a reviewer. Earlier answers stay as they are.'), person, true) : '';
        help.hidden = !person;
        return person;
    }

    document.addEventListener('suggest-field:choose', e => {
        if (!e.detail.email) return;  // a department
        ['name', 'email', 'department', 'language'].forEach(id => set(id, e.detail[id]));
        show();
    });
    document.addEventListener('input', e => {
        if (e.target.id !== 'email') return;
        const person = show();
        // The email was typed: what is in the form already stays.
        if (person) ['name', 'department', 'language'].forEach(id => { if (!field(id).value) set(id, person[id]); });
    });
    // The browser can bring the page back with the fields filled in.
    window.addEventListener('pageshow', show);
})();
