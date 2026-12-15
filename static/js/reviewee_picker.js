/**
 * RevieweePicker — autocomplete chip component for selecting existing
 * Reviewee records (or creating new ones inline).
 *
 * Markup contract:
 *   <div data-reviewee-picker
 *        data-field-name="self_reviewees"
 *        data-initial='[{"uuid":"...","name":"...","email":"..."}]'
 *        data-placeholder="Add a peer..."></div>
 *
 * For each selected reviewee the picker emits a hidden input:
 *   <input type="hidden" name="self_reviewees" value="<uuid>">
 * so the form submits a multi-valued field readable with getlist().
 *
 * Optional attributes (a picker without them behaves as described above):
 *   data-email-field-name="self_emails"  the picker also holds bare email addresses ({"email": "..."}
 *       in data-initial). They are chips too, and are written as ONE hidden input of that name, the
 *       addresses joined with ", ". Typing an address and pressing Enter or comma, or pasting
 *       addresses, makes an address chip.
 *   data-search="off"  no request to the people search and no "Create new reviewee".
 *   data-creates="reviewer"  the picker chooses the people who give feedback: the dropdown says
 *       "Create new reviewer", and the person it makes only reviews others. Any other picker makes a
 *       reviewee, and marks the people it finds who are only reviewers.
 *
 * Requires a single CSRF token available on the page (any element with
 * name=csrfmiddlewaretoken, e.g. from {% csrf_token %}).
 */
(function () {
    'use strict';

    const API_SEARCH_URL = '/api/v1/reviewees/';
    const QUICK_CREATE_URL = '/dashboard/reviewees/quick-create/';
    const DEBOUNCE_MS = 250;
    const MIN_QUERY = 1;
    const BROWSE_MAX = 20;  // an empty field lists everyone, but only for an organisation this small

    function getCookie(name) {
        const match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'));
        return match ? decodeURIComponent(match[2]) : null;
    }

    function getCsrfToken() {
        const input = document.querySelector('[name=csrfmiddlewaretoken]');
        if (input) return input.value;
        return getCookie('csrftoken') || '';
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, c => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[c]));
    }

    // Something@something.tld, no spaces: the form of an address, not a check that it exists.
    const EMAIL_FORM = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$/;
    const looksLikeEmail = text => EMAIL_FORM.test(text);

    // The punctuation that a pasted "Name <address>" or '"Name" <address>;' puts around an address.
    const PASTE_PUNCTUATION = /^[<>"'(),;]+|[<>"'(),;]+$/g;

    // A pointer is pressed somewhere on the page: a chip made now could move what it presses.
    let pointerDown = false;
    document.addEventListener('pointerdown', () => { pointerDown = true; }, true);
    ['pointerup', 'pointercancel'].forEach(type => document.addEventListener(type, () => { pointerDown = false; }, true));

    class RevieweePicker {
        constructor(root) {
            this.root = root;
            this.fieldName = root.dataset.fieldName || 'reviewees';
            this.emailFieldName = root.dataset.emailFieldName || null;
            this.searchOff = root.dataset.search === 'off';
            this.createsReviewer = root.dataset.creates === 'reviewer';
            this.placeholder = this.searchOff ? gettext('Type an email address')
                : root.dataset.placeholder || gettext('Add a person…');
            this.selected = new Map(); // key (uuid, or the lower case address) -> {uuid, name, email} or {email}
            this._searchId = 0;  // each search takes the next number; a chip drops the ones still waiting

            let initial = [];
            if (root.dataset.initial) {
                try { initial = JSON.parse(root.dataset.initial); } catch (e) { initial = []; }
            }

            this._buildDom();
            initial.forEach(p => this.add(p, { silent: true }));
            this._renderHidden();
            this._bind();
        }

        _buildDom() {
            this.root.classList.add('reviewee-picker');
            this.root.innerHTML = `
                <div class="rp-chips" role="list"></div>
                <div class="rp-input-row">
                    <input type="text" class="rp-input" placeholder="${escapeHtml(this.placeholder)}"
                           autocomplete="off" aria-label="${escapeHtml(this.searchOff ? gettext('Type an email address') : gettext('Search for a person'))}">
                    <div class="rp-dropdown" hidden></div>
                </div>
                <div class="rp-hidden"></div>
            `;
            this.$chips = this.root.querySelector('.rp-chips');
            this.$input = this.root.querySelector('.rp-input');
            this.$dropdown = this.root.querySelector('.rp-dropdown');
            this.$hidden = this.root.querySelector('.rp-hidden');
        }

        _bind() {
            this.$input.addEventListener('input', () => {
                this.$input.setCustomValidity('');
                clearTimeout(this._timer);
                this._timer = setTimeout(() => this._search(), DEBOUNCE_MS);
            });
            this.$input.addEventListener('focus', () => this._search());
            this.$input.addEventListener('keydown', e => this._onKey(e));
            if (this.emailFieldName) this.$input.addEventListener('paste', e => this._onPaste(e));
            document.addEventListener('click', e => {
                // The path, not the target: a click that re-renders the dropdown has detached its target by now
                if (!e.composedPath().includes(this.root)) this._closeDropdown();
            });
            // A click inside the list (an option, a button) keeps the focus where it is: some browsers do not
            // focus a button, and the list must not close before the click is handled. Fields keep their default.
            this.$dropdown.addEventListener('mousedown', e => {
                if (!e.target.closest('input, select, textarea')) e.preventDefault();
            });
            // The focus leaves the picker (the Tab key to the next field): the list closes, and no search
            // that is still waiting opens it again. The create form is never thrown away this way: it ends
            // with its Add and Cancel, or with a click outside. Nor does a switch to another window close anything.
            this.root.addEventListener('focusout', e => {
                if (e.relatedTarget && this.root.contains(e.relatedTarget)) return;
                if (!e.relatedTarget && !document.hasFocus()) return;
                if (this.$dropdown.querySelector('.rp-create-form')) return;
                this._stopSearch();
                this._closeDropdown();
                if (this.emailFieldName && !pointerDown) this._addTyped();
                else if (this.emailFieldName) this._addTypedAfterPress();
            });
            // A click on a button does not move the focus in Safari: the address left in the field is taken here.
            if (this.emailFieldName) this.root.closest('form')?.addEventListener('submit', e => {
                if (!e.defaultPrevented && !this.takeTyped()) e.preventDefault();
            });
            this.$chips.addEventListener('click', e => {
                const btn = e.target.closest('.rp-chip-remove');
                if (btn) {
                    this.remove(btn.closest('.rp-chip').dataset.key);
                }
            });
        }

        _onKey(e) {
            const items = this.$dropdown.querySelectorAll('.rp-option');
            const current = this.$dropdown.querySelector('.rp-option.active');
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                this._moveActive(items, current, 1);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                this._moveActive(items, current, -1);
            } else if (e.key === 'Enter') {
                // Enter never sends the form of an email picker, nor any form while a list is open.
                if (this.emailFieldName || current) e.preventDefault();
                const typed = this.$input.value.trim();
                if (this._isListed(typed)) {
                    // The address is a chip already: nothing to add.
                    this._setInput('');
                    this._closeDropdown();
                    return;
                }
                // The list belongs to what was typed when it was drawn: a stale one is not Enter's to use.
                if (current && this._renderedFor === typed) current.click();
                // The list has not caught up yet, or there is none: an address becomes a chip, other text stays.
                else if (this.emailFieldName) this._addTyped();
            } else if (e.key === ',' && this.emailFieldName && looksLikeEmail(this.$input.value.trim())) {
                e.preventDefault();
                this._addTyped();
            } else if (e.key === 'Escape') {
                this._closeDropdown();
            } else if (e.key === 'Backspace' && !this.$input.value) {
                // remove last chip
                const last = [...this.selected.keys()].pop();
                if (last) { e.preventDefault(); this.remove(last); }
            }
        }

        // The typed text as an address chip, when it has the form of an address.
        _addTyped() {
            const typed = this.$input.value.trim();
            if (!looksLikeEmail(typed)) return false;
            this.add({ email: typed });
            this._setInput('');
            this._closeDropdown();
            return true;
        }

        // The focus left with a press (a click on a button): the chip waits until the press is over and its
        // click is delivered, so that the button does not move under the pointer. Nothing when the focus came back.
        _addTypedAfterPress() {
            const after = () => {
                document.removeEventListener('pointerup', after, true);
                document.removeEventListener('pointercancel', after, true);
                setTimeout(() => { if (!this.root.contains(document.activeElement)) this._addTyped(); });
            };
            document.addEventListener('pointerup', after, true);
            document.addEventListener('pointercancel', after, true);
        }

        // Before the form goes on: an address left in the field becomes a chip, and any other text
        // stops the form with a message (false). A name typed in the search is no choice yet.
        takeTyped() {
            if (!this.emailFieldName || this._addTyped() || !this.$input.value.trim()) return true;
            this.$input.setCustomValidity(this.searchOff ? gettext('This is not an email address.')
                : gettext('Choose a person from the list, or type an email address.'));
            this.$input.focus();
            this.$input.reportValidity();
            return false;
        }

        // Pasted text: each part with the form of an address becomes a chip, the rest stays in the field.
        _onPaste(e) {
            const parts = (e.clipboardData?.getData('text') || '').split(/[\s,;]+/)
                .map(part => part.replace(PASTE_PUNCTUATION, '')).filter(Boolean);
            if (!parts.some(looksLikeEmail)) return;  // nothing to make a chip of: paste as usual
            e.preventDefault();
            parts.filter(looksLikeEmail).forEach(email => this.add({ email }));
            // What has an @ but is no address stays to be corrected; names and words are dropped.
            const rest = [this.$input.value.trim(), ...parts.filter(part => !looksLikeEmail(part) && part.includes('@'))]
                .filter(Boolean);
            this._setInput(rest.join(' '));
            this._closeDropdown();
        }

        _moveActive(items, current, step) {
            if (!items.length) return;
            let idx = current ? [...items].indexOf(current) : -1;
            idx = (idx + step + items.length) % items.length;
            items.forEach(i => i.classList.remove('active'));
            items[idx].classList.add('active');
            items[idx].scrollIntoView({ block: 'nearest' });
        }

        // The field is set by code: a search that waits for the old text must not run on the new one.
        _setInput(text) {
            this.$input.value = text;
            this.$input.setCustomValidity('');
            this._stopSearch();
        }

        // Stop the search that waits for the pause in typing, and drop the answer of the one that runs.
        _stopSearch() {
            clearTimeout(this._timer);
            this._searchId++;
        }

        _closeDropdown() {
            this.$dropdown.hidden = true;
            this.$dropdown.innerHTML = '';
        }

        async _search() {
            const q = this.$input.value.trim();
            const browsing = q.length < MIN_QUERY;
            const id = ++this._searchId;

            if (this.searchOff) {
                this._renderDropdown(q, [], new Set());
                return;
            }
            let results = [];
            try {
                const resp = await fetch(`${API_SEARCH_URL}?is_active=true&include_reviewers=true&search=${encodeURIComponent(q)}`, {
                    headers: { 'Accept': 'application/json' },
                    credentials: 'same-origin',
                });
                if (resp.ok) {
                    const data = await resp.json();
                    results = Array.isArray(data) ? data : (data.results || []);
                    if (browsing && (data.count ?? results.length) > BROWSE_MAX) results = null;
                }
            } catch (e) {
                // Network error — just show the create option.
            }
            if (id !== this._searchId) return;  // a chip was made, or a newer search began, while we waited
            // Empty field: list everyone, or nothing when there are too many to scan.
            if (browsing && !results) { this._closeDropdown(); return; }
            if (q !== this.$input.value.trim()) return;  // the user typed on while we waited

            // People already picked in another field of the same form go last (the sort is stable). An email
            // picker leaves them out: the server keeps a person in one group only.
            const used = this._usedElsewhere();
            const held = this.emailFieldName ? this._heldElsewhere() : new Set();
            const filtered = results.filter(r => !this.selected.has(r.uuid) && !held.has(r.uuid))
                .sort((a, b) => used.has(a.uuid) - used.has(b.uuid));
            this._renderDropdown(q, filtered, used);
        }

        _usedElsewhere() {
            // data-picker-used: people the page itself already uses (the reviewee on their own page).
            const used = new Set((this.root.closest('form')?.dataset.pickerUsed || '').split(' ').filter(Boolean));
            this._heldElsewhere().forEach(uuid => used.add(uuid));
            return used;
        }

        // The people the other pickers of the same form hold as chips.
        _heldElsewhere() {
            const held = new Set();
            this.root.closest('form')?.querySelectorAll('[data-reviewee-picker]').forEach(el => {
                if (el !== this.root && el._pickerInstance) {
                    el._pickerInstance.selected.forEach(person => { if (person.uuid) held.add(person.uuid); });
                }
            });
            return held;
        }

        // The typed text is an address that a chip of an address picker holds already.
        _isListed(text) {
            return Boolean(this.emailFieldName) && looksLikeEmail(text) && this._hasEmail(text.toLowerCase());
        }

        // The typed text is an address that no person of the list has and no chip of this picker holds.
        _offersAddress(query, results) {
            if (!this.emailFieldName || !looksLikeEmail(query)) return false;
            const email = query.toLowerCase();
            return !this._hasEmail(email) && !results.some(r => (r.email || '').toLowerCase() === email);
        }

        _renderDropdown(query, results, used = new Set()) {
            this._renderedFor = query;
            const frag = document.createElement('div');
            if (this._offersAddress(query, results)) {
                const address = document.createElement('div');
                address.className = 'rp-option rp-option-create';
                address.dataset.email = query;
                address.innerHTML = `
                    <span class="rp-opt-plus">＋</span>
                    <span class="rp-opt-name">${escapeHtml(
                        interpolate(gettext('Add “%(email)s” as an email address'), {email: query}, true))}</span>
                `;
                address.addEventListener('click', () => {
                    this.add({ email: query });
                    this._setInput('');
                    this._closeDropdown();
                    this.$input.focus();
                });
                frag.appendChild(address);
            }
            results.slice(0, query ? 10 : BROWSE_MAX).forEach(r => {
                const opt = document.createElement('div');
                opt.className = used.has(r.uuid) ? 'rp-option rp-option-used' : 'rp-option';
                opt.dataset.uuid = r.uuid;
                opt.innerHTML = `
                    <span class="rp-opt-name">${escapeHtml(r.name)}</span>
                    ${r.is_reviewee || this.createsReviewer ? '' : `<span class="badge badge-secondary">${escapeHtml(gettext('Reviewer'))}</span>`}
                    <span class="rp-opt-email">${escapeHtml(r.email)}</span>
                `;
                opt.addEventListener('click', () => {
                    this.add({ uuid: r.uuid, name: r.name, email: r.email });
                    this._setInput('');
                    this._closeDropdown();
                    this.$input.focus();
                });
                frag.appendChild(opt);
            });

            const create = document.createElement('div');
            create.className = 'rp-option rp-option-create';
            create.innerHTML = `
                <span class="rp-opt-plus">＋</span>
                <span class="rp-opt-name">${escapeHtml(query
                    ? interpolate(this.createsReviewer ? gettext('Create new reviewer “%(name)s”')
                        : gettext('Create new reviewee “%(name)s”'), {name: query}, true)
                    : this.createsReviewer ? gettext('Create new reviewer') : gettext('Create new reviewee'))}</span>
            `;
            create.addEventListener('click', () => this._openCreateForm(query));
            if (!this.searchOff && !this._isListed(query)) frag.appendChild(create);

            if (!frag.children.length) { this._closeDropdown(); return; }
            this.$dropdown.innerHTML = '';
            this.$dropdown.appendChild(frag);
            this.$dropdown.hidden = false;
            const first = this.$dropdown.querySelector('.rp-option');
            if (first) first.classList.add('active');
        }

        _openCreateForm(prefilled) {
            // Guess: if prefilled looks like an email, use it as email; otherwise as name.
            const looksLikeEmail = /@/.test(prefilled);
            const name = looksLikeEmail ? '' : prefilled;
            const email = looksLikeEmail ? prefilled : '';

            this.$dropdown.innerHTML = `
                <div class="rp-create-form">
                    <div class="rp-create-row">
                        <input type="text" class="rp-cf-name" placeholder="${escapeHtml(gettext('Full name'))}"
                               value="${escapeHtml(name)}">
                    </div>
                    <div class="rp-create-row">
                        <input type="email" class="rp-cf-email" placeholder="email@example.com" value="${escapeHtml(email)}">
                    </div>
                    <div class="rp-create-error" hidden></div>
                    <div class="rp-create-actions">
                        <button type="button" class="btn btn-primary btn-sm rp-cf-add">
                            ${escapeHtml(gettext('Add'))}
                        </button>
                        <button type="button" class="btn btn-secondary btn-sm rp-cf-cancel">
                            ${escapeHtml(gettext('Cancel'))}
                        </button>
                    </div>
                </div>
            `;
            this.$dropdown.hidden = false;
            // No <form> of its own: the picker usually sits inside one, and HTML drops a nested form
            const form = this.$dropdown.querySelector('.rp-create-form');
            const $name = form.querySelector('.rp-cf-name');
            const $email = form.querySelector('.rp-cf-email');
            const $err = form.querySelector('.rp-create-error');

            ($name.value ? $email : $name).focus();

            form.querySelector('.rp-cf-cancel').addEventListener('click', () => this._closeDropdown());
            const submit = async () => {
                $err.hidden = true;
                const body = new URLSearchParams({
                    name: $name.value.trim(),
                    email: $email.value.trim(),
                });
                if (this.createsReviewer) body.set('as', 'reviewer');
                try {
                    const resp = await fetch(QUICK_CREATE_URL, {
                        method: 'POST',
                        headers: {
                            'X-CSRFToken': getCsrfToken(),
                            'Content-Type': 'application/x-www-form-urlencoded',
                            'Accept': 'application/json',
                        },
                        credentials: 'same-origin',
                        body: body.toString(),
                    });
                    const data = await resp.json().catch(() => ({}));
                    if (!resp.ok) {
                        $err.textContent = data.error || gettext('Could not create reviewee.');
                        $err.hidden = false;
                        return;
                    }
                    this.add({ uuid: data.uuid, name: data.name, email: data.email });
                    this._setInput('');
                    this._closeDropdown();
                    this.$input.focus();
                } catch (err) {
                    $err.textContent = gettext('Network error. Try again.');
                    $err.hidden = false;
                }
            };
            form.querySelector('.rp-cf-add').addEventListener('click', submit);
            form.addEventListener('keydown', e => {
                if (e.key === 'Enter' && e.target.matches('input')) {
                    e.preventDefault();
                    submit();
                }
            });
        }

        _keyOf(item) {
            return item.uuid || String(item.email).toLowerCase();
        }

        // Does a chip of this picker have the address, as a person's email or as an address?
        _hasEmail(email) {
            return [...this.selected.values()].some(item => (item.email || '').toLowerCase() === email);
        }

        add(person, { silent } = {}) {
            if (!person) return;
            if (!person.uuid) {
                // An address chip: only in a picker that holds addresses, and not twice.
                if (!this.emailFieldName || !person.email || this._hasEmail(String(person.email).toLowerCase())) return;
            } else if (this.selected.has(person.uuid)) return;
            else if (this.emailFieldName && person.email) {
                // A person whose address is a chip already takes its place.
                this.remove(String(person.email).toLowerCase(), { silent: true });
            }
            this._stopSearch();
            this.selected.set(this._keyOf(person), person);
            this._renderChip(person);
            this._renderHidden();
            if (!silent) this._fire('change');
        }

        remove(key, { silent } = {}) {
            if (!this.selected.has(key)) return;
            this.selected.delete(key);
            const chip = this.$chips.querySelector(`[data-key="${CSS.escape(key)}"]`);
            if (chip) chip.remove();
            this._renderHidden();
            if (!silent) this._fire('change');
        }

        clear() {
            if (!this.selected.size) return;
            this.selected.clear();
            this.$chips.replaceChildren();
            this._renderHidden();
            this._fire('change');
        }

        _renderChip(person) {
            const chip = document.createElement('span');
            chip.className = 'rp-chip';
            chip.setAttribute('role', 'listitem');
            chip.dataset.key = this._keyOf(person);
            if (person.uuid) chip.dataset.uuid = person.uuid;
            const shown = person.name || person.email;
            const label = interpolate(gettext('Remove %(name)s'), {name: shown}, true);
            chip.innerHTML = `
                <span class="rp-chip-name">${escapeHtml(shown)}</span>
                <button type="button" class="rp-chip-remove" aria-label="${escapeHtml(label)}">×</button>
            `;
            this.$chips.appendChild(chip);
        }

        _renderHidden() {
            this.$hidden.innerHTML = '';
            const addresses = [];
            for (const p of this.selected.values()) {
                if (!p.uuid) { addresses.push(p.email); continue; }
                const inp = document.createElement('input');
                inp.type = 'hidden';
                inp.name = this.fieldName;
                inp.value = p.uuid;
                this.$hidden.appendChild(inp);
            }
            if (this.emailFieldName) {
                const inp = document.createElement('input');
                inp.type = 'hidden';
                inp.name = this.emailFieldName;
                inp.value = addresses.join(', ');
                this.$hidden.appendChild(inp);
            }
        }

        _fire(name) {
            this.root.dispatchEvent(new CustomEvent(`reviewee-picker:${name}`, {
                bubbles: true,
                detail: { selected: [...this.selected.values()] },
            }));
        }

        getSelected() {
            return [...this.selected.values()];
        }
    }

    /**
     * SuggestField — free text with suggestions from a fixed list, in the
     * picker's look and keys: one autocomplete style across the app.
     *
     *   <div data-suggest-field data-field-name="department" data-input-id="department"
     *        data-options='["Engineering","Sales"]' data-placeholder="…"></div>
     *
     * The text itself is the value: the field submits as `data-field-name`.
     * An option can be an object too: {"text": "Dana Doe", "badge": "Reviewer", "note": "dana@acme.example", …}.
     * Choosing one fires `suggest-field:choose` with the option in `detail`.
     * `data-type` and `data-required` set those attributes of the input.
     */
    class SuggestField extends RevieweePicker {
        _buildDom() {
            super._buildDom();
            this.options = JSON.parse(this.root.dataset.options || '[]').map(o => typeof o === 'string' ? { text: o } : o);
            if (this.root.dataset.type) this.$input.type = this.root.dataset.type;
            this.$input.required = 'required' in this.root.dataset;
            this.$input.name = this.fieldName;
            if (this.root.dataset.inputId) this.$input.id = this.root.dataset.inputId;
            this.$input.removeAttribute('aria-label');  // the form label names it
        }

        _renderHidden() {}

        _search() {
            this._renderedFor = this.$input.value.trim();
            const q = this._renderedFor.toLowerCase();
            const hits = this.options.filter(o => `${o.text} ${o.note || ''}`.toLowerCase().includes(q) && o.text.toLowerCase() !== q);
            if (!hits.length) { this._closeDropdown(); return; }
            this.$dropdown.innerHTML = '';
            hits.forEach(o => {
                const opt = document.createElement('div');
                opt.className = 'rp-option';
                opt.innerHTML = `<span class="rp-opt-name">${escapeHtml(o.text)}</span>`
                    + (o.badge ? `<span class="badge badge-secondary">${escapeHtml(o.badge)}</span>` : '')
                    + (o.note ? `<span class="rp-opt-email">${escapeHtml(o.note)}</span>` : '');
                opt.addEventListener('click', () => {
                    this.$input.value = o.text;
                    this.$input.dispatchEvent(new Event('input', { bubbles: true }));
                    this.root.dispatchEvent(new CustomEvent('suggest-field:choose', { bubbles: true, detail: o }));
                    this._stopSearch();
                    this._closeDropdown();
                });
                this.$dropdown.appendChild(opt);
            });
            // No option is active until the arrow keys pick one: Enter keeps what was typed.
            this.$dropdown.hidden = false;
        }
    }

    function initAll(scope) {
        (scope || document).querySelectorAll('[data-reviewee-picker]').forEach(el => {
            if (!el._pickerInstance) el._pickerInstance = new RevieweePicker(el);
        });
        (scope || document).querySelectorAll('[data-suggest-field]').forEach(el => {
            if (!el._pickerInstance) el._pickerInstance = new SuggestField(el);
        });
    }

    window.RevieweePicker = RevieweePicker;
    window.initRevieweePickers = initAll;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => initAll());
    } else {
        initAll();
    }
})();
