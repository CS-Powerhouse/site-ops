# axe-core, vendored

`axe.min.js` is axe-core **4.13.0** (Deque Systems, MPL-2.0; `LICENSE`,
`LICENSE-3RD-PARTY.txt`), injected into each checked page by
`src/health/page_audit.py`, `check_accessibility`.

It is a file here rather than a CDN URL for two reasons:

- **The test suite makes no outbound call.** `tests/conftest.py` fails any test
  that reaches off this machine. Playwright fetched the CDN copy on its own
  driver thread, so the attempt landed on whichever test was running at the
  time and accused one that had done nothing.
- **The verdict changes only when this file does.** A site's accessibility
  result should move because the site changed, or because a commit here bumped
  axe -- never because a CDN served something else.

To bump: copy `axe.min.js` and both license files from an `axe-core` npm
package of the new version, update the version above and `AXE_CORE_VERSION` in
`page_audit.py`, and expect some sites' accessibility findings to move in the
same commit.
