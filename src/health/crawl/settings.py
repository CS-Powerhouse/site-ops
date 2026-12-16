"""The link crawl's bounds, intervals and the statuses and hosts it judges by."""

from __future__ import annotations

import re

#: How long a crawl's answer stays good for. The site changes when somebody
#: deploys it, not on a timer.
DEFAULT_INTERVAL_HOURS = 24

#: Bounds. The caps exist so that a site which grows a calendar, a tag index or
#: any other combinatorial URL space cannot turn one health check into an
#: unbounded crawl of itself.
#:
#: Sized by measuring the fleet, twice, because the first guess was wrong in a
#: way that would not have shown. A cap of 40 was set against one site's 39
#: pages; a larger site then hit it and reported a clean crawl of the 75
#: pages it had managed. Crawled uncapped it is **187 pages and 282 references**
#: -- so the "no broken links" answer had covered two fifths of the site. It
#: still finished in 39.8s, because the pages are small and the connection is
#: reused, which is what makes the generous cap affordable (2026-09-07).
#:
#: That is also why hitting a cap is a reported finding rather than a field
#: nobody reads: a truncated crawl saying "no broken links" is worse than no
#: crawl at all, because it reads as coverage.
#:
#: Measured again 10/30/2026, when that site outgrew 250 pages and 800
#: references and the crawl began reporting that it had stopped short: uncapped it
#: is **258 pages and 1,359 references**. Reading the pages took 10 s; checking
#: the references one after another took the other 206 s of a 216 s run. So the
#: references are now checked `TARGET_WORKERS` at a time (the redirect check's
#: pace) and the caps sit at roughly twice what the largest site needs. A site
#: that outgrows these is reported, as before, rather than quietly half-checked.
MAX_PAGES = 600

#: What an AdSense page carries in its markup, so a property that may not run ads
#: can be searched for them on every page the crawl reads without loading one in a
#: browser (which would request an ad). The script and the publisher client id.
ADSENSE_MARKERS = re.compile(r"adsbygoogle\.js|ca-pub-\d{6,}")
MAX_AD_PAGES_LISTED = 20
MAX_TARGETS = 3000

#: References checked at once; `map` keeps their order, so the report reads the same.
TARGET_WORKERS = 4

#: How long a verdict on a link to someone else's site stays good. Those links
#: change on other people's schedules and are the slow, rate-limited part of a
#: crawl (a page's share buttons alone are a dozen hosts); this site's own pages
#: and its estate's are still checked every crawl. 10/30/2026: outbound
#: links need checking "far less often". A new external link is checked at once.
EXTERNAL_INTERVAL_DAYS = 7


#: Schemes and forms that are not fetchable references.
SKIP_PREFIXES = ("mailto:", "tel:", "javascript:", "data:", "sms:", "#")

#: The only external statuses that mean "this link is broken". Everything else
#: an external host can answer with is a statement about the crawler, not about
#: the link. See the module docstring.
EXTERNAL_BROKEN_STATUSES = (404, 410)

#: External hosts that answer a script with 404 for a page that exists, so a 404
#: from them says nothing about the link. The FTC's sites (checked 10/15/2026)
#: return 404 to this crawler, to curl and to a browser-labelled script alike,
#: while the same three pages load in a real browser and through a fetch tool;
#: one site was reported with three "broken" FTC links that were
#: fine. A host belongs here only after that has been shown for a URL that loads
#: in a browser. Matched on the host and any subdomain, and still counted as
#: unverified rather than ignored.
BOT_WALLED_HOSTS = ("ftc.gov",)

USER_AGENT = "site-ops-health-check"

#: What the lock gate answers an unauthenticated visitor with, alongside its
#: login form (the deploy tool's LoginForm.php). A 401 with that form is a page
#: behind a password -- correct behavior, not a broken link.
LOCKED_STATUS = 401
