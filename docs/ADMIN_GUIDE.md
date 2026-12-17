# Admin Guide

Complete guide for administrators setting up and managing the 360 feedback system.

## Table of Contents

- [Initial Setup](#initial-setup)
- [Organization Settings](#organization-settings)
- [Who Can See What](#who-can-see-what)
- [Managing Reviewees](#managing-reviewees)
- [Org Chart](#org-chart)
- [Saved Reviewer Lists](#saved-reviewer-lists)
- [Creating Review Cycles](#creating-review-cycles)
- [Managing Invitations](#managing-invitations)
- [Closing Cycles & Generating Reports](#closing-cycles--generating-reports)
- [Questionnaire Management](#questionnaire-management)

---

## Initial Setup

### First-Time Setup Wizard

1. **Access the setup wizard** at `/setup/` when first deploying
2. **Create admin account** - Username and password for system administration
3. **Configure organization** - Name and contact email
4. **Set email settings** - SMTP configuration for notifications
5. **Optional: Generate test data** - Creates sample reviewees and cycles to explore the system

### Post-Setup Access

After setup, access the admin dashboard at `/dashboard/`

---

## Organization Settings

Navigate to **Organization > Settings** to configure:

### Organization Details
- **Organization Name** - Displayed in emails and reports
- **Contact Email** - Primary organization contact

### Email (SMTP) Settings
- **SMTP Host** - Your email server (e.g., `smtp.gmail.com` or `host.docker.internal` for local Mailpit)
- **SMTP Port** - Common ports: 587 (TLS), 465 (SSL), 25 (Plain)
- **SMTP Username** - Authentication username (usually your email)
- **SMTP Password** - Authentication password or app-specific password
- **Use TLS** - Enable for port 587 (recommended)
- **From Email** - Email address shown as sender in notifications

**Important:** Settings are stored in the database and persist across container restarts. Changes take effect immediately without restart.

### Settings managed by environment variables

If a setting has a matching environment variable in your `.env` (or compose
file), the environment owns it: the deployment rewrites that value on every
container start. Those fields are shown read-only on the Settings page, labelled
*"Managed by `EMAIL_HOST` in the environment"*, so an edit you make in the UI
can't be silently reverted by the next restart.

| Setting | Environment variable |
|---------|----------------------|
| Organization Name | `ORGANIZATION_NAME` |
| Default Language | `ORGANIZATION_LANGUAGE` |
| Contact Email / From Email | `DEFAULT_FROM_EMAIL` |
| SMTP Host | `EMAIL_HOST` |
| SMTP Port | `EMAIL_PORT` |
| SMTP Username | `EMAIL_HOST_USER` |
| SMTP Password | `EMAIL_HOST_PASSWORD` |
| Use TLS | `EMAIL_USE_TLS` |

To manage a setting from the UI instead, leave its variable unset — or set it to
an empty value (`EMAIL_HOST=`), which hands the field back to the UI without
removing the line. Settings with no environment variable (anonymity threshold,
registration options) are always editable in the UI.

### Report Settings
- **Minimum Responses for Anonymity** - Minimum number of responses required to display results
  - Set to `1` for small teams where anonymity is less critical
  - Set to `3+` for larger teams to protect reviewer anonymity
  - Groups with fewer responses than the threshold are hidden in reports. A department with two staff members needs a threshold of 2, or the direct-report group is hidden for its head.
  - Self-assessments are always shown regardless of this setting. Every group that behaves as manager is also exempt from the threshold. The report shows each of these groups with one response.
- **Automatically send report email when generated** - Send the reviewee the report-ready email when the cycle completes. This is the starting value of the box **Email the report when the review closes**. Admins and HR change it for one review (see [Email the Report When the Review Closes](#email-the-report-when-the-review-closes)).
- **Attach the report as a PDF to the email** - Add the report PDF to the report-ready email. On by default.
- **Report PDF Retention (days)** - How long Blik keeps a stored report PDF. Leave it empty to use the default from `REPORT_PDF_RETENTION_DAYS` (30 days). After this period the PDF is deleted. The report page then shows **Regenerate PDF** instead of **Download PDF**. See [Report PDFs](#report-pdfs).

### Reviewer groups

A reviewer group holds people who give feedback from the same perspective. The default groups are peers, manager and direct reports. Your organization can add its own groups, such as "Customers" or "Project leads".

Open **Reviewer groups** under **Organization > Settings**.

- **Add a group:** Click **Add group**. Enter a **Name**. Choose **Behaves as**. Choose a **Colour**. Click **Save Changes**.
- **Rename a group:** Click **Edit**. Change **Name**. Click **Save Changes**. You can also change **Colour** in this dialog.
- **Reorder groups:** Use **Move group up** or **Move group down**. You can also use the **Drag to move** handle. Lists, forms, reports and charts follow this order.
- **Switch a group off:** Clear **On**. New reviews do not offer the group. Select **On** to use it again.
- **Delete a group:** Click **Delete**. Confirm the deletion. You can delete only a group that your organization added. The group also leaves the saved reviewer lists. The reviews that exist keep it.

**Behaves as** sets the rules of the group. The name does not set these rules.

| Rule | Manager | Peers | Direct reports | Other |
|---|---|---|---|---|
| Exempt from the anonymity threshold | Yes | No | No | No |
| Answers needed for an average | 1 | 2 | 2 | 2 |
| The org chart fills it | With the managers | With the peers | With the direct reports | No |
| Offer to add the person to the chart on the reviewee page | Yes | No | Yes | No |

The org chart fills the first group that is on for each kind: manager, peers and direct reports. The settings page marks it **filled from the org chart**. Fill the other groups by hand. Only the groups marked **filled from the org chart** that behave as manager or direct reports offer to add a person to the chart.

**Limits:**

- At least one reviewer group must stay on. At most eight can be on. These limits do not count the self-assessment.
- A group name has 1 to 40 characters. Groups that are on must have different names. Uppercase and lowercase letters count as the same.
- Groups that are on must have different colours. The eight colours are green, amber, blue, berry, olive, purple, brown and sky.
- When you switch a group on, Blik chooses a free colour if another group uses its colour.
- You can rename, recolour, reorder or switch off the built-in groups. You cannot delete them or change **Behaves as** for them.

The self-assessment is fixed. The page marks it **always there**. It comes first. You cannot rename, recolour, reorder or delete it. A review can leave it out.

A review keeps the groups it started with, including their names, colours, order and rules. Changes apply only to new reviews. Existing reviews keep a group even after you switch it off or delete it.

Keep the groups few and broad. A group of one person has no anonymity.

#### Names in other languages

The group dialog has a **Names in other languages** part with one field per language. Enter a name for each language you need. Each name has at most 40 characters. Click **Save Changes**.

Without a name for the reader's language, the group shows the name above as you typed it. A reader who uses Deutsch (Du) sees the name for Deutsch (Du). Without it, this reader sees the name for Deutsch (Sie). A built-in group that you have not renamed keeps its translated name.

---

## Who Can See What

Blik has two roles inside an organization:

| | Organization Admin | Organization Member |
|---|---|---|
| Cycles list & detail | All cycles in the organization | Only cycles where they are the reviewee |
| Reports | All reports in the organization | Only their own |
| Organization settings, team, API tokens | Yes | No |

Feedback is anonymous to *everyone*, admins included: the system stores no link
between a reviewer's identity and their answers, and responses below the
anonymity threshold are hidden in reports (see [Report Settings](#report-settings)).

A member's own report reaches them through a private link containing an access
token. That link needs no login — treat it as a secret. It is shown to admins on
the cycle page and emailed to the reviewee when a cycle closes.

**An API token has full access to all data of the organization**: every person,
review and report, whoever created the token. Only an admin with API access can
create one. A token keeps this access when its creator is no longer an admin, so
revoke the tokens you no longer use in the settings.

With a token you get more detail inside a report, so that you can build your own. A group
below the anonymity threshold has `"insufficient": true`, but its average and its
number of answers stay in the data. Each report also has `anonymity_threshold`, the
current setting. Blik's own reports hide such a group; a report that you build with
the API has to do that itself. The [developer documentation](https://blik360.com/developers/)
describes how. Give a token only to a system or a person who may see these numbers.

A user who opens the API with their login, without a token, has the same rights as in
the dashboard, and a reviewee does not get the numbers of these groups.

---

## Managing Reviewees

### The people list

The **Reviewees** list shows each person's review status and two result columns:

- **Score** is the latest overall score and its change, the same numbers as on the person's page. A change appears only when the report includes it.
- **Trend** has one point per closed review with an available score and the questionnaire of the latest report, up to six reviews, oldest first. One review gives one dot. The line uses the same rise per score point across rows, with very wide ranges compressed to fit. It shows the direction and size of change; **Score** shows the level.

Both columns are visible at first and can be switched off under **Columns**. They use the version of the report the reader may open. A manager sees for a direct report the same version as when the manager opens that person's report. A person without permission to view all reports sees their own row's reviewee version, including its anonymity rules. A person without a report has **—** in **Score** and an empty **Trend** cell. Results change only when a closed review has an available report, not as invitations or answers arrive.

Every row has the same two buttons: **View** opens the page of the person, and the **⋯** menu holds the other steps. The menu has **View Cycle** for a person with a running review, **Start review** (**Start a new review** when a review runs), **View latest report**, **Edit details** and **Delete**. A user who may not manage the organization sees only **View Cycle** and **View latest report** there.

### Reviewees and reviewers

A **reviewee** gets reviews. A **reviewer** only gives feedback to others. A new person in a reviewer field (on the page of a reviewee, or on the page that assigns reviewers) becomes a reviewer, not a reviewee. A team member is a reviewer too: somebody who signs up or accepts an invitation does not become a reviewee.

Only active reviewees count for your plan, and only if you have a subscription. Reviewers and team members never count: you can invite them also when the plan is full. If you pay with credits, a review cycle costs one credit. A reviewee costs no credit, and there is no limit on the number of reviewees.

The tab **Only reviewers** of the reviewee list shows the reviewers. To review one of them, make the person a reviewee in one of these ways:

- Click **Make reviewee** on the tab or on the page of the person.
- Click **Add Reviewee** and type the name or the email. Blik suggests the reviewers you have. Choose one, and the form fills in what Blik knows.
- To test Blik on yourself, open **New cycle** and click **Start a test cycle** under **Try it on yourself**. Blik shows this until the first review cycle exists.

People who come in through a CSV import or the API become reviewees, also when they were a reviewer before. A new person from **Add member** in the org chart becomes a reviewee. A reviewer that you choose there stays a reviewer. Only an administrator can make somebody a reviewee.

To invite a deactivated person again, you need the permission to manage the organization. The person then becomes active as a reviewer. An invitation from before the deactivation does not work any more.

To go back, choose **Change to only a reviewer** in the **⋯** menu on the page of the person. The earlier reviews and reports stay. Blik refuses this while a review of the person runs.

When your plan is full, Blik does not add a reviewee and says so.

Blik recognises a person by the email address, and capitals make no difference.

### Creating Reviewees

1. Navigate to **Dashboard → Reviewees → Add Reviewee**
2. Enter:
   - **Name** - Full name of the person being reviewed
   - **Email** - Email for notifications (self-assessment link, report ready)
   - **Department** (optional) - Organizational unit
   - **Position** (optional) - Job title
3. Click **Add Reviewee**

### Editing Reviewees

1. Navigate to **Dashboard → Reviewees**
2. Click **Edit** next to the reviewee
3. Update information and click **Save Changes**

### Deactivating Reviewees

1. Click **Delete** next to the reviewee
2. Confirm deletion
3. Reviewees are marked inactive rather than deleted (preserves historical data)

A deactivated person who has an account can still log in, but only to view their own profile page and their own reports: they cannot open another page or change anything, and a manager who is deactivated can no longer read the reports of their unit. The reviewer picker does not offer a deactivated person. Blik never shuts out an organization admin because of their own person record.

---

## Org Chart

The org chart records who is in which unit and who manages it. Blik uses it to suggest managers, peers and direct reports for a review cycle, and to fill the reviewers of bulk-created cycles. Open it at **Dashboard → Organization → Org chart**. Only users with the permission to manage the organization can edit it.

### How Units Work

- A **unit** is a department or a team. It has a name. Unit names are unique in an organization.
- A unit has a **manager row** and a **member row**. A person is in a unit once, as manager or as member.
- Units **stack**: when the manager of unit B is a member of unit A, the chart shows B under A. So one person can manage one unit and be a member of another.
- People who are in no unit are listed under **Not in a unit**.

### Editing the Chart

The page has two views. Use the **Chart** and **Outline** tabs to switch.

- **Chart** shows the units as boxes in a tree. Use **+**, **−** and **Fit to screen** to zoom. Drag the background to move around. Click **N units below** on a unit to collapse or expand the units under it.
- **Outline** shows the units as a list. Use **Expand all** and **Collapse all**. Drag a unit onto another unit to place it below that unit.

Actions:

1. Click **New unit** and enter a name.
2. Open the **⋯** menu of a unit for **Add manager**, **Add member**, **Rename**, **Place under another unit** and **Delete unit**.
   - **Add manager** and **Add member** open a picker. Find a person, or type a name and email to add someone new.
   - **Place under another unit** makes the manager of this unit a member of the unit above. Blik refuses this when the unit has no manager, when the target unit is below this unit in the tree, or when the manager already manages the target unit.
   - **Delete unit** keeps the people in Blik. People who are in no other unit move to **Not in a unit**.
3. Drag a person onto the manager row or the member row of a unit to move them there. Hold **Alt** (or **Ctrl**) while you drag to copy the person, so they stay in the first unit too. Drag a person from **Not in a unit** onto a unit to place them. Drag a person onto **Not in a unit**, or click **×** on the person, to take them out of a unit.

### Importing a CSV File

1. Click **Import CSV**, choose the file and click **Next**. The file must be a UTF-8 CSV file smaller than 1 MB. Comma, semicolon and tab separators work.
2. On the **Import CSV** page, check **Which column is which?**. Blik guesses the mapping from the column names. Correct a choice where needed. The first five rows of the file show which column goes to which field.
3. Click **Import**.

The file has one row per person. Give the email column and a name column, or a first-name column and a last-name column. The department column and the manager column are optional. The manager column holds the manager's email, or the manager's name as it is written in the file.

| Name | Email | Department | Manager |
|------|-------|------------|---------|
| Anna Berg | anna@example.com | Engineering | |
| Tom Vos | tom@example.com | Engineering | anna@example.com |
| Lea Kuhn | lea@example.com | Engineering | Anna Berg |

Blik recognises common column names in English, German and Dutch, in any letter case: for example `Name`, `Vollständiger Name`, `Naam`; `First name`, `Vorname`, `Voornaam`; `Last name`, `Nachname`, `Achternaam`; `Email`, `E-Mail-Adresse`, `E-mailadres`; `Department`, `Team`, `Abteilung`, `Afdeling`; `Manager`, `Supervisor`, `Reports to`, `Vorgesetzter`, `Leidinggevende`. Other column names work too: map them by hand in step 2.

Each person who is named as a manager gets a unit. They are its manager. The people who report to them are its members. The unit is named after the manager's department, or after the manager when the department is empty. So a head of department is a member of the director's unit and the manager of their own unit.

A manager can lead more than one unit. People who have the same manager and different departments get one unit per department, named after that department. The people of one unit are not the peers of the people of the other unit. In this example Tom Vos leads the units Research and Service Center:

| Name | Email | Department | Manager |
|------|-------|------------|---------|
| Tom Vos | tom@example.com | Production | anna@example.com |
| Lea Kuhn | lea@example.com | Research | tom@example.com |
| Jan Smit | jan@example.com | Research | tom@example.com |
| Eva Bos | eva@example.com | Service Center | tom@example.com |

Two groups of people stay in the manager's own unit: people who are a manager themselves, and people with no department or with the department of their manager. To get one unit per manager, as before, set **Department** to **Not in the file** in step 2.

Before the import, Blik shows the org chart as it is after the import. New units have a mark, and so have the people who are new in Blik or new in a unit.

Blik checks the file before it writes anything. It reports these errors with the line number: an invalid email, an email that is in the file twice, an empty name, a manager who is not in the file, a manager name that matches more than one person (use the email instead), and a person who is their own manager. Nothing is imported while there is an error.

**The import replaces the chart.** All current units are deleted and built again from the file. People who are not in the file stay in Blik as reviewees, but they are no longer in a unit. People in the file are matched by email: an existing reviewee gets the name and department from the file and is set active; a new reviewee is created. A person who was only a reviewer becomes a reviewee. The reviewee limit of your plan applies to each person who becomes a reviewee: when there are not enough places, nothing is imported.

### Who Reviews Whom

When Blik derives the reviewers of a person from the chart:

- **Managers** are the managers of every unit where the person is a member.
- **Direct reports** are the members of every unit where the person is a manager.
- **Peers** are the other members of every unit where the person is a member, and the other managers of every unit where the person is a manager.

The chart fills the first group that is on for each kind: manager, peers and direct reports. Fill the other groups by hand.

The reviewee stays in the self-assessment. When another person fits more than one group, the kind decides which group keeps them: manager, direct reports, peers, then other. Within one kind, the first group in the order keeps them. Within a group the names are sorted alphabetically.

On the page of a reviewee, Blik fills the reviewer list from the chart when the reviewee has no saved list and is in a unit. When the reviewee is in no unit, has no saved list and has no previous review that Blik may use, the lists are empty and the card shows no line about where the list comes from. **Fill from org chart** then leaves the lists empty. Add the reviewers by hand. You can change the lists before you start the review.

---

## Saved Reviewer Lists

Every reviewee can have a saved reviewer list: the people who get an invitation in the next review, and the questionnaire and groups for it. The list uses the organization's groups. The default groups are peers, manager and direct reports. The list is on the page of the reviewee (click the name in **Reviewees**). It holds people of the organization, and email addresses of reviewers who are not in Blik. Each group has one field for both: type a name and pick the person, or type an email address and press Enter. You can paste several addresses at once. A user who may set up the review but not manage the organization types addresses only. A person is in one group only. The kind decides which group keeps them: manager, direct reports, peers, then other. Within one kind, the first group in the order keeps them. Deactivated people drop out of the list.

### Where the list comes from and where it is used

The list is saved when you click **Save reviewers** or **Start review** on the page of the reviewee. On the page, a line under the text of the card says where the list comes from: "From the saved list", "From the org chart" or "From the previous review". When the saved list differs from the org chart, the line says so. Before anything is saved, the page fills the list from the org chart, or else from the previous review of the person. The previous review is a source only for organization admins and users with "Can view all reports and cycles": closing a review removes the reviewers who never opened their form, so the reviewers left on it show who answered. Everyone else gets the org chart or an empty list, and no **Fill from the previous review** button.

Blik uses the saved list in these places:

- **Start review** on the page of the reviewee opens a dialog with the names of the reviewers per group and the email as it goes out. **Send invitation emails immediately after creating cycle** is ticked at first. **Start review** in the dialog creates the cycle from the list.
- **Start review** in the **⋯** menu of a row of the reviewee list and **New Cycle** in the cycle list open a short dialog. It shows the names of the reviewers per group, says where they come from, and shows the email. The link **Change the reviewers** opens the page of the person. The cycle gets its reviewers from the saved list. Without a saved list it takes them from the org chart, and without a place in the org chart it takes the reviewers of the previous review. The button **Create Review Cycle** works when the names are on the screen. For a person with a saved list, the dialog ticks the categories that the list has switched on.
- The **Reviewers** column of the reviewee list (for organization admins) shows how many people a review invites per group. Below the numbers it shows where they come from: "From the saved list", "From the org chart" or "From the previous review". Move the pointer over the numbers (or move to them with the Tab key) to see the names. A person with "No reviewers yet" needs reviewers before a review can start with invitations.
- **Bulk cycle creation** with **Derive from org chart** or **Reuse previous settings per cycle**: a person's saved list is used instead of the chart or the previous cycle. A person whose saved list has no reviewers for the categories of the cycle is skipped. **Reuse previous settings per cycle** is there only for organization admins and users with "Can view all reports and cycles", for the same reason as above.

### The org chart question on the reviewers card

A place in the org chart decides who can read whose reports: a manager can read the reports of the members of the units they manage. So when a user with the permission to manage the organization picks a manager or a direct report on the card, Blik checks the org chart and asks before it changes anything. For a direct report the roles turn around: the reviewee becomes the manager, and the direct report the person who is placed.

- **The chart names no manager for the person.** A checkbox, ticked by default: "Also make Lena Visser the manager of Tom Bakker in the org chart." It says where the person goes and that the manager can then read their reports.
- **The chart names another manager.** Three choices:
  - **Do not change the org chart.** The default. The person gets an invitation in this list only. Who can read the reports stays the same.
  - **Move Tom Bakker to Lena Visser in the org chart.** The person leaves the units of the managers the chart named before. Those managers can no longer read the person's reports. Lena Visser can.
  - **Make Lena Visser a manager of Tom Bakker too.** The person stays where they are and also joins the unit of Lena Visser. Both managers can read the person's reports.
- **The chart already names this manager.** No question.

When the unit the person joins has other managers, the card names them: they can read the person's reports too.

The choices take effect when you save the list or start the review, before the cycle is created. The start dialog lists the changes to the org chart. Peers never change the chart. When the org chart changed after the page was loaded, Blik does not apply the choice: the card shows the question again for the chart as it is now.

The person goes into the unit the manager leads:

- When the manager leads more than one unit: the unit with the name of the person's department, or else the first one.
- When the manager leads no unit: a new unit, named after the manager's department, for example "Product Engineering".
- When the manager has no department: the new unit is named after the manager.
- When that name is taken: the manager's name is added in brackets.

A person with no department gets the name of the unit as their department.

### People who are not in the org chart

The org chart page shows a notice to users who may edit the chart: "N people are not in the org chart". It lists the active people who are a member of no unit and whose reviewer list names exactly one manager. Each row says under which manager and in which unit (an existing one or a new one) the person goes, and which other managers of that unit can read their reports too. Click **Place** to put one person in the chart, or **Place all** for everyone in the notice. When the org chart or a reviewer list changed after the page was loaded, Blik does not place that person and says so. You can move people in the chart afterwards.

### Who sees what on the page of a reviewee

Who sees and changes what on the page is in the [User Guide, "What you see on the page"](USER_GUIDE.md#what-you-see-on-the-page); nobody sees more there than elsewhere in Blik.

Once a report is available, **View latest report** in the header opens the person's newest report. The header also shows the number of reviews. Between the latest figures and the list of reviews, the page shows these results when available:

- **Results over time** shows up to six reviews with the same questionnaire, oldest first, in a line chart and a table of section scores. The solid line is the other reviewers' average without self-assessment; the dashed self-assessment line and its legend appear only when that score is available. Each reviewer group also has a thin line in its own colour with the average of that group per review; a group has no dot for a review that hides it, so the line never gives away a hidden group. The checkboxes of the legend show or hide a line; when the page opens, the average, the self-assessment and every manager group are on, and the other groups are off. The choice is not saved. One review gives a dot for each available score and no line. If reports use different questionnaires, a select switches between them; it starts with the questionnaire of the newest report.
- **Scores per group** shows the newest report for the selected questionnaire. Each group has a row of section scores shaded on a scale from 1 to 5; **All others** excludes self-assessment. A hidden group shows its anonymity message and no numbers. The card names the questionnaire and review date, and **View Report** opens that report.
- **Skill level** and **Agency & Initiative** each show the level, the five stages, a description and the focus for the next stage. A card appears only when the questionnaire measures that level and the newest report contains it. When only one level is measured, its card takes the full width. Stage 5 has no next-stage section.
- **Performance matrix** appears as a line below the cards, with the result's name and description, when the questionnaire measures both levels and the report contains a matrix result.
- **Advice from the questionnaire** is a separate card below the levels. It shows the questionnaire's advice for questions with a low score, only when the report contains advice lines and at least one level card shows.

The lists **Went up most since** and **Went down since**, and the **Change** column, compare sections with the previous comparable review. Blik compares reviews with the same questionnaire only. A change shows only when both reviews have enough answers to keep the reviewers anonymous. When no section has a change, the column is left out. Missing scores show **–**. All scores, changes and hidden-group messages come from the version of the report the reader may see. Selecting another questionnaire does not change the header's **View latest report** link.

The level cards, matrix line and advice also use the reader's version of the newest report, independently of the questionnaire selected in **Results over time**. They never reveal a hidden group's results. Reports from before levels were stored as numbers show no level cards until the report is generated again.

### Deleting a person's data

When the data of a reviewee is deleted or anonymized with the GDPR actions, Blik also deletes their saved reviewer list and removes them from the saved lists of other people, by person and by email address.

---

## Creating Review Cycles

A review cycle is a 360-degree feedback collection period for a reviewee.

### Review for One Person

A review for one person starts on the page of that person.

1. Navigate to **Dashboard → Review Cycles → Create Review Cycle**. The page is called **New cycle**.
2. In the card **One person**, find the person. Blik opens their page. A user who is not an organization admin picks the person from a list and clicks **Go to the person**.
3. Check the reviewers and the questionnaire. See [Saved Reviewer Lists](#saved-reviewer-lists).
4. Click **Start review**. The dialog shows the names per group and the email as it goes out. Tick **Send invitation emails immediately after creating cycle** to send the invitations at once.
5. Click **Start review** in the dialog.

The dialog also has the boxes **Email the reviewee the links to share** and **Email the report when the review closes**. Both start with the settings of your organization and apply to this review only. See [Email the Report When the Review Closes](#email-the-report-when-the-review-closes).

A user who may create a review only for themselves does not see the page **New cycle**. **New cycle** opens their own page.

### Bulk Cycle Creation

Bulk creation makes one review cycle for every active reviewee. No email is sent until you confirm on the next page. It is the card **Several people** on the page **New cycle**.

1. Optionally select departments, to make cycles for their people only
2. Choose the questionnaire and the feedback categories
3. Under **Reviewers per cycle**, choose where the reviewers come from:
   - **Derive from org chart** - Blik fills the first group that is on for each kind from the [org chart](#org-chart): manager, peers and direct reports. It adds the reviewee's own self-assessment. Fill the other groups by hand. This option is available when the chart has at least one unit.
   - **Leave empty** - Blik creates the cycles without reviewers. You assign reviewers per cycle afterwards.
4. Optionally change the boxes **Email the reviewee the links to share** and **Email the report when the review closes**. They apply to all new cycles.
5. Click **Create Cycles (no emails yet)**

In chart mode, Blik skips a reviewee who gets no reviewers from the chart for the selected categories. No cycle is created for them and no cycle credit is used. The success message says how many cycles were created and how many reviewees were skipped.

Blik refuses the whole batch when your plan has fewer cycle credits than active reviewees.

### Sending the Bulk Invitations

After creation, Blik opens the **Send invitations** page. It lists the new cycles. In chart mode it shows the reviewer count per group for each cycle. Check the list. Edit a cycle afterwards if something is not correct.

Click **Send all invitations** to queue the emails, or **Skip — I'll send later** to send per cycle from the cycle pages later. The emails go out within about five minutes; see [How Emails Go Out](#how-emails-go-out).

What is sent depends on where the reviewers came from:

- **Derive from org chart** - Every person gets **one email** with all the forms they have to fill in across all the new cycles, their own self-assessment included. The email lists each form with the name of the person it is about, the relation for that reviewer group, the questionnaire and the estimated minutes, with a **Start the review** button per form. It also links to the [personal overview page](#the-personal-overview-page). No separate self-assessment email and no invitation links email are sent. A person with a single form gets the normal single invitation email instead (for a self-assessment, the self-assessment email).
- **Leave empty** - Every reviewee gets the two usual emails: the self-assessment email and the invitation links email with the category links to share. See [What Happens After Creation](#what-happens-after-creation).

The success message says how many review cycles the invitations cover, and in chart mode how many reviewer invitations go out in how many emails. Nothing has left yet at that point: the emails are in the outbox.

### What Happens After Creation

When you start a review for one person, and in bulk creation with **Leave empty**, the reviewee receives two emails within about five minutes (see [How Emails Go Out](#how-emails-go-out)):
1. **Self-Assessment Email** - Personal link to complete their self-assessment
2. **Invitation Links Email** - One link per reviewer group of the review to share with others

In bulk creation with **Derive from org chart**, these two emails are not sent. Every person gets one bundled email instead. See [Sending the Bulk Invitations](#sending-the-bulk-invitations).

---

## Managing Invitations

### Understanding the Invitation System

**Dynamic Token Creation:**
- You can create a cycle with 0 tokens for any category
- Each invitation link can be shared with multiple people
- Tokens are created automatically when someone clicks the link
- Once a token is claimed, it cannot be reused (prevents duplicate reviews)

### Invitation Links (Recommended Approach)

1. Navigate to **Dashboard → Review Cycles → [Cycle Name]**
2. In the card **Manage this review**, under **Links to share**, copy the relevant links with **Copy Link**. There is one row per group of the review. The default groups are:
   - **Self Assessment** - For the reviewee
   - **Peer Review** - Share with colleagues
   - **Manager Review** - Share with manager(s)
   - **Direct Report Review** - Share with team members
3. Share links via email, Slack, or other channels

The reviewee gets the links by email when the review starts, if **Email the reviewee the links to share** was on. **Resend the links to the reviewee** (or **Send the links to the reviewee**, when no email went out) sends them from the same part.

**How it works:**
- First person clicks link → Gets Token 1
- Second person clicks link → Gets Token 2 (or creates new token if none available)
- Each person's token is saved in their browser (localStorage) so they can return later

### Email-Based Invitations (Optional)

For more control over who receives invitations:

1. Click **Manage Invitations** under **Invitations** in the card **Manage this review** on the cycle page
2. Enter email addresses for each category (comma or newline separated)
3. Click **Assign Emails to Tokens**
4. Emails are randomly shuffled and assigned to tokens (maintains anonymity)
5. Click **Send Pending Invitations** to queue the emails to the reviewers

On the cycle page, **Send All Pending Invites** under **Invitations** queues the invitation emails of all reviewers who have an address and no invitation yet. For admins and HR, the line above it says how many invitations are sent and how many are not sent yet.

### How Emails Go Out

Every **Send** button for invitations and reminders puts the emails in an outbox. A background job empties the outbox every five minutes, so an email goes out within about five minutes of the click. The page says so in its success message. This keeps a slow mail server from stalling the page, and a mail problem from losing emails: an email that could not be sent stays in the outbox and is tried again.

The job sends **one email per address**. A person who has several forms to fill in gets one email that lists all of them (the bundled email with the [personal overview](#the-personal-overview-page) link); a person with one form gets the normal invitation. A reviewee who also reviews colleagues gets their own self-assessment in the same email. The same goes for reminders: one reminder per person, listing their open forms.

The **Invitation Status** column on the cycle page shows where each email is:

- **Ready to send** - The reviewer has an address, nothing has been queued yet.
- **Queued** - In the outbox, goes out within about five minutes. The row has no **Send** button while the email is on its way.
- **Sent (date)** - The mail server accepted the email.
- **Failed** - The last attempt failed. The row shows the mail server's answer, for example an authentication error or a refused connection. Blik tries again every five minutes, up to five attempts. After that the row says it has given up; fix the [Email (SMTP) Settings](#email-smtp-settings), then click **Send Invite** on the row to queue it again. The cycles list marks a cycle that has a failed email with **Email failed**.

Reminders show the same states under **Response Status** ("Reminder queued", "Reminder failed: ..."). The reviewee's links-to-share email shows its state in the **Links to share** part of the card **Manage this review**.

If an email stays **Queued** for much longer than five minutes, the background job is not running. Ask your operator to check that the `send_queued_invitations` cron job is installed (see the deployment guide).

Two emails still go out at once, because they are single emails that you trigger by hand and want a result for: **Resend the links to the reviewee** on the cycle page, and the new-link button on an expired personal overview page.

### The Personal Overview Page

Every bundled invitation email links to a personal overview page. The page lists the forms the address was asked to fill in, in two groups: **About you** (the person's own self-assessments) and **About others**. It shows how many forms are done, about how many minutes the open forms take, and a **Start**, **Continue**, **Done** or **Closed** state per form. The link is a signed URL that carries the email address and the organization; Blik stores nothing for it. The link works for 30 days. After that, the page offers a button that sends a new link to the same address. Anyone with the link sees only which forms that address was asked to fill in, never answers or results.

### Sending Reminders

1. Navigate to the cycle detail page
2. Click **Remind All Pending Reviewers** under **Reminders** in the card **Manage this review**, or **Send Reminder** on one row of the table **Reviewers**. For admins and HR, the line above the button says how many invited reviewers did not answer yet. When nobody is left, it says so and the button is gone.
3. The reminders go in the outbox and go out within about five minutes, one email per reviewer. A reviewer with several open forms, across your cycles, gets one reminder that lists them all.

A reminder goes only to reviewers whose invitation was sent and who have not completed their form. A form that is completed before the reminder goes out is left out of it.

---

## Closing Cycles & Generating Reports

### When to Close a Cycle

Close a cycle when:
- All expected reviews are completed
- You want to generate a report with partial responses
- The review period has ended

### Closing Process

1. Navigate to **Dashboard → Review Cycles → [Cycle Name]**
2. Under **When this review closes** in the card **Manage this review**, check the box **Email the report to [name]** (admins and HR only), then click **Close Cycle & Generate Report**
3. System validates at least one review is completed
4. Cycle is marked as completed (no further reviews can be submitted)
5. Report is automatically generated and the report PDF is stored
6. When the report email is on for this cycle, the reviewee receives an email with a secure report link; the PDF is attached when **Attach the report as a PDF to the email** is on. When it is off, nobody gets an email. Use **Send Report to [name]** on the page of the closed cycle to send the report later.

The page also says when the review closes by itself: a cycle whose reviewer places all have an email address closes after the last answer. A place for the shared link keeps it open.

### Email the Report When the Review Closes

The box says if the reviewee gets the report by email when the review closes. It is in three places, and only admins and HR (users with **Can view all reports and cycles**) choose:

1. **Email the report when the review closes** in the dialog **Start review**, in the reviewer form on the page of the person, and on the page **New cycle** for bulk creation. It starts with **Automatically send report email when generated** in the settings.
2. **Email the report to [name]** in the card **Current review** on the page of the person.
3. **Email the report to [name]** in the card **Manage this review** on the cycle page.

The boxes in the second and third place save when you click them. The choice is for this review only. You can change it until the review closes. A cycle that was never given a choice follows the setting of the organization at the moment it closes. Other users see one sentence that says if the reviewee gets the report by email.

You can close a cycle before the reviewee submits the self-assessment. The report then shows the results from the others without the self-assessment parts. See [Reports Without a Self-Assessment](REPORT_GUIDE.md#reports-without-a-self-assessment).

### Report PDFs

A cycle completes by itself when the last reviewer submits. The cron job `finalize_reports` runs every 5 minutes and finalises each completed cycle: it generates the report, stores the report PDF, and sends the report-ready email when the report email is on for that cycle (the choice of the cycle, or the setting **Automatically send report email when generated** when the cycle has no choice). When **Attach the report as a PDF to the email** is on, the email carries the PDF. When the PDF build fails, the job tries again on its next runs. After three failed attempts it sends the email without the PDF. **Close Cycle & Generate Report**, **Generate Report** and **Regenerate Report** on the cycle page do the same at once. They send the email at once when the report email is on for this cycle.

On the report page, **Download PDF** downloads the stored PDF. When no valid PDF is stored, the page shows **Regenerate PDF** instead. It builds a new PDF and downloads it. The reviewee's report page has the same buttons. The stored PDF is in the reviewee's language. An admin who views the report in another language gets a fresh render in that language.

A stored PDF is deleted after the retention period (**Report PDF Retention (days)**, default 30). The report itself stays. The cron job deletes expired PDFs on each run.

### Manual Report Generation

If you need to regenerate a report:

1. Click **Regenerate Report** (or **Generate Report**, when no report exists yet) under **When this review closes** on the cycle detail page
2. Report is rebuilt with current responses
3. When the report email is on for this cycle, a new notification email is sent to the reviewee. The page of a running cycle says so under the buttons: **With the email on, [name] gets the report now.**

### Viewing Reports

**Staff View:**
- Click **View Report (Staff)** - Shows all responses including raw data

**Reviewee View:**
- Click **View Report (Reviewee)** - Reviewee's personalized report with insights
- Share this link with the reviewee (or they'll receive it via email)

---

## Questionnaire Management

### Default Questionnaire

The system includes a Dreyfus-model based questionnaire covering:
- Technical Expertise & Problem Solving
- Leadership & Initiative
- Collaboration & Communication
- Adaptability & Learning

### Viewing Questionnaires

1. Navigate to **Dashboard → Questionnaires**
2. Click **Preview** to see questions and structure
3. Shows sections, questions, and rating scales

### Custom Questionnaires

Custom questionnaires must be created via Django Admin:

1. Navigate to `/admin/questionnaires/questionnaire/`
2. Click **Add Questionnaire**
3. Create sections and add questions
4. Configure question types:
   - **Rating** - 1-5 scale with optional labels
   - **Text** - Open-ended feedback
   - **Multiple Choice** - Predefined options

---

## Best Practices

### Token Planning

- **Start with 0 tokens** - Let the invitation link dynamically create tokens as needed
- **Self-assessment**: Always create at least 1 token upfront
- **Reviewer groups**: Set the count if known, or use dynamic creation. The default groups are peers, manager and direct reports. Your organization can use its own groups.

### Email Notifications

- **Test SMTP settings** before launching cycles (use setup wizard's test data)
- **Check spam folders** if reviewees report missing emails
- **Use clear from_email** (e.g., `feedback@company.com` not `noreply@localhost`)

### Anonymity & Privacy

- **Never check individual token responses** unless investigating issues
- **Set appropriate minimum response threshold** in settings
- **Remind reviewers** their individual responses are not shown to the reviewee, except when their group behaves as manager. Blik tells reviewers in such a group that the report shows their answers as the answers of the group. This also applies when the reviewer is the only person in it.
- **Self-assessments are always visible** in the report (clearly labeled)

### Timing

- **Allow 1-2 weeks** for review completion
- **Send reminder emails** after 3-5 days
- **Close cycles promptly** after deadline to generate reports
- **Bulk creation** is efficient for organization-wide review periods

### Communication

- **Explain the process** to reviewees before launching cycles
- **Provide context** on how feedback will be used
- **Set expectations** on report delivery timing
- **Follow up** with 1-on-1 discussions after report delivery

---

## Troubleshooting

### Emails Not Sending

1. Check **Settings → Email (SMTP) Settings**
2. Verify SMTP credentials are correct
3. Test with a single cycle first
4. Check email server logs or use Mailpit for development testing

### Missing Invitation Links

- The part **Links to share** only appears for cycles with invitation tokens
- If missing, the cycle was created before the secure invitation system
- Create a new cycle or regenerate invitation tokens via Django Admin

### Report Generation Fails

- Ensure at least one review is completed
- Check that responses have proper data format (`{'value': ...}`)
- View error message in the admin dashboard
- Check application logs for detailed error trace

### Token Reuse Issues

- Tokens are claimed when first accessed
- If someone loses their link, they can find it in browser localStorage
- If localStorage is cleared, they'll get a new token (intended behavior)
- For critical situations, use email-based invitations to track specific reviewers

---

## Security Notes

### URL Security

All invitation and report URLs use secure UUIDs (not enumerable IDs):
- Report URLs: `/my-report/<uuid>/`
- Invitation URLs: `/feedback/invite/<uuid>/`
- Token URLs: `/feedback/<uuid>/`

These cannot be guessed or enumerated, protecting privacy and preventing unauthorized access.

### Access Control

- The dashboard requires a login; what a user sees there depends on their role and permissions
- The Django admin (`/admin/`) is for the operator of the installation only. Organization admins have no access
- Reviewee reports are accessible via secure token (no login required)
- Feedback forms are accessible via token (anonymous, no login)

### Data Privacy

- Individual reviewer responses are anonymous to the reviewee
- Aggregated data only shown when minimum response threshold is met
- Self-assessments are clearly labeled in reports
