"""Site Ops' page rules applied to page evidence another tool captured.

The test rig loads a branch's pages in its own browser, one that may reach only
the rig, and records each page's status, console, requests and axe run. Which of
those are faults is a site quality rule, and those are Site Ops' (ARCHITECTURE.md,
"Who owns what"), so the test rig hands the evidence here through
`manage.py judge-page-evidence` rather than keeping its own copy of the rules.

This judges; it never fetches, loads or captures anything. What was captured,
how (which browser, which axe-core build) and what the capture itself caused
(a host the rig blocked, a request a reload cut off) are the caller's to say and
to leave out. The rules themselves are `page_rules`, `ConsoleErrorClassifier` and
`page_audit`'s, the same ones the live browser check and the link crawl apply.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

from src.health.http_check import ConsoleErrorClassifier
from src.health.page_audit import AXE_STANDARD_NAME, AXE_STANDARD_TAGS, blocking_violations
from src.health.page_rules import (CONSOLE_ERROR_TYPES, asset_response_fails, own_reference_is_broken,
                                   page_answer_fails)

#: The evidence format this judge reads and the verdict format it writes.
SCHEMA = 1
#: How much of a console message a finding repeats.
DETAIL_TEXT_LENGTH = 120


class EvidenceError(ValueError):
    """The evidence cannot be judged: wrong schema, a missing field, or no pages."""


class Rule(str, Enum):
    """Each kind of fault, as named in a verdict."""

    PAGE_ANSWER = "page-answer"
    CONSOLE_ERROR = "console-error"
    FAILED_ASSET = "failed-asset"
    BROKEN_REFERENCE = "broken-reference"
    ACCESSIBILITY = "accessibility"


def _field(record: Any, name: str, kinds: tuple[type, ...], where: str) -> Any:
    """One field of one evidence record, refused unless it is there and of a kind listed."""
    if not isinstance(record, Mapping):
        raise EvidenceError(f"{where}: each entry must be a JSON object")
    if name not in record or not isinstance(record[name], kinds) or isinstance(record[name], bool):
        raise EvidenceError(f"{where}: '{name}' must be {' or '.join(kind.__name__ for kind in kinds)}")
    return record[name]


def _answer(status: int | None) -> str:
    return "never answered" if status is None else f"answered {status}"


def _status(record: Any, where: str, *, required: bool = True) -> int | None:
    """An HTTP status, or None for no answer; a request that never answered may leave it out."""
    if not required and isinstance(record, Mapping) and "status" not in record:
        return None
    return _field(record, "status", (int, type(None)), where)


@dataclass(frozen=True)
class ConsoleMessage:
    type: str
    text: str
    source: str | None

    @property
    def is_fault(self) -> bool:
        """An error the classifier does not set aside as a headless-browser artifact."""
        if self.type not in CONSOLE_ERROR_TYPES:
            return False
        severity, _reason = ConsoleErrorClassifier.classify({"text": self.text, "location": {"url": self.source or ""}})
        return severity != "ignored"


@dataclass(frozen=True)
class RequestRecord:
    url: str
    type: str | None
    status: int | None

    @property
    def is_fault(self) -> bool:
        return asset_response_fails(self.type, self.status)


@dataclass(frozen=True)
class AxeViolation:
    id: str
    impact: str | None
    help: str
    nodes: int
    tags: tuple[str, ...]

    @property
    def is_in_standard(self) -> bool:
        return any(tag in AXE_STANDARD_TAGS for tag in self.tags)


@dataclass(frozen=True)
class PageRecord:
    page: str
    status: int | None
    console: tuple[ConsoleMessage, ...]
    requests: tuple[RequestRecord, ...]
    axe: tuple[AxeViolation, ...] | None

    @classmethod
    def from_dict(cls, record: Mapping[str, Any]) -> PageRecord:
        page = _field(record, "page", (str,), "a page")
        where = f"page {page}"
        axe = record.get("axe")
        return cls(
            page=page,
            status=_status(record, where),
            console=tuple(ConsoleMessage(_field(m, "type", (str,), where), _field(m, "text", (str,), where), m.get("source"))
                          for m in record.get("console", [])),
            requests=tuple(RequestRecord(_field(r, "url", (str,), where), r.get("type"), _status(r, where, required=False))
                           for r in record.get("requests", [])),
            axe=None if axe is None else tuple(
                AxeViolation(_field(v, "id", (str,), where), v.get("impact"), v.get("help", ""), _field(v, "nodes", (int,), where),
                             tuple(_field(v, "tags", (list,), where))) for v in axe),
        )


@dataclass(frozen=True)
class ReferenceRecord:
    path: str
    status: int | None
    found_on: tuple[str, ...]

    @property
    def is_broken(self) -> bool:
        """A reference on the site's own pages, fetched from the site: no answer, or any 4xx or 5xx."""
        return self.status is None or own_reference_is_broken(self.status)


@dataclass(frozen=True)
class PageEvidence:
    pages: tuple[PageRecord, ...]
    references: tuple[ReferenceRecord, ...]

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> PageEvidence:
        if not isinstance(document, Mapping) or document.get("schema") != SCHEMA:
            raise EvidenceError(f"evidence must be a JSON object with \"schema\": {SCHEMA}")
        pages = tuple(PageRecord.from_dict(page) for page in document.get("pages", []))
        if not pages:
            raise EvidenceError("the evidence names no pages, so there is nothing to judge")
        references = tuple(
            ReferenceRecord(_field(ref, "path", (str,), "a reference"), _status(ref, "a reference"), tuple(ref.get("foundOn", [])))
            for ref in document.get("references", []))
        return cls(pages, references)


@dataclass(frozen=True)
class Finding:
    rule: Rule
    page: str
    subject: str
    """What the fault is in, exactly as the evidence named it: the page, the console text,
    the request's URL, the reference's path or the axe rule id -- so a caller can match it back."""
    detail: str


@dataclass(frozen=True)
class EvidenceVerdict:
    """The faults found, and how much of each kind of evidence was judged to find them."""

    findings: tuple[Finding, ...]
    judged: Mapping[Rule, int]

    @property
    def passed(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "status": "pass" if self.passed else "fail",
            "accessibilityStandard": AXE_STANDARD_NAME,
            "rules": {rule.value: {"judged": count, "faults": sum(f.rule is rule for f in self.findings)}
                      for rule, count in self.judged.items()},
            "findings": [{"rule": f.rule.value, "page": f.page, "subject": f.subject, "detail": f.detail}
                         for f in self.findings],
        }


class PageEvidenceJudge:
    """Applies Site Ops' page rules to captured evidence; holds no state between calls."""

    def judge(self, evidence: PageEvidence) -> EvidenceVerdict:
        pages = evidence.pages
        axe_pages = tuple(page for page in pages if page.axe is not None)
        judged = {
            Rule.PAGE_ANSWER: len(pages),
            Rule.CONSOLE_ERROR: sum(len(page.console) for page in pages),
            Rule.FAILED_ASSET: sum(len(page.requests) for page in pages),
            Rule.BROKEN_REFERENCE: len(evidence.references),
            Rule.ACCESSIBILITY: len(axe_pages),
        }
        findings = (*self._page_answers(pages), *self._console_errors(pages), *self._failed_assets(pages),
                    *self._broken_references(evidence.references), *self._accessibility(axe_pages))
        return EvidenceVerdict(findings, judged)

    @staticmethod
    def _page_answers(pages: tuple[PageRecord, ...]) -> list[Finding]:
        return [Finding(Rule.PAGE_ANSWER, page.page, page.page, f"answered {page.status}")
                for page in pages if page_answer_fails(page.status)]

    @staticmethod
    def _console_errors(pages: tuple[PageRecord, ...]) -> list[Finding]:
        return [Finding(Rule.CONSOLE_ERROR, page.page, message.text,
                        f"console {message.type}: {message.text[:DETAIL_TEXT_LENGTH]}")
                for page in pages for message in page.console if message.is_fault]

    @staticmethod
    def _failed_assets(pages: tuple[PageRecord, ...]) -> list[Finding]:
        return [Finding(Rule.FAILED_ASSET, page.page, request.url, f"{request.type} {request.url} {_answer(request.status)}")
                for page in pages for request in page.requests if request.is_fault]

    @staticmethod
    def _broken_references(references: tuple[ReferenceRecord, ...]) -> list[Finding]:
        return [Finding(Rule.BROKEN_REFERENCE, ", ".join(ref.found_on), ref.path, f"{ref.path} {_answer(ref.status)}")
                for ref in references if ref.is_broken]

    @staticmethod
    def _accessibility(pages: tuple[PageRecord, ...]) -> list[Finding]:
        findings = []
        for page in pages:
            in_standard = [violation for violation in page.axe or () if violation.is_in_standard]
            blocking_ids = {v["id"] for v in blocking_violations([{"id": v.id, "impact": v.impact} for v in in_standard])}
            findings += [Finding(Rule.ACCESSIBILITY, page.page, v.id, f"{v.id} ({v.impact}, {v.nodes} nodes): {v.help}")
                         for v in in_standard if v.id in blocking_ids]
        return findings
