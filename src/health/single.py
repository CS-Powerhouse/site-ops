"""Run one named check against one named site.

WHY THIS EXISTS. Site Ops is the deploy tool's QA partner, and the arrangement
only works if the deploy tool can *ask* for a check against a target it names
instead of keeping its own copy of the check. That is the piece that lets a deploy gate stop carrying an implementation of its own:
`deploy-site.sh` calls this in place of the script it used to run, and the check
itself exists once, here, where the standing sweep also runs it.

WHY A COMMAND AND NOT AN HTTP CALL. `POST /api/sites/<name>/health` already runs
every check against a named site, and the deploy tool cannot use it: it is behind
`require_api_key`, and copying this app's token into another repository is
forbidden outright by `PREFERENCES.md`. The same reasoning settled deploy
connectivity -- the caller shells out, and the credentials
never leave this app.

WHY NOT JUST RUN EVERYTHING. A deploy gate wants a verdict on one question,
now, and `run_all_checks` takes about forty seconds and opens a headless browser
to answer twenty. A gate that slow gets removed, and a gate that answers
twenty questions cannot be read as a verdict on one.

THE CHECKS ARE NOT REIMPLEMENTED HERE. Each name below resolves to the very
object `HealthCheckManager` builds for the sweep, so a check invoked by name and
the same check inside a full run are the same code with the same configuration.
Two implementations of one check is the thing this whole effort exists to
remove; adding one here would be an unusually direct way to fail at it.

EXIT STATUS IS THE CONTRACT, because a deploy branches on it:

    0  pass, or a check that does not apply to this site -- except the form
       check on a site whose repository declares a relay form, where "none to
       test" is exit 2
    1  fail -- the check has a verdict and it is bad
    2  could not run, and the reason is on stderr

Two rather than one for "could not run" is the whole point. A check skipped
because there was no connection, no configuration or no manifest must not read
as a check that passed, and it must not read as a failure of the site either --
either would send somebody to investigate the wrong thing.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.config.edition import Edition
from src.health.declared_relay_form import DeclaredRelayForm
from src.health.forms_manifest import PREVIEW_SLOT
from src.config.estate_hook import EstateHook

PASS = 0
FAIL = 1
COULD_NOT_RUN = 2

#: A verdict of "this question does not apply here" -- a static site has no
#: WordPress, a site with no contact form has no relay. Those are answers, not
#: gaps, and a deploy should not stop for them.
NOT_APPLICABLE_STATUSES = ("not_applicable", "not-applicable")

#: Statuses that mean the check could not reach a verdict.
UNRESOLVED_STATUSES = ("skipped", "unavailable")

#: Statuses that mean it did, and the answer is bad.
FAILING_STATUSES = ("fail", "critical", "degraded")

#: Statuses that mean it did, and the answer is acceptable. "notice" is
#: advisory by design -- a finding worth reading that never stops a deploy.
#: Anything outside these four lists is not a verdict: headers and delivery
#: answer "error" when they raise, which used to fall through to exit 0 and
#: tell a deploy that a check which crashed had passed.
PASSING_STATUSES = ("pass", "notice")
#: The names only the estate edition offers: the site-fact checks the public
#: edition's sweep leaves out (site_facts.py, sweep_edition.py), plus the
#: deploy tool's deploy-stage checks that need its preview slot, checkout and php-core mail.
ESTATE_ONLY_CHECKS: frozenset[str] = frozenset({
    "ads-txt", "adsense-status", "adsense-fill", "release-download", "downloads", "dependency-audit", "portal", "guarded-booking",
    "submit-forms", "smtp-login", "mail-record", "purchase", "preview-vs-live", "payments", "questionnaire",
})


def _offered(manager, edition: Edition | None = None) -> dict[str, Callable[[], dict[str, Any]]]:
    """`_checks`, less the estate-only names in an edition without the estate."""
    edition = edition or Edition.from_environment()
    return {name: run for name, run in _checks(manager).items()
            if edition.has_estate or name not in ESTATE_ONLY_CHECKS}


def _checks(manager) -> dict[str, Callable[[], dict[str, Any]]]:
    """Name -> the manager's own check object, called the way the sweep calls it.

    Names are the ones a caller would reach for rather than the attribute
    spellings, and each is stable: a deploy script and a runbook both name them,
    so renaming one is a breaking change to another repository.
    """
    return {
        # The contact-form relay: one submission that must be accepted and
        # recorded, one honeypot submission that must be silently thrown away.
        # `force` because a deploy asking for this wants an answer now rather
        # than the interval gate's "not due yet".
        "form": lambda: _form(manager),
        # Each checkout points where it should: preview at PayPal sandbox, live
        # at live PayPal and this site's own merchant app. deploy-site.sh asks
        # this at Stage and before a live deploy.
        "payments": lambda: manager.payment_check.run_full_check(),
        # Each questionnaire on the PREVIEW slot: the page, a draft saved,
        # resumed and forgotten, a sample Blueprint, a forged link refused.
        # deploy-site.sh asks this at Stage.
        "questionnaire": lambda: _questionnaire(manager),
        # A Blueprint bought on the PREVIEW slot in PayPal's sandbox: draft,
        # freeze, order, test card, capture, open twice, refund. deploy-site.sh
        # asks this at Stage (since 09/29/2026).
        "purchase": lambda: _purchase(manager),
        # What a visitor would notice if the staged build went live: every
        # sitemap page, preview slot against live. deploy-site.sh asks this
        # between Stage and the swap. Report-only: differences
        # are a notice, exit 0.
        "preview-vs-live": lambda: _preview_vs_live(manager),
        # Is the live site serving what was deployed?
        "deploy-manifest": lambda: manager.deploy_manifest_check.run_full_check(),
        # The box itself: mail leaving, routing unedited, no PHP nobody
        # shipped. Static sites only -- a WordPress site answers "not
        # applicable", which is exit 0 here because it is an answer.
        "server-health": lambda: manager.server_health_check.run_full_check(),
        # Redirects, headers, delivery, DNS, the domain itself, sitemaps.
        "redirects": lambda: manager.redirect_check.run_full_check(force=True),
        "headers": lambda: manager.headers_check.run_full_check(),
        "delivery": lambda: manager.delivery_check.run_full_check(),
        "dns": lambda: manager.dns_check.run_full_check(force=True),
        # SPF, DKIM and DMARC in public DNS -- the verification after `manage.py dns --write`.
        "mail-auth": lambda: manager.mail_auth_check.run_full_check(force=True),
        "domain": lambda: manager.domain_check.run_full_check(),
        "sitemap": lambda: manager.sitemap_check.run_full_check(),
        "links": lambda: manager.link_crawl.run_full_check(),
        # The published installer downloads and matches its recorded SHA-256.
        # `force` because a caller asking wants the download now, not yesterday's.
        # ads.txt on the domain names the registry's publisher; plain HTTP, no ad rendered.
        "ads-txt": lambda: manager.site_facts.ads_txt.run_full_check(force=True),
        # AdSense's own word on an ad site (approved, policy issues, alerts), through
        # Site Ops's login from `manage.py authorize-adsense`.
        "adsense-status": lambda: manager.site_facts.adsense_status.run_full_check(force=True),
        "adsense-fill": lambda: manager.site_facts.adsense_fill.run_full_check(force=True),
        # The generic check over the site's downloads manifest; `force` for the same reason.
        "downloads": lambda: manager.site_facts.downloads.run_full_check(force=True),
        "release-download": lambda: manager.site_facts.release_download.run_full_check(force=True),
        # Known vulnerabilities in the production packages the site's lockfile pins, from npm audit.
        "dependency-audit": lambda: manager.site_facts.dependency_audit.run_full_check(force=True),
        # The portal's routes, sign-in page and discoverability, with no sign-in.
        "portal": lambda: manager.site_facts.portal.run_full_check(),
        # The booking calendar address on no live page in plain text, and the
        # after-form page's guarded button decoding to it.
        "guarded-booking": lambda: manager.site_facts.guarded_booking.run_full_check(),
        # Submit forms' upload store and failed alerts on the host.
        "submit-forms": lambda: manager.site_facts.submit_forms.run_full_check(force=True),
        # data/smtp.php is installed, parses and is complete on every site declaring
        # mailMode 'smtp'; `skipped` (exit 2) when it cannot tell.
        "smtp-login": lambda: manager.site_facts.smtp_login.run_full_check(),
        # The outbound_mail table exists on the host and the reader answers (the outbound mail record each site keeps).
        "mail-record": lambda: EstateHook("src.health.mail_record_check", "run_mail_record_check")(manager.site_name),
    }


def _form(manager, declared: DeclaredRelayForm | None = None) -> dict[str, Any]:
    """An accepted submission first, then the honeypot probe that reads for it.

    The honeypot check proves nothing without an accepted line in the same log
    to anchor on, and the sweep sends that line at most once a day -- so after a
    green deploy it was missing and the live-deploy form gate could never pass
    (09/22/2026). A submission the relay refuses is the relay's failure, so it
    is a `fail` here rather than a check that could not run.

    "Nothing to test" is only an answer when the site's own repository agrees:
    with a `form.config.mjs` there, it means the form went
    untested, and is reported as could-not-run.
    """
    result = _probe_form(manager)
    if result.get("status") not in NOT_APPLICABLE_STATUSES:
        return result
    config_file = (declared or DeclaredRelayForm()).config_file(getattr(manager, "site_config", None) or {})
    if config_file is None:
        return result
    return {"status": "skipped",
            "reason": (f"this site's repository declares a relay form ({config_file.name}), but the check "
                       f"found none to test ({result.get('reason') or 'not applicable'}) -- nothing was tested"),
            "declared_by": str(config_file)}


def _probe_form(manager) -> dict[str, Any]:
    static = getattr(manager, "static_check", None)
    if static is not None:
        submitted = static.submit_contact_forms()
        refused = {name: r for name, r in submitted.items() if r.get("status") == "fail"}
        if refused:
            detail = "; ".join(f"{name}: {r.get('error') or 'refused'}" for name, r in refused.items())
            return {"status": "fail",
                    "reason": f"the relay did not accept Site Ops's own submission -- {detail}",
                    "contact_forms": submitted}
    return manager.form_enforcement.run_full_check(force=True)


def _questionnaire(manager) -> dict[str, Any]:
    """The preview slot's questionnaires; a WordPress site has none to ask."""
    if manager.questionnaire_check is None:
        return {"status": "not_applicable", "reason": "not a static site"}
    return manager.questionnaire_check.run_full_check(slot=PREVIEW_SLOT)


def _purchase(manager) -> dict[str, Any]:
    """A Blueprint bought on the preview slot; a WordPress site sells none."""
    if getattr(manager, "purchase_check", None) is None:
        return {"status": "not_applicable", "reason": "not a static site"}
    return manager.purchase_check.run_full_check()


def _preview_vs_live(manager) -> dict[str, Any]:
    """Built here, not by the manager: a deploy asks this, the sweep never does."""
    from src.execution.read_only import ReadOnlyExecutor
    from src.health.preview_live_check import PreviewLiveComparison

    executor = ReadOnlyExecutor(manager.executor) if manager.executor else None
    return PreviewLiveComparison(manager.site_config, executor).run_full_check()


#: What each check a newcomer can run looks at, in their words, and what it needs beyond the address.
#: `check --help` lists the public edition's checks from this; a name missing here is listed bare.
CHECK_SUMMARIES: dict[str, str] = {
    "headers": "security headers, HTTPS redirects and the canonical host",
    "delivery": "caching, compression and the home page's own references",
    "dns": "the domain's DNS records, and changes since the last look",
    "mail-auth": "SPF, DKIM and DMARC, so nobody can send mail as the domain",
    "domain": "the domain's registration and its expiry",
    "sitemap": "the sitemap and robots.txt",
    "links": "every link on every page, crawled from the home page",
    "server-health": "the server itself, which needs a server login",
    "deploy-manifest": "the files a deploy recorded in data/deploy-manifest.json, which needs a server login",
    "redirects": "the redirects listed in data/redirect-manifest.json, which needs a server login",
    "form": "a contact form through its relay, which needs a form relay on the site",
}


def check_menu(edition: Edition | None = None) -> str:
    """The checks this edition runs, each with what it looks at: `check --help`'s list."""
    return "; ".join(f"{name} ({CHECK_SUMMARIES[name]})" if name in CHECK_SUMMARIES else name
                     for name in available(edition))


def available(edition: Edition | None = None) -> list[str]:
    """Every name `run_one` accepts in `edition` (this process's by default), for a usage message and a test."""
    return sorted(_offered(_NullManager(), edition))


class _NullManager:
    """Enough of a manager to enumerate names without building any check.

    Listing the names must not need a site, a connection or a credential store,
    because the usage message is printed exactly when the caller got the name
    wrong and may have none of those.
    """

    def __getattr__(self, _name):
        return None


def run_one(manager, name: str) -> tuple[int, dict[str, Any], str | None]:
    """Run the named check. Returns (exit_status, result, error)."""
    run = _offered(manager).get(name)
    if run is None:
        return COULD_NOT_RUN, {}, f"no check called {name!r}; try one of: {', '.join(available())}"

    try:
        result = run()
    except Exception as e:
        # A check that raised has no verdict. Reporting that as a failure of the
        # site would point the reader at the site instead of at this.
        return COULD_NOT_RUN, {}, f"the {name} check raised: {e}"

    if not isinstance(result, dict):
        return COULD_NOT_RUN, {}, f"the {name} check returned {type(result).__name__}, not a result"

    status = result.get("status")
    if status in NOT_APPLICABLE_STATUSES:
        return PASS, result, None
    if status in UNRESOLVED_STATUSES:
        return COULD_NOT_RUN, result, result.get("reason") or f"the {name} check could not run"
    if status in FAILING_STATUSES:
        return FAIL, result, None
    if status in PASSING_STATUSES:
        return PASS, result, None
    detail = result.get("error") or result.get("reason")
    return COULD_NOT_RUN, result, (f"the {name} check returned status {status!r}"
                                   + (f": {detail}" if detail else ""))
