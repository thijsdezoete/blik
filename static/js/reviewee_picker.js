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

    function debounce(fn, ms) {
        let t;
        return function (...args) {
            clearTimeout(t);
            t = setTimeout(() => fn.apply(this, args), ms);
        };
    }

    class RevieweePicker {
        constructor(root) {
            this.root = root;
            this.fieldName = root.dataset.fieldName || 'reviewees';
            this.placeholder = root.dataset.placeholder || gettext('Add a person…');
            this.emailFieldName = root.dataset.emailFieldName || null;
            this.searchOff = root.dataset.search === 'off';
            this.selected = new Map(); // key (uuid, or the lower case address) -> {uuid, name, email} or {email}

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
                           autocomplete="off" aria-label="${escapeHtml(gettext('Search for a person'))}">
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
            const search = debounce(() => this._search(), DEBOUNCE_MS);
            this.$input.addEventListener('input', search);
            this.$input.addEventListener('focus', () => this._search());
            this.$input.addEventListener('keydown', e => this._onKey(e));
            if (this.emailFieldName) this.$input.addEventListener('paste', e => this._onPaste(e));
            document.addEventListener('click', e => {
                // The path, not the target: a click that re-renders the dropdown has detached its target by now
                if (!e.composedPath().includes(this.root)) this._closeDropdown();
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
                const typed = this.$input.value.trim();
                // The list belongs to what was typed when it was drawn: a stale one is not Enter's to use.
                const fresh = current && (!this.emailFieldName || this._renderedFor === typed);
                if (fresh) { e.preventDefault(); current.click(); }
                else if (this.emailFieldName && typed) {
                    // The list has not caught up yet, or there is none: an address becomes a chip,
                    // other text stays in the field and does not submit the form.
                    e.preventDefault();
                    this._addTyped();
                }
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
            this.$input.value = '';
            this._closeDropdown();
            return true;
        }

        // Pasted text: each part with the form of an address becomes a chip, the rest stays in the field.
        _onPaste(e) {
            const parts = (e.clipboardData?.getData('text') || '').split(/[\s,;]+/).filter(Boolean);
            if (!parts.some(looksLikeEmail)) return;  // nothing to make a chip of: paste as usual
            e.preventDefault();
            parts.filter(looksLikeEmail).forEach(email => this.add({ email }));
            const rest = [this.$input.value.trim(), ...parts.filter(part => !looksLikeEmail(part))].filter(Boolean);
            this.$input.value = rest.join(' ');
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

        _closeDropdown() {
            this.$dropdown.hidden = true;
            this.$dropdown.innerHTML = '';
        }

        async _search() {
            const q = this.$input.value.trim();
            const browsing = q.length < MIN_QUERY;

            if (this.searchOff) {
                this._renderDropdown(q, [], new Set());
                return;
            }
            let results = [];
            try {
                const resp = await fetch(`${API_SEARCH_URL}?is_active=true&search=${encodeURIComponent(q)}`, {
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
            // Empty field: list everyone, or nothing when there are too many to scan.
            if (browsing && !results) { this._closeDropdown(); return; }
            if (q !== this.$input.value.trim()) return;  // the user typed on while we waited

            // People already picked in another field of the same form go last (the sort is stable).
            const used = this._usedElsewhere();
            const filtered = results.filter(r => !this.selected.has(r.uuid))
                .sort((a, b) => used.has(a.uuid) - used.has(b.uuid));
            this._renderDropdown(q, filtered, used);
        }

        _usedElsewhere() {
            const form = this.root.closest('form');
            // data-picker-used: people the page itself already uses (the reviewee on their own page).
            const used = new Set((form?.dataset.pickerUsed || '').split(' ').filter(Boolean));
            if (form) form.querySelectorAll('[data-reviewee-picker]').forEach(el => {
                if (el !== this.root && el._pickerInstance) {
                    el._pickerInstance.selected.forEach(person => { if (person.uuid) used.add(person.uuid); });
                }
            });
            return used;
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
                    this.$input.value = '';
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
                    <span class="rp-opt-email">${escapeHtml(r.email)}</span>
                `;
                opt.addEventListener('click', () => {
                    this.add({ uuid: r.uuid, name: r.name, email: r.email });
                    this.$input.value = '';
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
                    ? interpolate(gettext('Create new reviewee “%(name)s”'), {name: query}, true)
                    : gettext('Create new reviewee'))}</span>
            `;
            create.addEventListener('click', () => this._openCreateForm(query));
            if (!this.searchOff) frag.appendChild(create);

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
                    this.$input.value = '';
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
     */
    class SuggestField extends RevieweePicker {
        _buildDom() {
            super._buildDom();
            this.options = JSON.parse(this.root.dataset.options || '[]');
            this.$input.name = this.fieldName;
            if (this.root.dataset.inputId) this.$input.id = this.root.dataset.inputId;
            this.$input.removeAttribute('aria-label');  // the form label names it
        }

        _renderHidden() {}

        _search() {
            const q = this.$input.value.trim().toLowerCase();
            const hits = this.options.filter(o => o.toLowerCase().includes(q) && o.toLowerCase() !== q);
            if (!hits.length) { this._closeDropdown(); return; }
            this.$dropdown.innerHTML = '';
            hits.forEach(o => {
                const opt = document.createElement('div');
                opt.className = 'rp-option';
                opt.innerHTML = `<span class="rp-opt-name">${escapeHtml(o)}</span>`;
                opt.addEventListener('click', () => {
                    this.$input.value = o;
                    this.$input.dispatchEvent(new Event('input', { bubbles: true }));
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
