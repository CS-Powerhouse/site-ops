"""This machine's own internet line, watched continuously and hop by hop.

WHY THIS EXISTS. On 11/22/2026 deploys and live checks timed out against the
DreamHost host, and the cause turned out to be this PC's Wi-Fi: 56% of packets
were lost on the way to its own router, so every destination, GitHub and Google
included, failed in the same minutes. `src/health/network_health.py` already
stops a sweep from blaming the sites when the line is bad, but it looks only
at the moment a sweep starts. This package samples the line every minute,
keeps the samples, and answers "was this machine's line failing at the time,
and at which hop?" for any failed check or deploy step.
"""
