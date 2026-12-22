(() => {
    const form = document.querySelector('[data-reviewers-form]');
    if (!form) return;
    // The groups a list holds people for: the groups whose row has a picker, in card order.
    const listed = [...form.querySelectorAll('.rv-cat[data-category]')]
        .filter(row => row.querySelector('[data-reviewee-picker]')).map(row => row.dataset.category);
    const threshold = Number(form.dataset.threshold);
    const row = category => form.querySelector('.rv-cat[data-category="' + category + '"]');
    const picker = category => row(category).querySelector('[data-reviewee-picker]')?._pickerInstance;
    // People and addresses alike.
    const count = category => picker(category)?.getSelected().length || 0;

    const showThresholds = () => {
        form.querySelectorAll('[data-threshold-line]').forEach(line => {
            line.hidden = count(line.closest('.rv-cat').dataset.category) >= threshold;
        });
    };
    form.addEventListener('input', showThresholds);
    form.addEventListener('reviewee-picker:change', showThresholds);

    // A person added to a group means that the group takes part: tick it. A group that is unticked
    // on purpose keeps its people, and a fill sets the ticks itself.
    const held = {};
    document.addEventListener('DOMContentLoaded', () => listed.forEach(category => { held[category] = count(category); }));
    form.addEventListener('reviewee-picker:change', event => {
        const category = event.target.closest('.rv-cat')?.dataset.category;
        if (!(category in held)) return;
        const now = count(category);
        if (now > held[category] && !filling) row(category).querySelector('input[name^="include_"]').checked = true;
        held[category] = now;
    });

    // The questionnaire has a selector on the page and one in the start dialog: they show one choice.
    const questionnaireSelects = document.querySelectorAll('[data-questionnaire-choice]');
    questionnaireSelects.forEach(select => select.addEventListener('change', () => {
        questionnaireSelects.forEach(other => { other.value = select.value; });
    }));

    // Org chart: for a manager or direct report the user adds, the server says what the chart has and
    // gives the question to show (empty when the chart has the relation). Only for those who may edit the chart.
    const chartUrl = form.dataset.chartUrl;
    // The groups that offer a place in the org chart: the template writes their chart choices.
    const chartCategories = [...form.querySelectorAll('.rv-cat[data-category]')]
        .filter(row => row.querySelector('[data-chart-choices]')).map(row => row.dataset.category);
    const known = {};  // category -> uuids the card has seen, so only added people are asked about
    let filling = false;
    const choices = category => row(category).querySelector('[data-chart-choices]');
    // People only: a chip without a UUID is an address, and the org chart knows nobody by an address.
    const selectedUuids = category => (picker(category)?.getSelected() || []).map(person => person.uuid).filter(Boolean);
    const choiceOf = (category, uuid) => choices(category).querySelector('[data-chart-choice="' + CSS.escape(uuid) + '"]');

    // Each org chart change the card will make, in the sentence the server put on its choice. Built again
    // when a question comes or goes, also while the start dialog is open: everything listed there is posted.
    const listChartChanges = () => {
        const summary = document.querySelector('[data-chart-summary-list]');
        if (!summary) return;
        summary.replaceChildren(...[...form.querySelectorAll('[data-chart-choices] input:checked[data-chart-summary]')]
            .map(input => Object.assign(document.createElement('li'), {textContent: input.dataset.chartSummary})));
        summary.hidden = !summary.children.length;
    };

    const askChart = async (category, uuid) => {
        let data;
        try {
            const response = await fetch(chartUrl + '?' + new URLSearchParams({person: uuid, category}), {
                headers: {'Accept': 'application/json'}, credentials: 'same-origin',
            });
            if (!response.ok) return;
            data = await response.json();
        } catch (error) {
            return;  // No answer, no question: the chart stays as it is.
        }
        // The person may be gone, or asked about twice, by the time the answer comes.
        if (!data.html || !selectedUuids(category).includes(uuid) || choiceOf(category, uuid)) return;
        choices(category).insertAdjacentHTML('beforeend', data.html);
        listChartChanges();
    };

    const syncChart = category => {
        const now = selectedUuids(category);
        choices(category).querySelectorAll('[data-chart-choice]').forEach(choice => {
            if (!now.includes(choice.dataset.chartChoice)) choice.remove();
        });
        listChartChanges();
        now.filter(uuid => !known[category].includes(uuid)).forEach(uuid => askChart(category, uuid));
        known[category] = now;
    };

    if (chartUrl) {
        form.addEventListener('reviewee-picker:change', event => {
            const category = event.target.closest('.rv-cat')?.dataset.category;
            if (!filling && chartCategories.includes(category)) syncChart(category);
        });
        const startChart = () => chartCategories.forEach(category => {
            // A saved list or the org chart is not new: only the people of a previous review count as added.
            known[category] = form.dataset.source === 'previous' ? [] : selectedUuids(category);
            syncChart(category);
        });
        // A deferred script runs before DOMContentLoaded, when the pickers are built (their listener comes first).
        document.addEventListener('DOMContentLoaded', startChart);
    }

    // The fill buttons replace what the card shows. Nothing is saved until "Save reviewers".
    form.querySelectorAll('[data-fill]').forEach(button => {
        button.addEventListener('click', async () => {
            const error = form.querySelector('[data-fill-error]');
            let data = null;
            try {
                const response = await fetch(form.dataset.fillUrl + '&source=' + button.dataset.fill, {
                    headers: {'Accept': 'application/json'}, credentials: 'same-origin',
                });
                if (response.ok) data = await response.json();
            } catch (failure) {
                data = null;
            }
            error.hidden = Boolean(data);
            if (!data) return;
            filling = true;
            try {
                listed.forEach(category => {
                    const people = data[category] || [];
                    const emails = data.emails[category] || [];
                    const chips = picker(category);
                    chips.clear();
                    people.forEach(person => chips.add(person));
                    emails.forEach(email => chips.add({email}));
                });
            } finally {
                filling = false;
            }
            if (chartUrl) {
                // The people of the previous review count as added; the org chart has its own people already.
                chartCategories.forEach(category => {
                    known[category] = data.source === 'previous' ? [] : selectedUuids(category);
                    choices(category).replaceChildren();
                    syncChart(category);
                });
            }
            Object.entries(data.flags).forEach(([name, on]) => {
                const box = form.querySelector('input[name="' + name + '"]');
                if (box) box.checked = on;
            });
            const line = form.querySelector('[data-source-line]');
            line.textContent = line.dataset[data.source] || '';
            line.hidden = !line.textContent;
            showThresholds();
        });
    });

    // The dialog names the reviewers that the card shows now, and the email they get.
    const start = document.querySelector('[data-reviewee-dialog="start-review-detail"]');
    const groups = document.querySelector('[data-start-groups]');
    const chip = text => Object.assign(document.createElement('span'), {className: 'rv-chip', textContent: text});
    const namesIn = row => {
        const chosen = row.querySelector('[data-reviewee-picker]')?._pickerInstance;
        // The self group has no picker: its row carries the name of the reviewee.
        return chosen ? chosen.getSelected().map(item => item.name || item.email) : [row.dataset.selfName];
    };
    const listGroups = () => {
        const included = [...form.querySelectorAll('.rv-cat[data-category]')]
            .filter(source => source.querySelector('input[name^="include_"]')?.checked);
        window.offerEmailGroups?.(email, included.filter(source => namesIn(source).length)
            .map(source => source.dataset.category));
        groups.replaceChildren(...included.map(source => {
            const names = namesIn(source);
            const label = source.querySelector('.rv-cat-label span').firstChild.textContent;
            const people = Object.assign(document.createElement('div'), {className: 'rv-people'});
            if (names.length) people.append(...names.map(chip));
            else people.append(Object.assign(document.createElement('span'), {
                className: 'help-text', textContent: gettext('Nobody is named.')}));
            const cell = document.createElement('div');
            cell.append(people);
            const line = source.querySelector('[data-threshold-line]');
            if (line && !line.hidden) {
                cell.append(Object.assign(document.createElement('span'), {className: 'help-text', textContent: line.textContent}));
            }
            const group = Object.assign(document.createElement('div'), {className: 'rv-cat'});
            group.append(Object.assign(document.createElement('div'), {className: 'rv-cat-label', textContent: label}), cell);
            return group;
        }));
    };
    // The email goes out only when the invitations go at once.
    const sendNow = document.querySelector('[data-send-now]');
    const email = document.querySelector('[data-start-email]');
    const showEmail = () => { email.hidden = !sendNow.checked; };
    sendNow?.addEventListener('change', showEmail);
    start?.addEventListener('click', event => {
        // An address left in a field becomes a chip; other text keeps the dialog closed (reviewees.js opens it).
        const pickers = [...form.querySelectorAll('[data-reviewee-picker]')].map(el => el._pickerInstance);
        if (!pickers.every(chips => chips.takeTyped())) {
            event.stopPropagation();
            return;
        }
        listGroups();
        listChartChanges();
        showEmail();
    });
})();
