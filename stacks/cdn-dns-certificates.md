<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › CDN, DNS and certificates</sub>

# CDN, DNS and certificates

**Traps of a proxying CDN (Cloudflare and similar) in front of an origin, of moving DNS, and of issuing certificates behind a proxy.**

Used by: [Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Server provisioner](../agents/roles/server-provisioner.md),
[Server exposure reviewer](../agents/roles/server-exposure-reviewer.md),
[Mail administrator](../agents/roles/mail-administrator.md),
[WordPress site maintainer](../agents/roles/wordpress-site-maintainer.md).

| Symptom | Cause | Rule |
|---|---|---|
| Redirect loop after the CDN went in | "Flexible" SSL sends plain HTTP to an origin that forces HTTPS | Use "Full" until the origin has certificates, then "Full (strict)". |
| A forced-HTTPS rule looped in some CDN modes | It was keyed on the scheme the origin sees | Key the redirect on the CDN's visitor-scheme header, and leave `/.well-known/` on HTTP for renewals. |
| Home pages went to HTTPS but assets, robots.txt and 404 pages stayed on HTTP | The CMS's canonical redirect was the only redirect | Enforce HTTPS in the web server, and test plain and secure, the bare domain and `www`, a deep path with a query string, a static file and a 404. |
| A new robots.txt or page didn't appear | A cache hit at the edge, or an app cache holding old copies | Request the origin directly, read the cache header, and purge after robots, redirect or noindex changes. |
| `www` returned 500 while the bare domain worked | The `www` record still pointed at the old host | For every host name, confirm which server answers by a header or a marker, and issue its certificate only once it resolves to the new one. |
| Logs and bans saw only CDN addresses | The visitor's address was not restored | Restore it from the CDN's published ranges with a job that validates, tests the config and rolls back; log the restored address. |
| The app saw two client addresses | A duplicate `X-Forwarded-For` | After restoring the address, reset the header to one value, and test what the app sees. |
| Country and location headers could be forged | The origin was reachable without the CDN | Trust the CDN's headers only from its ranges, and strip them from every other peer. |
| A site on a `.dev` name stayed dark | The top-level domain is HSTS-preloaded, so browsers refuse plain HTTP | Issue the certificate before pointing the name. |
| A moved host still reached the old server | A specific record beats the wildcard, and the CDN's zone import had created specific records | After an import, list the specific records for every moved host, and trace the origin with a unique URL in each server's log. |
| Made-up subdomains answered with a page | A wildcard record plus a catch-all site that answered 200 | Unknown host names get a 404 or a blank page; remove a wildcard only after each real subdomain has its own record. |
| Conclusions about routing turned out wrong | They came from the registrar's stale zone, not the delegated one | Look up the delegated nameservers and query those; label your own test traffic so it isn't read as users. |
| DNS had moved before the work started | Someone switched records early | At the start, read where each name resolves (public and authoritative) and where its traffic lands. |
| Records were switched while the new apps were stopped, and visitors got 503 | The CDN applies changes at once, and DNS was not the last step | Make the DNS switch the last step: stop writes, final sync, start the new side and test it with forced resolution, then switch. |
| A probe with a fake Host header got 421 | The TLS name (SNI) did not match the Host | Test an origin with `curl --resolve name:443:address`, not a Host header. |
| A site was reported down | The local resolver had failed, not the site | Recheck from another resolver or network before acting. |
| Mail stopped behind the CDN | Mail records were proxied | Keep mail records DNS-only. |
| A private API would expose its traffic at the edge | A proxy that ends TLS reads every request | Send private traffic end to end (an SSH tunnel, a VPN), with the service on localhost. |
| The CDN's bot panel listed "AI crawlers" that were scanners | Bot labels come from the user agent the client claims | Read bot labels as claims and check what a probe really received. |
| Shipped mobile apps broke after an API rename | They had the host name built in | Read client configs before renaming, and keep the old name as an alias until new builds ship. |
| A restored subdomain served its parent's certificate | The certificate was shared | Issue one certificate per name and check each from outside with SNI. |
| Certificate requests through the proxy failed the panel's DNS check | The names resolve to the CDN | Validate over HTTP through the proxy with the DNS pre-check skipped, then read the served certificate back. |
