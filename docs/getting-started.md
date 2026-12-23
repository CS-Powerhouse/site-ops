# Getting started: from download to your first result

This takes about ten minutes, most of it the installer's downloads.
Windows comes first. Linux and macOS notes are at the end of each step that differs.

## 1. Download and unpack

1. Download the latest release zip from this project's GitHub page.
2. Right-click the zip and choose **Extract All**.
3. Open the folder it made, `site-ops-<version>`.

You need nothing else installed. The installer offers to install Python if it is missing.

## 2. Run the installer

1. Double-click **Install CS Powerhouse Site Ops.cmd**.
2. Windows may show a blue box: **Windows protected your PC**.
   Site Ops is free and is not code-signed, so Windows does not know it yet.
   Click **More info**, then **Run anyway**.
3. A console window opens. It asks before it changes anything.
   - If Python 3.12 or newer is missing, it offers to install it with `winget`.
   - It asks whether to add a desktop shortcut.
4. Wait a few minutes. It downloads the packages Site Ops needs and the headless browser its page checks use.

When it finishes, it starts Site Ops and opens the dashboard in your browser.

It installs to `%LOCALAPPDATA%\CS Powerhouse Site Ops`.
It adds **Start**, **Stop** and **Uninstall CS Powerhouse Site Ops** to the Start menu.

**Linux and macOS:** open a terminal in the folder and run `sh install.sh`.
On Linux it asks before installing the browser's system libraries, which needs your administrator password.
On macOS it offers Homebrew for Python. macOS is untested: please say how it went in an issue.

## 3. The first page opens, already signed in

The dashboard opens at `http://127.0.0.1:8710` (or the next free port).
The installer passes your access token along, so there is nothing to copy or paste.

With no sites yet, it opens a short setup walkthrough.

![The setup walkthrough's first step, saying what Site Ops does and that it changes nothing on your sites](setup-welcome.png)

The steps across the top show where you are.
**Leave setup** skips to the dashboard. **Help** in the header brings the walkthrough back.

If the dashboard ever asks for a token (say you opened it from another browser), run
`python manage.py dashboard-token` in the install folder and paste what it prints.

## 4. Add your first site

1. Click **Add my first site**.
2. Type the address people use to reach your site, such as `https://example.com`.
3. Click **Save this site**.

![Step 2 of the walkthrough with a site's address typed in](add-site.png)

That is all a site needs. Add the rest later from **Manage Sites**, then **Add Site**.

## 5. Run its first check

Click **Run the first check**. It usually takes under a minute.

Site Ops loads the page in a real browser at three screen sizes.
It checks the certificate, redirects, security headers, every link and the domain's records.
It only reads your site. It changes nothing on it.

![Step 3 of the walkthrough: the first check's verdict, Healthy, with what it means and what to do next](checked.png)

The result is one word, what it means, and what to do about it.

## 6. Read the dashboard

After the walkthrough, **Site Cards** lists your sites, worst first.

![Site Cards with five sites: one critical, one degraded, one notice and two healthy, each with its reason and its readings](dashboard.png)

Each row leads with one word, the worst thing found:

| Verdict | What it means |
|---|---|
| HEALTHY | Nothing found. |
| HEALTHY* | Nothing found except what you have accepted, such as a console error you marked as expected. |
| NOTICE | Worth fixing, but no visitor is affected right now. |
| DEGRADED | The site works, but something is wrong for a visitor, such as a broken link or a slow page. |
| CRITICAL | Visitors cannot use the site, or something unsafe is exposed. |
| NOT CHECKED | Not checked yet. |

Under the verdict is the first reason. The four columns beside it are the readings:

- **Traffic:** the page's answer (`HTTP 200`) and how fast it came (`RESP`).
- **Quality:** errors in the browser console (`JS ERR`) and the sitemap.
- **Security:** days until the certificate expires (`SSL`), and whether private paths such as `/.git/` can be read (`EXPOSED`).
- **Network:** missing security headers (`HEADERS`) and HTTP-to-HTTPS routing (`ROUTING`).

Hover over a reading to see what it measured.

## 7. Open a site's page

Click a site's name to open its page.
It shows what was found, the latest screenshots at desktop and phone size, and earlier checks.
Click a check in **Recent Health Checks** for its full report.

![One site's page: a broken link reported at the top, its recent checks, the latest desktop and mobile screenshots, and its settings](site.png)

Fix findings from the top down. Each one says what a visitor would hit.

## 8. Optional: a server login (SSH)

The walkthrough's next step offers a server login. Skip it unless you want the checks that read the server itself.

![The optional server-login step, with what it adds and a Skip for now button](server-login.png)

With a login, Site Ops connects over SSH and only reads: a short fixed list of look-only commands.
It never edits, uploads or deletes anything.
To add one later, open the site in **Manage Sites**, choose **Edit**, and fill in **Server Login**.
The README's "The server login (SSH)" says exactly what it runs and what you lose without it.

The step after that, email alerts, is set up once from a terminal: `python manage.py set-alert-email`.

## 9. Keep it running, and checking

- The first round of checks starts five minutes after you first open Site Ops, then every six hours while it is open.
  If you close it and open it again, the next round runs when it is due.
- **Check** on a row checks that site now. **Check overdue sites** checks every site not checked in three days.
- **Details**, **Full card** and **Compact** change the layout, not the results.
- The bulb in the header switches between light, dark and your system's theme.
- It works on a phone-width window too.

![Site Cards at phone width: each site's verdict, reason and readings stacked in one column](dashboard-phone.png)

![The server-login step of the walkthrough in the dark theme](server-login-dark.png)

## 10. Stop, upgrade, uninstall

- **Stop:** Start menu, **Stop CS Powerhouse Site Ops**. **Start** opens it again.
- **Upgrade:** stop Site Ops, download the new release, and run its installer.
  Your sites, history, settings and stored passwords are kept.
- **Go back to an earlier version:** the same, with that version's zip. The README's "Updating and uninstalling" has the details.
- **Uninstall:** Start menu, **Uninstall CS Powerhouse Site Ops**.
  It keeps your sites and settings, so installing again picks them up.
  To remove those too, run `python installer/site_ops_installer.py uninstall --remove-data` in the install folder.

**Linux and macOS:** the installer adds an application entry on Linux.
Stop, upgrade and uninstall work the same from the install folder:
`python installer/site_ops_installer.py stop` and `python installer/site_ops_installer.py uninstall`.

## The same from the command line

Run these in the install folder.

| Dashboard | Command |
|---|---|
| Add a site | `python manage.py add-site` |
| See your sites | `python manage.py list-sites` |
| Check every site | `python manage.py health-check` |
| Check one site | `python manage.py health-check --site my-site` |
| One check on one site | `python manage.py check --site my-site --check headers` |
| A site's history | `python manage.py health-history --site my-site` |

`health-check` exits 1 when any site needs attention, so a scheduler can act on it.
