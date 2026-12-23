# Changelog

## 0.1.3 - early preview

- **What changed**, a new panel on Site Cards: the problems that appeared in
  the last two days come first, older ones are folded away with their age, and
  each links to the check that found it. The page opens by saying how many
  sites have a problem.
- Health checks no longer load Google's ads, so a check never counts as an ad
  view on a site that shows them.
- A check's report shows the response code, the time it took and the error
  count above its screenshots, and a site's page shows its recent checks above
  its settings.
- When the browser that loads your pages will not start, the report says so in
  one line.
- A check that could not take its pictures no longer makes the dashboard ask for
  them and log an error for each one.
- The DNS library is raised to a version that fixes a known fault: a hostile
  reply could use a lot of memory and processor time.
- Wide tables stack into one column on a phone.
- Each Admin tab has its own address, so Back and a bookmark return to it.
  "Configuration Backups" is now "Backups" and "Admin Notes" is "Notes".
- The connection note after a failed check says only what was measured.
- When a program Site Ops started runs out of time, the programs it started are
  stopped too.
- The design-system page, a catalog for developers, is off unless
  `DESIGN_SYSTEM_PAGE=on` is set in `config/.env`.
- You can go back to 0.1.2 and keep your sites, history and settings. The
  README says how, and how to check a download and back up.

## 0.1.2 - early preview

- Comparing a site's preview copy with its live copy no longer stalls on a
  host that stops answering. A page that does not answer is asked once more,
  each page gets a shorter wait, and after six pages with no answer the
  comparison stops and says it could not compare, instead of running for
  minutes.
- Source comments reworded so they describe only this app.

## 0.1.1 - early preview

- The accessibility check now runs on sites whose security policy allows only
  their own scripts. Before, it was skipped on those sites and said so.
- The dashboard's health address names the app `site-ops`. A Site Ops 0.1.0
  that is still running is recognized as Site Ops, so upgrading does not start
  a second copy beside it.
- The license names the company that owns the app as its copyright holder.

## 0.1.0 - early preview

The first public release. It is an early preview: it works end to end, but
expect rough edges, and please tell us about them (see "Questions and problems"
in the README).

- Checks that a site is up, secure and fast, using only its address: page
  loads, redirects, links, security headers, certificates, DNS and mail
  records, accessibility and page speed.
- A dashboard that shows each site's status and the reason behind it, with a
  guided setup for your first site.
- An installer for Windows and Linux that needs nothing but Python. The same installer is included for
  macOS but has not been tried there yet.
- Optional checks that use a server login (SSH) are included but have had
  less testing than the address-only checks.
- Plain wording throughout: counts agree with their nouns ("1 broken internal
  link", "Sensitive path exposed"), a check's notices name the site the way you
  named it and say what is happening, and the setup's server-login step is
  laid out in short parts with a link that names your site.
- The mail check asks for a DKIM key only from the mail services a site names
  in its settings, instead of assuming one particular host; with none named it
  checks SPF and DMARC and says why DKIM was left out.
- [Getting started](docs/getting-started.md) is now a step-by-step guide, from
  download to your first result, with a screenshot of each step.
- Find your version in the dashboard footer, or run `python manage.py --version`.
- Tested by its developer on Windows 11. Linux was checked in a container;
  macOS is untested. It is a free utility, provided as is, with no warranty.
- What it needs to install and run (Python 3.12 or newer, internet access for
  `pip` and the browser download, about 500 MB of disk, the packages in
  `requirements.txt`) is listed in the README under "What it needs".
- Finding Site Ops on this computer ignores a web proxy set in your environment
  or Windows settings, so a proxy no longer makes a running dashboard look
  stopped.
