# CS Powerhouse Site Ops

> **Early preview: a free utility, provided as is, with no warranty** (see [LICENSE](LICENSE)). Its developer
> tested it on Windows 11. Linux was checked in a container, and macOS is untested: if you run it on a Mac,
> please say how it went, working or not. Problems and questions go to this project's GitHub Issues.

A health dashboard for a handful of websites, run from your own machine. Point
it at your sites and it tells you what a visitor would hit before a visitor
does: a page that fails to load, a certificate about to expire, a broken link,
a missing security header, an accessibility failure, a domain about to lapse.

Screenshots and the download are on [its home page](https://tools.belchamber.us/cs-powerhouse-site-ops/).

![Site Cards with five sites, worst first: one critical, one degraded, one notice and two healthy, each with its reason and readings](docs/dashboard.png)

It only looks: it visits your sites the way a browser would and reads what they send back, and it changes none of them.

It is for someone who looks after a few small websites -- their own, or a
handful of clients' -- and wants to hear about a fault from a check rather than
from a customer, without paying for a monitoring service or handing one their
sites. It looks after static sites: anything served as files, however it was
built.

CS Powerhouse is a family of small tools for people who run their own websites; Site Ops is one of them, and it works entirely on its own: it needs no other CS Powerhouse tool, and no other program, account or hosted service.
What it contacts is what it checks: your sites, the links on them, public DNS
and domain-registration records, and Google's PageSpeed service if you turn
that on. One exception: when a check fails, it opens a connection to two public
DNS resolvers (1.1.1.1 and 8.8.8.8, port 443, nothing sent) to tell a site that is
down from an internet connection that is down at your end.
`NETWORK_PROBE_TARGETS=<host:port>,<host:port>` in `config/.env` names others,
and `NETWORK_PROBE_TARGETS=off` turns this off (then a fault at your end is
reported as the sites').

Free, under the MIT license (`LICENSE`); the packages it runs on, and their
licenses, are listed in `THIRD_PARTY_NOTICES.md` (the two typefaces the dashboard serves itself are under the SIL Open Font License; their text is in `static/FONT_LICENSES.txt`).

Version 0.1.3 works end to end, but expect rough edges; what changed is in `CHANGELOG.md`.

## What it looks like

<p>
<img src="docs/checked.png" alt="The setup walkthrough's first check: the verdict Healthy, what it means, and what to do next" width="49%">
<img src="docs/site.png" alt="One site's page: a broken link reported at the top, the latest desktop and mobile screenshots, and its recent checks" width="49%">
</p>

The dark theme, one click away in the header:

![Site Cards in the dark theme](docs/dashboard-dark.png)

[Getting started](docs/getting-started.md) walks through every step from download to the first result, with a screenshot of each.
The sites shown are made up, served on the developer's own machine; the checks on them are real.

## What it checks

With nothing but your site's address:

- **The page itself:** status and response time; a real browser load at
  desktop, tablet and mobile sizes, with screenshots compared run to run;
  console errors, broken images and failed scripts, styles and fonts; mixed
  content; WCAG 2.1 A and AA accessibility failures.
- **Security and routing:** HTTPS, and whether plain HTTP redirects to it; the
  certificate's expiry; security headers; exposed paths such as `/.git/`;
  pages that answer "200" when they should answer "not found".
- **What search engines read:** sitemap, `robots.txt`, structured data,
  canonical and social metadata.
- **Every link,** internal and external, crawled from the home page.
- **The domain:** registration expiry (for names ending in .com, .net, .org,
  .us, .io or .dev; any other ending shows a notice, "not checked", never an all-clear), DNS records and changes to them, and
  mail authentication (SPF, DKIM, DMARC), so nobody can send mail as you.
- **A privacy policy,** linked from the home page.
- **Page speed (optional):** Google's Core Web Vitals, if you give it a free
  PageSpeed Insights key.

With a server login (SSH), it also checks what is on the server itself: the
files a deploy put there, and the server's own logs. The login is optional,
and ["The server login (SSH)"](#the-server-login-ssh) below says exactly what it
lets Site Ops do and what you give up without it.

## Install

Download this folder (the release zip, or `git clone`) and run the installer.
It needs nothing installed beforehand except Python 3.12 or newer, and it
offers to install that for you. To check the zip arrived intact, compare the
SHA-256 on its release page with what this prints (on Linux, `sha256sum`; on
macOS, `shasum -a 256`):

```
certutil -hashfile site-ops-<version>.zip SHA256
```

- **Windows:** double-click **Install CS Powerhouse Site Ops.cmd**.
- **Linux, and macOS (untested):** in a terminal, `sh install.sh` from this folder.

It asks before it changes anything, then, in a few minutes: finds Python (on
Windows it offers to install it with `winget`, or opens python.org if you
decline), makes its own private Python environment, installs what Site Ops
needs and the headless browser its page checks use, creates your settings and
access token, adds Start menu entries (Start, Stop and Uninstall; on Linux,
an application entry), starts Site Ops and opens the dashboard in your browser
**already signed in**: you never copy a token. The dashboard is already built;
you do not need Node.js.

The first time it opens with no sites, it walks you through adding your first
one and reading its first result. **Help** in the header opens that walkthrough
again.

Where it goes: `%LOCALAPPDATA%\CS Powerhouse Site Ops` on Windows,
`~/Library/Application Support/CS Powerhouse Site Ops` on macOS and
`~/.local/share/site-ops` on Linux; `--install-dir <folder>`
puts it elsewhere. Your sites, history and settings live in that folder's
`config/`, `logs/`, `screenshots/` and `backups/`; the installer never
overwrites them.

Open it later from the Start menu entry (or the `Start CS Powerhouse Site Ops`
file in the install folder). Close it with **Stop CS Powerhouse Site Ops**.

**On Linux** the browser needs system libraries; the installer asks before
it runs the step that installs them, which asks for your administrator
password.

### What it needs

| Need | Detail |
|---|---|
| Python 3.12 or newer | The only thing to have beforehand. On Windows the installer offers `winget` (then python.org if you decline or have no `winget`). On macOS it offers Homebrew. On Linux it only tells you the command; Debian and Ubuntu also need the `python3-venv` package. |
| Internet while installing | `pip` downloads the packages below from PyPI, and Playwright downloads its headless browser from Playwright's own download servers. Nothing else is fetched. |
| Free disk space | Allow about 500 MB: the browser alone is about 280 MB, and the packages and screenshots add to that. |
| A free local port | 8710 by default; the installer picks the next free one, and `--port` sets it. |
| Linux only | System libraries for the browser. The installer asks first, then runs `sudo`. |
| Windows only | Windows PowerShell, which Windows includes: the double-click installer runs it for its own script only. Nothing here needs administrator rights, except that `winget` may ask for approval if it cannot install Python for your account alone. |
| Not needed | Node.js, git, Docker, a database, an account anywhere, or any other program. |

The packages it installs (`requirements.txt`; their licenses are in `THIRD_PARTY_NOTICES.md`):
Flask, Werkzeug and Waitress (the dashboard's server); pydantic, PyYAML,
python-dotenv, SQLAlchemy and filelock (settings and stored data); requests and
urllib3 (visiting sites); dnspython (DNS checks); paramiko and cryptography
(the optional server login and encrypted password store); Pillow (comparing
screenshots); and Playwright, pinned to the version the checks were tested with
(1.64.1). Each of the others is at least the version the checks were tested
with and below its next major release (cryptography has only the lower bound),
so an install gets their fixes but never an untested major release. If a new
release of one ever breaks Site Ops, please open an issue.

### Install by hand

This is what the installer does, for anyone who would rather type it. You need Python 3.12 or newer.

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium-headless-shell
python manage.py init
python manage.py runserver --no-debug
```

The `activate` line is for the Windows Command Prompt; in PowerShell it is
`venv\Scripts\Activate.ps1`, and on macOS, Linux or Git Bash
`source venv/bin/activate`. `init` creates `config/.env` with a new
encryption key and the dashboard's access token, an empty site list, and an
encrypted file for any passwords you store later. Then open
http://127.0.0.1:8710 and paste the token that `python manage.py dashboard-token`
prints.

The headless browser install is what the page checks use. If it is missing, a
check still measures whether the page answers and how fast, but the browser
load, screenshots, console errors, broken images and failed files, and the
accessibility audit are not looked at, and the site reads **degraded** with
"Health probe incomplete -- Headless browser unavailable". Run that line again
and restart the dashboard to clear it.

## Add your sites

Run `python manage.py add-site`, or add it in the dashboard as
[Getting started](docs/getting-started.md) shows. It asks for an identifier (a short name in
lowercase letters and hyphens, such as `my-site`) and the site's address,
which is all a site needs; a server login is optional and adds the checks that
read the server itself. It asks, in order: the identifier, a display name,
the address (it asks again if the address does not start with `https://`), the
domain (Enter accepts the one it read from the address) and the SSH host (Enter
for none). A wrong answer to the SSH port is asked again, not fatal. Running it again for an identifier you
already have asks before it overwrites; pressing Enter at the SSH host then keeps
the stored server login and folder. Once the dashboard is running, **Manage Sites > Add
Site Manually** asks the same questions.

`python manage.py list-sites` shows what it holds. The sites are kept in
`config/sites.yaml`, and `config/sites.yaml.example` shows the five lines one
static site needs if you would rather write the file yourself.

## Run it

Open the dashboard from the Start menu entry the installer made. To check
every site once from a terminal and print the results (exit 1 if any site
needs attention), run this in the install folder:

```
python manage.py health-check
```

**[Getting started](docs/getting-started.md)** walks through your first ten
minutes in the dashboard: adding a site, its first check, and how to read what
it found.

The schedule runs only while the dashboard does: the first round of checks
starts five minutes after you first open it, then every six hours
(`HEALTH_SWEEP_INTERVAL_HOURS=<hours>` in `config/.env` changes that). Close it
and nothing is checked; open it again and the next round runs when it is due,
never sooner than five minutes after opening. To check without leaving it open,
have your system's scheduler run `python manage.py health-check` instead.

It serves only this machine (`127.0.0.1`); nothing else on your network can
reach it.

## Optional

Each of these asks for its password or key once, at a hidden prompt (nothing
shows as you type or paste; in a Windows console, right-click pastes), checks
it straight away, and stores it encrypted. Run the same line with `--check` at
any time to see whether it is stored and still works; it never prints it.

- **Email alerts** when a site goes down or recovers:
  `python manage.py set-alert-email` stores the SMTP login to send them
  through, after signing in to your mail server with it.
- **Page speed:** `python manage.py set-vendor-key pagespeed` stores a free
  PageSpeed Insights key once Google has accepted it.
- **One check at a time:** `python manage.py check --site my-site --check headers`
  prints what that check found; `--json` gives its whole answer. Some checks in
  `python manage.py check --help` need a server login and say so when run
  without one.

## The server login (SSH)

**Optional, and off by default.** Every check in "What it checks" except the
two server groups below needs only your site's address. Give Site Ops a server
login only if you want the checks that look at the server itself.

**What Site Ops does with it.** It opens an SSH connection, the same kind you
open from a terminal, and runs a short fixed list of look-only commands:
`tail -n`, `wc -l`, `ls -la`, `df -h`, `find` (without `-delete`, `-exec` or
any other flag that acts), `mailq`, `php -v` and `php -m`. The checks reach the
server through a wrapper that refuses any other command, and any command that
could chain a second one or write to a file. It does not edit, upload,
install or delete anything on your server. If you also enter a database
login, one more check runs a single `mysqladmin ping`; leave the database
fields empty and it does not run.

**What you give up if you decline.**

| Without a server login | You lose |
|---|---|
| Server health | Whether mail is piling up in the server's queue, whether the `.htaccess` is the one a deploy installed, executable `.php` files no deploy put there, and whether the private `data/` folder is protected |
| Server logs | Errors and 404s in the site's own logs, crawler traffic, and the disk space check |
| Deploy records | The `deploy-manifest` and `redirects` checks (they read files a deploy left on the server) |
| Contact form relay | Reading the relay's own log to see its spam defenses still fire |
| Database | The `mysqladmin ping` above |

Everything else keeps working. A site's server health card says it is not
available until you add a login and the folder the site is served from, rather
than showing a pass, and `check --help` marks each server check "needs a server
login".

**Ways to give it access.** In **Manage Sites > Add Site** (or `add-site`),
under Server Login:

- **A password**, typed at a hidden prompt.
- **A private key**, as a path to the key file or pasted in; if the key has a
  passphrase, the passphrase goes in the password field.
- **Your ssh-agent or default keys.** Site Ops also lets its SSH library try an
  ssh-agent and the usual key files in `~/.ssh` when you have named none, so
  a login that already works for you from a terminal may work with just the
  host and user.
- **A shared login profile**, saved once and used by several sites on one
  server. **Manage SSH Credentials** in the form edits them; hosts you already
  name in `~/.ssh/config` are offered there.
- **Try it first:** **Test connection** in the form (or
  `python manage.py test-connection`) logs in and runs one harmless command,
  `echo 1`.

The safest way to grant it is a separate login made just for Site Ops, with as
little access as your host lets you give (ideally only to the site's own
folder), that you can delete at any time. A key you made only for Site Ops is
better than your own password.

**What is stored, and how the server is recognized.** A password or key you
enter is stored encrypted in `~/.site-ops/credentials.enc`, under the key in
`config/.env`; it is never printed and goes only to the host you stored it for.
The first time Site Ops reaches a server it remembers that server's key in
`~/.site-ops/known_hosts` and trusts it from then on; if a server later
shows a different key, Site Ops refuses to connect, because that can mean
someone is impersonating it. Deleting a site removes its stored login, and
`python installer/site_ops_installer.py uninstall --remove-data` removes
everything stored.

## When something goes wrong

- **Every site reads degraded with "Headless browser unavailable":** the
  browser is missing. Run `python -m playwright install chromium-headless-shell`
  and restart the dashboard. On Linux, add `--with-deps` to also install the
  system libraries it needs (this asks for an administrator password).
- **"Port 8710 is already in use by another program":** something else holds
  the port; Site Ops never stops another program to take it. Stop that program,
  or start on another port with `--port 8720`.
- **The dashboard asks for a token** (when you opened it some other way than
  the Start menu entry): `python manage.py dashboard-token` prints it.
- **The installer says Site Ops is running:** it will not change a folder
  that is in use. Use **Stop CS Powerhouse Site Ops**, then run the installer
  again.
- **One site fails a check you think is wrong:** run that check alone, as under
  "Optional", to see its whole answer.

## Updating and uninstalling

**Update:** download the new release and run its installer again, with Site
Ops closed (it says so if it is not). It replaces the program and keeps your
sites, history, settings and stored passwords, then starts the dashboard.

**Go back to an earlier version:** make a backup first (below), stop Site Ops,
download that version's zip from this repository's Releases page and run its
installer. Your sites, history, settings and stored passwords are kept. Going
from 0.1.3 back to 0.1.2 was tested, and both use the same files. The earliest
version you can go back to is 0.1.2.

**Back up:** in the dashboard, **Admin > Backups > Create Backup** saves your
sites, settings and encrypted passwords. It leaves out `config/.env`, which
holds the key that opens those passwords, so copy that file somewhere safe too.

**Uninstall:** **Uninstall CS Powerhouse Site Ops** in the Start menu (or
`python installer/site_ops_installer.py uninstall` in the install folder). It
removes the program, the Start menu entries and the private Python environment, and **keeps your sites, history and
settings** in the install folder, so installing again picks them up. To remove those too, add
`--remove-data` (this also removes the stored passwords in `~/.site-ops`).

## Known issues

- On a network that blocks the two DNS resolvers used to tell a site that is
  down from a connection that is down (see the top of this guide), the standing
  check of all your sites waits, asking again every 15 minutes for up to six
  hours, and then runs anyway. Name resolvers your network allows with
  `NETWORK_PROBE_TARGETS`, or set it to `off`.

## Questions and problems

Report a problem or ask a question in this repository's GitHub issues. They
are read, but a reply is not promised: this is maintained by one person.
Say which version you run: it is at the bottom of the dashboard, or run
`python manage.py --version`. A security problem goes through the private
route in `SECURITY.md`, not a public issue. Bug reports are welcome; please
open an issue before sending code.

## Where your data lives

Everything stays in this folder and your home folder: the site list and
settings in `config/`, results and screenshots in `logs/` and `screenshots/`,
and stored passwords encrypted in `~/.site-ops/credentials.enc` under
the key in `config/.env`. Keep `config/.env` safe: without it the stored
passwords cannot be read. On macOS and Linux both files are readable by your
user alone. The same folder keeps `known_hosts`, the key each
server showed the first time it was reached: a server that later shows a
different one is refused.
