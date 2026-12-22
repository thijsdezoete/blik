(() => {
    const overview = document.querySelector('.reviewees-overview');
    document.querySelectorAll('[data-submit-filter]').forEach(field => {
        field.addEventListener('change', () => field.form.requestSubmit());
    });

    const columnToggles = document.querySelectorAll('[data-column-toggle]');
    const storageKey = 'blik.reviewees.columns.v1';
    let savedColumns;
    try { savedColumns = JSON.parse(localStorage.getItem(storageKey)); } catch (_) {}
    const applyColumns = () => {
        columnToggles.forEach(toggle => {
            document.querySelectorAll('[data-reviewee-column="' + toggle.dataset.columnToggle + '"]')
                .forEach(cell => { cell.hidden = !toggle.checked; });
        });
    };
    columnToggles.forEach(toggle => {
        if (savedColumns && typeof savedColumns[toggle.dataset.columnToggle] === 'boolean') {
            toggle.checked = savedColumns[toggle.dataset.columnToggle];
        }
        if (toggle.dataset.columnToggle === 'gap' && overview?.dataset.sort === 'gap') toggle.checked = true;
        toggle.addEventListener('change', () => {
            applyColumns();
            const columns = Object.fromEntries([...columnToggles].map(item => [item.dataset.columnToggle, item.checked]));
            try { localStorage.setItem(storageKey, JSON.stringify(columns)); } catch (_) {}
        });
    });
    applyColumns();

    // A checkbox in the legend of the line chart shows or hides its line
    document.querySelectorAll('[data-chart-toggle]').forEach(box => {
        const line = box.closest('.card').querySelector(`[data-chart-line="${box.dataset.chartToggle}"]`);
        const show = () => line.setAttribute('display', box.checked ? 'inline' : 'none');
        box.addEventListener('change', show);
        show();
    });

    // The link under a questionnaire select opens the preview of the questionnaire that is selected
    document.querySelectorAll('[data-questionnaire-preview]').forEach(link => {
        const select = document.getElementById(link.dataset.questionnairePreview);
        const follow = () => { link.href = select.selectedOptions[0].dataset.previewUrl; };
        select.addEventListener('change', follow);
        follow();
    });

    document.querySelectorAll('[data-reviewee-popover]').forEach(button => {
        const panel = document.getElementById(button.getAttribute('popovertarget'));
        panel.addEventListener('toggle', event => {
            button.setAttribute('aria-expanded', event.newState === 'open');
            if (event.newState !== 'open') return;
            const bounds = button.getBoundingClientRect();
            panel.style.left = Math.max(8, Math.min(bounds.right - panel.offsetWidth, innerWidth - panel.offsetWidth - 8)) + 'px';
            panel.style.top = (bounds.bottom + panel.offsetHeight + 8 <= innerHeight
                ? bounds.bottom + 8 : Math.max(8, bounds.top - panel.offsetHeight - 8)) + 'px';
        });
    });
    // The Reviewers column: hover or focus shows the names behind the numbers. Loaded once per row,
    // on demand, so that the list itself costs no query per person.
    const showReviewers = async event => {
        const source = event.target.closest?.('[data-reviewers-url]');
        if (!source) return;
        const tip = source.querySelector('.reviewee-reviewer-tip');
        if (!source.dataset.loaded) {
            source.dataset.loaded = '1';
            try {
                const response = await fetch(source.dataset.reviewersUrl,
                    {headers: {Accept: 'application/json'}, credentials: 'same-origin'});
                const data = await response.json();
                data.groups.forEach(({code, label}) => {
                    // A group that the saved list leaves out has no number in the column, so no names here
                    if (data.flags?.['include_' + code] === false) return;
                    // People of the organization by name, other reviewers by their email address
                    const names = (data[code] || []).map(person => person.name).concat(data.emails?.[code] || []);
                    if (!names.length) return;
                    const line = document.createElement('p');
                    const head = document.createElement('strong');
                    head.textContent = label;
                    line.append(head, ': ' + names.join(', '));
                    tip.append(line);
                });
            } catch (_) {
                delete source.dataset.loaded;
                return;
            }
        }
        if (!tip.childElementCount || !source.matches(':hover, :focus-within') || tip.matches(':popover-open')) return;
        tip.showPopover();
        const bounds = source.getBoundingClientRect();
        tip.style.left = Math.max(8, Math.min(bounds.left, innerWidth - tip.offsetWidth - 8)) + 'px';
        tip.style.top = (bounds.bottom + tip.offsetHeight + 8 <= innerHeight
            ? bounds.bottom + 6 : Math.max(8, bounds.top - tip.offsetHeight - 6)) + 'px';
    };
    const hideReviewers = event => {
        const source = event.target.closest?.('[data-reviewers-url]');
        if (!source || source.contains(event.relatedTarget)) return;
        const tip = source.querySelector('.reviewee-reviewer-tip');
        if (tip.matches(':popover-open')) tip.hidePopover();
    };
    document.addEventListener('pointerover', showReviewers);
    document.addEventListener('focusin', showReviewers);
    document.addEventListener('pointerout', hideReviewers);
    document.addEventListener('focusout', hideReviewers);

    const closePopovers = event => {
        document.querySelectorAll('.reviewee-popover:popover-open').forEach(panel => {
            if (event.type === 'resize' || !panel.contains(event.target)) panel.hidePopover();
        });
    };
    window.addEventListener('resize', closePopovers);
    document.addEventListener('scroll', closePopovers, true);

    // The start dialog shows who the review will invite before it can be submitted: the names come from
    // the same answer as the person's page. Loaded the first time the dialog opens, and again after a failure.
    // The texts are in the dialog (data attributes), as the pages do not load the JavaScript catalog.
    const offerNamedGroups = dialog => {
        window.offerEmailGroups?.(dialog, [...dialog.querySelectorAll('[data-names-for]')]
            .filter(box => box.querySelector('.rv-chip')
                && dialog.querySelector('[name="include_' + box.dataset.namesFor + '"]')?.checked)
            .map(box => box.dataset.namesFor));
    };
    document.addEventListener('change', event => {
        if (event.target.closest('[data-names-groups]')) offerNamedGroups(event.target.closest('dialog'));
    });
    const loadNames = async dialog => {
        if (!dialog.dataset.namesUrl || dialog.dataset.namesState) return;
        dialog.dataset.namesState = 'loading';
        const loading = dialog.querySelector('[data-names-loading]');
        const error = dialog.querySelector('[data-names-error]');
        const note = dialog.querySelector('[data-names-note]');
        // The ticks wait with the submit button: the answer sets them, and what the form posts is what is ticked.
        const groups = dialog.querySelector('[data-names-groups]');
        groups.disabled = true;
        loading.hidden = false;
        error.hidden = true;
        try {
            const response = await fetch(dialog.dataset.namesUrl,
                {headers: {Accept: 'application/json'}, credentials: 'same-origin'});
            if (!response.ok) throw new Error(response.status);
            const data = await response.json();
            dialog.querySelectorAll('[data-names-for]').forEach(box => {
                const code = box.dataset.namesFor;
                const field = dialog.querySelector('[name="include_' + code + '"]');
                if (field && data.flags && 'include_' + code in data.flags) field.checked = data.flags['include_' + code];
                if (!(code in data) || box.childElementCount) return;
                // People of the organization by name, other reviewers by their email address
                const names = data[code].map(person => person.name).concat(data.emails?.[code] || []);
                if (!names.length) {
                    const none = document.createElement('span');
                    none.className = 'help-text';
                    none.textContent = '\u2014';
                    box.append(none);
                }
                names.forEach(name => {
                    const chip = document.createElement('span');
                    chip.className = 'rv-chip';
                    chip.textContent = name;
                    box.append(chip);
                });
            });
            offerNamedGroups(dialog);
            note.querySelector('[data-names-text]').textContent =
                data.source === 'empty' ? note.dataset.empty : note.dataset[data.source] || '';
            note.hidden = false;
            loading.hidden = true;
            groups.disabled = false;
            dialog.querySelector('[data-names-submit]').disabled = false;
            dialog.dataset.namesState = 'loaded';
        } catch (_) {
            delete dialog.dataset.namesState;
            loading.hidden = true;
            error.hidden = false;
        }
    };

    // Delegated, so the rows the cycle list's search swaps in keep working.
    document.addEventListener('click', event => {
        const button = event.target.closest('[data-reviewee-dialog]');
        if (button) {
            const panel = button.closest('[popover]');
            if (panel?.matches(':popover-open')) panel.hidePopover();
            const dialog = document.getElementById(button.dataset.revieweeDialog);
            // An overflow item disappears when its popover closes. Restore
            // focus to the visible menu trigger when this dialog is dismissed.
            const returnFocus = panel
                ? document.querySelector('[popovertarget="' + panel.id + '"]') : button;
            dialog.addEventListener('close', () => returnFocus.focus(), {once: true});
            // A dialog that a search put on the page is not bound yet.
            window.bindEmailPreviews?.(dialog);
            dialog.showModal();
            dialog.querySelector('.card-body').scrollTop = 0;
            loadNames(dialog);
        } else if (event.target.closest('[data-close-reviewee-dialog]')) {
            event.target.closest('dialog').close();
        } else if (event.target.matches('.reviewee-dialog')) {
            const dialog = event.target;
            const bounds = dialog.getBoundingClientRect();
            if (event.clientX < bounds.left || event.clientX > bounds.right ||
                event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
        }
    });
})();
