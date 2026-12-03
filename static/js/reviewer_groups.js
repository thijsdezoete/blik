(function () {
    'use strict';

    const root = document.getElementById('reviewerGroups');
    const dialog = root?.querySelector('#reviewerGroupDialog');
    if (!dialog) return;

    const form = dialog.querySelector('[data-group-form]');
    const title = dialog.querySelector('#reviewerGroupDialogTitle');
    const name = form.elements.name;
    const names = form.querySelector('[data-group-names]');
    const kinds = form.querySelector('[data-group-kinds]');
    const fixedKind = form.querySelector('[data-group-fixed-kind]');
    const list = root.querySelector('[data-group-list]');
    const error = root.querySelector('[data-order-error]');
    const savedOrder = Array.from(list.children);
    let saving = false;

    function openDialog(row) {
        form.reset();
        const builtIn = row?.dataset.builtIn === '1';
        form.action = row ? row.dataset.changeUrl : root.dataset.addUrl;
        title.textContent = row ? title.dataset.editTitle : title.dataset.addTitle;
        name.value = row ? row.dataset.name : '';
        name.placeholder = row ? row.dataset.label : '';
        name.required = !builtIn;
        const translatedNames = row ? JSON.parse(row.querySelector('script[type="application/json"]').textContent) : {};
        names.open = false;
        names.querySelectorAll('[data-language]').forEach(input => {
            input.value = translatedNames[input.dataset.language] || '';
            if (input.value) names.open = true;
        });
        kinds.hidden = builtIn;
        kinds.disabled = builtIn;
        fixedKind.hidden = !builtIn;
        form.querySelectorAll('[name="kind"]').forEach(input => {
            input.checked = input.value === (row ? row.dataset.kind : 'other');
            if (builtIn && input.checked) {
                fixedKind.querySelector('[data-kind-label]').textContent = row.dataset.kindLabel;
                fixedKind.querySelector('[data-kind-help]').textContent =
                    input.closest('label').querySelector('[data-kind-description]').textContent;
            }
        });
        const available = (row ? row.dataset.freeColours : root.dataset.freeColours).split(',');
        const selected = row && available.includes(row.dataset.colour) ? row.dataset.colour : available[0];
        form.querySelectorAll('[name="colour"]').forEach(input => {
            input.disabled = !available.includes(input.value);
            input.checked = !input.disabled && input.value === selected;
        });
        dialog.showModal();
        name.focus();
    }

    root.querySelector('[data-group-add]').addEventListener('click', () => openDialog(null));
    dialog.querySelector('[data-group-cancel]').addEventListener('click', () => dialog.close());
    list.querySelectorAll('[data-group-edit]').forEach(button => {
        button.addEventListener('click', () => openDialog(button.closest('[data-code]')));
    });
    list.querySelectorAll('[data-group-toggle]').forEach(checkbox => {
        checkbox.addEventListener('change', () => {
            const toggleForm = checkbox.closest('[data-code]').querySelector('[data-group-toggle-form]');
            toggleForm.elements.is_on.value = checkbox.checked ? '1' : '0';
            toggleForm.requestSubmit();
        });
    });
    list.querySelectorAll('[data-group-delete]').forEach(deleteForm => {
        deleteForm.addEventListener('submit', event => {
            const label = deleteForm.closest('[data-code]').dataset.label;
            const question = root.dataset.deleteQuestion.replace('%(name)s', () => label);
            if (!window.confirm(question)) event.preventDefault();
        });
    });

    function updateMoveButtons() {
        Array.from(list.children).forEach((row, index) => {
            row.querySelector('[data-move="up"]').disabled = saving || index === 0;
            row.querySelector('[data-move="down"]').disabled = saving || index === list.children.length - 1;
        });
    }

    function focusMove(code, direction) {
        const row = Array.from(list.children).find(item => item.dataset.code === code);
        if (!row) return;
        const button = row.querySelector(`[data-move="${direction === 'up' ? 'up' : 'down'}"]`);
        (button.disabled ? row.querySelector('[data-move]:not(:disabled)') : button)?.focus();
    }

    async function saveOrder(button) {
        saving = true;
        sortable.option('disabled', true);
        updateMoveButtons();
        error.hidden = true;
        error.textContent = root.dataset.orderError;
        try {
            const response = await fetch(root.dataset.reorderUrl, {
                method: 'POST',
                headers: {'X-CSRFToken': form.elements.csrfmiddlewaretoken.value},
                body: new URLSearchParams({codes: JSON.stringify(Array.from(list.children, row => row.dataset.code))}),
            });
            const data = await response.json();
            if (!response.ok || !data.ok) {
                error.textContent = data.error || root.dataset.orderError;
                throw new Error();
            }
            if (button) {
                sessionStorage.setItem('reviewerGroupMoveFocus', JSON.stringify([
                    button.closest('[data-code]').dataset.code, button.dataset.move,
                ]));
            }
            // The server decides which group the org chart fills after a move.
            window.location.reload();
        } catch {
            savedOrder.forEach(row => list.append(row));
            error.hidden = false;
            saving = false;
            sortable.option('disabled', false);
            updateMoveButtons();
            if (button) focusMove(button.closest('[data-code]').dataset.code, button.dataset.move);
        }
    }

    const sortable = Sortable.create(list, {
        handle: '.drag-handle',
        animation: 150,
        onEnd(event) {
            if (event.oldIndex !== event.newIndex) saveOrder();
        },
    });
    list.querySelectorAll('[data-move]').forEach(button => {
        button.addEventListener('click', () => {
            if (saving) return;
            const row = button.closest('[data-code]');
            const up = button.dataset.move === 'up';
            const sibling = up ? row.previousElementSibling : row.nextElementSibling;
            if (!sibling) return;
            up ? sibling.before(row) : sibling.after(row);
            saveOrder(button);
        });
    });
    const moveFocus = sessionStorage.getItem('reviewerGroupMoveFocus');
    if (moveFocus) {
        sessionStorage.removeItem('reviewerGroupMoveFocus');
        focusMove(...JSON.parse(moveFocus));
    }
})();
