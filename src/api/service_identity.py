"""What `/health` says this service is, and which answers still count as it.

The app was `site-manager` until it was renamed Site Ops (MISSION.md, "Formerly
wordpress-site-manager"), and `/health` kept answering the old name (11/29/2026). It now answers `site-ops`. A backend started before the change is
still answering `site-manager`, so a probe made by newer code accepts both:
refusing the old name would read a healthy running backend as someone else's
server and start a second one against its port.
"""

SERVICE_NAME = "site-ops"
LEGACY_SERVICE_NAME = "site-manager"
ACCEPTED_SERVICES = (SERVICE_NAME, LEGACY_SERVICE_NAME)
