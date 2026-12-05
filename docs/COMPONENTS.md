# Components

The dashboard pages are built from a small set of components. This document names them, so a
new page uses what exists. Every class below is in a stylesheet today.

## Rules

1. A new template uses the components of this document.
2. A template has no inline `style=""`.
3. Colours, borders and shadows come from the variables of `:root` and `[data-theme="dark"]` in `static/css/main.css`, never from a literal colour.
4. A piece that is missing is added to a stylesheet and to this document in the same change.

Some old templates still break these rules (inline `style=""`, literal colours). They are not
examples to copy.

## Stylesheets

| File | What it holds |
|---|---|
| `static/css/main.css` | The base of all dashboard pages: the variables, cards, buttons, badges, tables, alerts, forms, dialogs, the person picker, filters and pagination |
| `static/css/dashboard.css` | The home page of the dashboard: the steps, the sub headings, the `sr-only` class. The page of a person and the page of a cycle load it too. `reviewees.css` adjusts `.dash-subhead` in `.rv-figures` and in `.rv-manage` |
| `static/css/reviewees.css` | The pages of a person, the list of people and the page of a cycle |
| `static/css/org_chart.css` | The org chart pages |
| `static/css/reports.css` | The report pages and the questionnaire editor |

`templates/admin_dashboard/base.html` loads `main.css` and sets the theme (light or dark) on the
`html` element. `reports.css` and `org_chart.css` have components of their own pages that this
document does not list. A template loads any other stylesheet in `{% block extra_css %}`. For example,
`reviewee_detail.html` loads `dashboard.css` and `reviewees.css`.

## Components

### Page header

The title of a page, with an optional line of text and the page actions. A page of one person
adds a back link, a title row and a group of actions.

- Classes: `.page-header`, `.page-description`, `.rv-header`, `.rv-title`, `.rv-back`
- Stylesheet: `main.css` (`.page-header`, `.page-description`), `reviewees.css` (the classes that start with rv-)
- Template: `templates/admin_dashboard/reviewee_detail.html`

```html
<a href="{% url 'reviewee_list' %}" class="rv-back"><svg ...></svg>{% trans 'Reviewees' %}</a>

<div class="page-header rv-header">
    <div>
        <div class="rv-title">
            <h1>{{ reviewee.name }}</h1>
            <span class="badge badge-success">{% trans 'Completed' %}</span>
        </div>
        <p>{{ reviewee.email }}</p>
    </div>
    <div class="rv-actions">...</div>
</div>
```

### Card

A box with a header, a body and a footer. Use it for each block of a page.

- Classes: `.card`, `.card-header`, `.card-title`, `.card-body`, `.card-footer`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/partials/reviewee_reviewers_card.html`

```html
<section class="card" aria-labelledby="reviewers-title">
    <div class="card-header"><h2 class="card-title" id="reviewers-title">{% trans 'Reviewers' %}</h2></div>
    <div class="card-body">...</div>
    <div class="card-footer">
        <button type="submit" class="btn btn-secondary" name="action" value="save">{% trans 'Save reviewers' %}</button>
    </div>
</section>
```

### Buttons

A button or a link that looks like a button. `.btn-primary` is the main action of a block.
`.btn-sm` makes the button smaller. `.rv-actions` puts several buttons in a row.

- Classes: `.btn`, `.btn-primary`, `.btn-secondary`, `.btn-danger`, `.btn-sm`, `.rv-actions`
- Stylesheet: `main.css` (the buttons), `reviewees.css` (`.rv-actions`)
- Template: `templates/admin_dashboard/reviewee_detail.html`

```html
<div class="rv-actions">
    <a href="{% url 'reviewee_edit' reviewee.uuid %}" class="btn btn-secondary">{% trans 'Edit details' %}</a>
    <a href="{% url 'send_reminder_form' reminder_cycle.uuid %}" class="btn btn-primary">{% trans 'Send Reminder' %}</a>
</div>
```

### Badges

A short label for a status or a category. A status badge uses `.badge-success`, `.badge-info`,
`.badge-warning` or `.badge-secondary`.

The badge of a reviewer group is `.badge`, `.badge-group` and a colour class. The colour class is
not built from the name of the group. The server gives it to the template as `row.colour_class`.
A row without one gets `.group-none`. `.badge-group` takes its colours from the CSS variables
`--g` and `--g-ink`, and a colour class sets these two. `main.css` has `.group-self` and
`.group-none`. The other colour classes are `group-` and the name of a colour of a fixed palette
(`reviews/palette.py`). The base template writes their rules into the page, with a light and a
dark value (`group_palette_css` in `reviews/templatetags/group_texts.py`). These classes are
colours, not groups: any group can use any colour of the palette, and a group with no colour in the
palette gets `.group-none`. `[data-theme="dark"] .badge-group` in `main.css` adjusts the badge for
the dark theme.

- Classes: `.badge`, `.badge-success`, `.badge-info`, `.badge-warning`, `.badge-secondary`, `.badge-group`, `.group-self`, `.group-none`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/partials/cycle_progress_table.html`

```html
<span class="badge badge-group {{ row.colour_class|default:'group-none' }}">{{ row.label }}</span>
```

### Table

A table in a wrapper that scrolls on a narrow screen. `.person-email` is for the email under a
name. `.rv-num` aligns a column of numbers.

- Classes: `.table-wrapper`, `.table`, `.person-email`, `.rv-num`
- Stylesheet: `main.css`, `reviewees.css` (`.rv-num`)
- Template: `templates/admin_dashboard/partials/cycle_progress_table.html`

```html
<div class="table-wrapper">
    <table class="table" aria-labelledby="current-{{ cycle.uuid }} current-{{ cycle.uuid }}-about">
        <thead><tr><th scope="col">{% trans 'Category' %}</th><th scope="col" class="rv-num">{% trans 'Invited' %}</th></tr></thead>
        <tbody>
            <tr>
                <th scope="row"><span class="badge badge-group {{ row.colour_class|default:'group-none' }}">{{ row.label }}</span></th>
                <td class="rv-num">{{ row.invited }}</td>
            </tr>
        </tbody>
    </table>
</div>
```

### Alert

A message in a box, in the colour of its kind.

- Classes: `.alert`, `.alert-success`, `.alert-error`, `.alert-warning`, `.alert-info`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/bulk_send_invitations.html`

```html
<div class="alert alert-warning">
    <div>
        <strong>{% trans 'No emails have been sent yet.' %}</strong>
        ...
    </div>
</div>
```

(This template also has an inline `style=""` on its alert. That is old code, not an example to copy.)

### Form fields

A label and a field in a group. `.form-check` is a checkbox with its text. `.help-text` is the
small text under a field (see Small note).

- Classes: `.form-group`, `.form-label`, `.form-control`, `.form-check`, `.form-check-input`, `.help-text`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/partials/reviewee_start_dialog.html`

```html
<div class="form-group">
    <label class="form-label" for="start-questionnaire-{{ dialog_key }}">{% trans 'Questionnaire' %}</label>
    <select class="form-control" name="questionnaire_id" id="start-questionnaire-{{ dialog_key }}" required>...</select>
</div>
<fieldset class="form-group">
    <legend class="form-label">{% trans 'Feedback Categories' %}</legend>
    <label class="form-check"><input type="checkbox" class="form-check-input" name="include_{{ group.code }}">{{ group.card }}</label>
</fieldset>
```

### Dialog

A `<dialog>` that opens on a button and closes on a button. `static/js/reviewees.js` opens it
for an element with `data-reviewee-dialog` (the value is the id of the dialog). An element with
`data-close-reviewee-dialog` closes it. A `<form method="dialog">` closes it too.

`.reviewee-dialog-wide` makes the dialog wide enough for two columns (see Email preview).

- Classes: `.modal-content`, `.reviewee-dialog`, `.reviewee-dialog-wide`, `.reviewee-start-form`
- Attributes: `data-reviewee-dialog`, `data-close-reviewee-dialog`
- Stylesheet: `main.css` (`.modal-content`), `reviewees.css` (the classes that start with reviewee-)
- Template: `templates/admin_dashboard/partials/reviewee_start_dialog.html`

```html
<dialog id="start-review-{{ dialog_key }}" class="modal-content reviewee-dialog" aria-labelledby="start-review-title-{{ dialog_key }}">
    <div class="card-header">
        <div><h2 class="card-title" id="start-review-title-{{ dialog_key }}">{% trans 'Start a review' %}</h2></div>
        <form method="dialog"><button class="btn btn-sm btn-secondary" aria-label="{% trans 'Close' %}" autofocus>&times;</button></form>
    </div>
    ...
    <div class="card-footer"><button type="button" class="btn btn-secondary" data-close-reviewee-dialog>{% trans 'Cancel' %}</button>...</div>
</dialog>
```

The button that opens it (`templates/admin_dashboard/reviewee_detail.html`):

```html
<button type="button" class="btn btn-primary" data-reviewee-dialog="start-review-detail" aria-haspopup="dialog">{% trans 'Start review' %}</button>
```

### Popover menu

A small menu of actions that opens under a button, with the browser's `popover` attribute.
`.reviewee-more` is the button with the three dots.

- Classes: `.reviewee-popover`, `.reviewee-menu`, `.reviewee-more`
- Attribute: `data-reviewee-popover`
- Stylesheet: `reviewees.css`
- Template: `templates/admin_dashboard/reviewee_detail.html`

```html
<button type="button" class="btn btn-secondary reviewee-more" popovertarget="reviewee-actions" data-reviewee-popover aria-label="{% trans 'Actions' %}: {{ reviewee.name }}"><svg ...></svg></button>
<div id="reviewee-actions" class="reviewee-popover reviewee-menu" popover="auto" aria-label="{% trans 'Actions' %}: {{ reviewee.name }}">
    {% if access.manage %}<a href="{% url 'reviewee_delete' reviewee.uuid %}" class="reviewee-delete">{% trans 'Delete' %}</a>{% endif %}
</div>
```

### Person picker and chips

A field where a person types a name, picks people from a list and sees them as chips.
`static/js/reviewee_picker.js` builds the field inside an empty element with the attributes
below. `data-field-name` is the name of the form field, `data-initial` the people already chosen
and `data-placeholder` the text of the empty field. An entry of `data-initial` is
`{"uuid", "name", "email"}` for a person or `{"email"}` for an address. The classes `.rp-chips`,
`.rp-chip`, `.rp-chip-remove`, `.rp-input` and `.rp-dropdown` are made by the script. The
template only writes the element with the attributes.

A chip can also be a bare email address. With `data-email-field-name` the picker takes addresses:
Enter or a comma makes a chip of a typed address, a paste of several addresses makes several
chips, and the addresses go in one hidden field with that name, joined with `, `. With
`data-search="off"` the picker has no people search and no "Create new reviewee", so only
addresses are possible. The list closes when the focus leaves the picker.

- Classes: `.reviewee-picker`, `.rp-chips`, `.rp-chip`, `.rp-chip-remove`, `.rp-input`, `.rp-dropdown`
- Attributes: `data-reviewee-picker`, `data-field-name`, `data-email-field-name`, `data-search`, `data-initial`, `data-placeholder`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/partials/reviewee_reviewers_card.html`

```html
<div data-reviewee-picker data-field-name="{{ category.code }}_reviewees" data-email-field-name="{{ category.code }}_emails" data-initial="{{ category.initial }}" data-placeholder="{{ category.placeholder }}"></div>
```

### Email preview

An email as it goes out: the subject and the HTML in a frame. `static/js/email_preview.js` loads
it, and loads it again when a field with `data-preview-field` in the same form or dialog changes.
The parameters of the partial are in its top comment. `when_shown` loads the preview the first
time it is on the screen, for a preview in a dialog. `.invite-split` puts a form and its preview
in two columns, and in one column on a narrow screen. The wrapper has the class email-preview,
which has no rule of its own.

- Classes: `.email-preview-subject`, `.email-preview-frame`, `.invite-split`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/partials/_email_preview.html`

```html
<div class="invite-split">
    <div>...</div>
    <div>{% include 'admin_dashboard/partials/_email_preview.html' with kind='reviewer' reviewee=reviewee.uuid when_shown=True %}</div>
</div>
```

### Reviewers card

The body of the card that lists the reviewers per category: a row for each category with a label
and the people.

- Classes: `.rv-cats`, `.rv-cat`, `.rv-cat-label`, `.rv-people`, `.rv-chip`
- Stylesheet: `reviewees.css`
- Template: `templates/admin_dashboard/partials/reviewee_reviewers_card.html`

```html
<div class="rv-cats">
    <div class="rv-cat">
        <div class="rv-cat-label"><span>{{ category.label }}</span></div>
        <div class="rv-people"><span class="rv-chip">{{ person.name }}</span></div>
    </div>
</div>
```

### Small note

`.help-text` is small grey text under a field or a heading. `.rv-note` is a note in a box.

- Classes: `.help-text`, `.rv-note`
- Stylesheet: `main.css` (`.help-text`), `reviewees.css` (`.rv-note`)
- Template: `templates/admin_dashboard/partials/reviewee_reviewers_card.html`

```html
<p class="help-text">{% trans 'A change in this list applies to the next review. A review in progress keeps its reviewers.' %}</p>
<p class="rv-note" data-source-line ...>{% trans 'From the org chart' %}</p>
```

### Label and value list

A list of labels with their values, in two columns.

- Classes: `.rv-dl`
- Stylesheet: `reviewees.css`
- Template: `templates/admin_dashboard/reviewee_detail.html`

```html
<dl class="rv-dl">
    <dt>{% trans 'Email' %}</dt><dd>{{ reviewee.email }}</dd>
    <dt>{% trans 'Department' %}</dt><dd>{{ reviewee.department|default:'—' }}</dd>
</dl>
```

### Progress

A bar that shows how far a task is, with a sentence above it that says the same. Hide the bar
from screen readers, because the sentence tells them. The width of the bar is the one inline
`style=""` that exists, because the value is not known when the stylesheet is written.

- Classes: `.progress`, `.progress-bar`, `.rv-answered`
- Stylesheet: `main.css` (`.progress`, `.progress-bar`), `reviewees.css` (`.rv-answered`)
- Template: `templates/admin_dashboard/partials/reviewee_current_review.html`

```html
<p class="rv-answered">{% blocktrans trimmed with answered=review.answered invited=review.invited %}{{ answered }} of {{ invited }} invited reviewers answered{% endblocktrans %}</p>
<div class="progress" aria-hidden="true"><div class="progress-bar" style="width: {% widthratio review.answered review.invited 100 %}%"></div></div>
```

### Steps and sub headings

`.dash-steps` is an ordered list of steps. A step has the class `is-done` or `is-next`.
`.dash-subhead` is a small heading that divides a card. `.dash-more` is a `<details>` that holds
the rest of a long list.

- Classes: `.dash-steps`, `.dash-subhead`, `.dash-more`
- Stylesheet: `dashboard.css`; `reviewees.css` also styles `.dash-subhead` inside `.rv-figures`. The page of a person loads both files.
- Template: `templates/admin_dashboard/reviewee_detail.html` (the steps), `templates/admin_dashboard/dashboard.html` (the sub headings and the list)

```html
<ol class="dash-steps rv-steps">
    <li class="is-done"><b>{% trans 'Details' %}</b>{% trans 'Name and email are set.' %}</li>
    <li class="is-next"><b>{% trans 'Reviewers' %}</b>{% trans 'Select the people who give feedback.' %}</li>
</ol>
```

```html
<p class="dash-subhead">{% trans 'Suggestions' %}</p>
```

### Page layout of a person

A main column and a narrow column at the side. The side column goes under the main one on a
narrow screen.

- Classes: `.rv-grid`, `.rv-main`, `.rv-side`
- Stylesheet: `reviewees.css`
- Template: `templates/admin_dashboard/reviewee_detail.html`

```html
<div class="rv-grid">
    <div class="rv-main">...</div>
    <aside class="rv-side">...</aside>
</div>
```

### New cycle page

Two cards side by side, "One person" and "Several people". They stack when a card has no room
for its content. In the card "Several people", `.new-cycle-checks` puts the departments in a row
that wraps, `.new-cycle-choices` lists the sources of reviewers, and each `.new-cycle-choice` is a
radio button with its text in a box. `.new-cycle-details` is the box about the chosen
questionnaire, `.new-cycle-links` the choice of the links email, and `.new-cycle-actions` the
buttons of the footer, which wrap.

- Classes: `.new-cycle`, `.new-cycle-checks`, `.new-cycle-choices`, `.new-cycle-choice`, `.new-cycle-details`, `.new-cycle-links`, `.new-cycle-actions`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/review_cycle_form.html`

```html
<div class="new-cycle">
    <section class="card">...</section>
    <section class="card">
        ...
        <div class="new-cycle-choices">
            <label class="new-cycle-choice"><input type="radio" name="bulk_source" value="chart"><span>...</span></label>
        </div>
        ...
        <div class="card-footer new-cycle-actions">...</div>
    </section>
</div>
```

### Filters and pages of a list

`.list-filters` holds the tabs and the fields that filter a list. `.stage-tabs` and `.stage-tab`
are the tabs. `.list-filter-fields` holds the search field and the selects. `.pagination` has
the links to the previous and next page. `.reviewee-pagination` is the footer of the card that
holds the page links and the page size.

- Classes: `.list-filters`, `.stage-tabs`, `.stage-tab`, `.list-filter-fields`, `.pagination`, `.pagination-link`, `.pagination-info`, `.reviewee-pagination`
- Stylesheet: `main.css`, `reviewees.css` (`.reviewee-pagination`)
- Template: `templates/admin_dashboard/reviewee_list.html`

```html
<form id="reviewee-filters" method="get" class="list-filters">
    <nav class="stage-tabs" aria-label="{% trans 'Filter by review status' %}">
        <a href="{% querystring stage=None page=None %}" class="stage-tab"{% if not stage %} aria-current="true"{% endif %}>{% trans 'All people' %} <span>{{ total_count }}</span></a>
    </nav>
    <div class="list-filter-fields">
        <input id="reviewee-search" type="search" name="q" value="{{ q }}" class="form-control" ...>
    </div>
</form>
```

```html
<nav class="pagination" aria-label="{% trans 'Reviewee pages' %}">
    {% if reviewees.has_previous %}<a href="{% querystring page=reviewees.previous_page_number %}" class="pagination-link">{% trans 'Previous' %}</a>{% endif %}
    <span class="pagination-info">...</span>
</nav>
```

### Page of a running cycle

The page of a running cycle has the layout of the page of a person. The side column has one card,
"Manage this review", with the class `.rv-manage`. A part of that card is an `h3.dash-subhead`
(the first one also `.is-first`), a line with the state, then the actions: in this card a button
takes the full width, and an `.rv-link` or an `.rv-link-button` goes on its own line.
`.rv-link-button` is a `<button>` that looks like `.rv-link`. Use it for a small action that is a
form or a script, for example the actions in the row of a reviewer. `.is-danger` makes it red, for
"Remove". In a table, the actions of a row stay on one line. `.rv-share-row` is one link to share:
the badge of the group and a button. Every row has the same grid, so the buttons have one width.
`.rv-share-url` is the address of the link in that row: it spans the whole row and breaks anywhere.
It is hidden until copying fails (the script removes `hidden`), and a `<noscript>` copy shows it
without JavaScript.
In the main column, `.empty-state` gives its button space above it. The status words in the rows
that admins and HR see have a colour class: `.rv-text-success` ("Invited by email"),
`.rv-text-perception` ("Completed"), `.rv-text-warning` ("In Progress") and `.rv-text-muted`
("Via invite link", "Awaiting claim", "Pending", "—"). The rows of other users get no colour class.

- Classes: `.rv-manage`, `.rv-link-button`, `.is-danger`, `.rv-share-row`, `.rv-share-url`, `.rv-text-success`, `.rv-text-perception`, `.rv-text-warning`, `.rv-text-muted`
- Stylesheet: `reviewees.css`
- Template: `templates/admin_dashboard/partials/cycle_running.html`

```html
<section class="card rv-manage" aria-labelledby="manage-title">
    <div class="card-header"><h2 class="card-title" id="manage-title">{% trans 'Manage this review' %}</h2></div>
    <div class="card-body">
        <h3 class="dash-subhead is-first">{% trans 'Invitations' %}</h3>
        <p>...</p>
        <form method="post" action="..."><button type="submit" class="btn btn-primary">{% trans 'Send All Pending Invites' %}</button></form>
        <a href="..." class="rv-link">{% trans 'Manage Invitations' %}</a>

        <h3 class="dash-subhead">{% trans 'Links to share' %}</h3>
        <div class="rv-share-row">
            <span class="badge badge-group {{ link.code|group_class:groups }}">{{ link.label }}</span>
            <button type="button" class="btn btn-sm btn-secondary">{% trans 'Copy Link' %}</button>
        </div>
    </div>
</section>
```

```html
<button type="submit" class="rv-link-button is-danger">{% trans 'Remove' %}</button>
```

### Empty state

The text that a list shows when it has no rows.

- Classes: `.empty-state`
- Stylesheet: `main.css`
- Template: `templates/admin_dashboard/reviewee_list.html`

```html
<div class="card"><div class="card-body"><div class="empty-state">
    <h2 class="card-title">{% trans 'No reviewees yet' %}</h2>
    <p class="help-text">...</p>
</div></div></div>
```

### Screen reader text

Text that only a screen reader reads, for example the label of a field that has no visible
label. It is in `dashboard.css`, so a template that uses it loads that stylesheet.

- Classes: `.sr-only`
- Stylesheet: `dashboard.css`
- Template: `templates/admin_dashboard/dashboard.html`

```html
<td><span class="sr-only">{% trans 'No' %}</span></td>
```
