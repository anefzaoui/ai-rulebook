<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › Virtualmin and Webmin</sub>

# Virtualmin and Webmin

**Traps of the Virtualmin hosting panel (and the Webmin under it) on Ubuntu with Apache, PHP-FPM and MariaDB: its command line, restores, certificates, firewall profile and mail feature.**

Used by: [Server provisioner](../agents/roles/server-provisioner.md),
[Server-standard keeper](../agents/roles/server-standard-keeper.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Mail administrator](../agents/roles/mail-administrator.md),
[WordPress site maintainer](../agents/roles/wordpress-site-maintainer.md).

| Symptom | Cause | Rule |
|---|---|---|
| A command "succeeded" but nothing changed, and the old rule still matched | An option was rejected and the command printed its usage text instead of acting | Treat printed usage as a failure. Read the generated config back after every change, and keep the pre-change copy to restore from. |
| A command that worked on one server fails on another | Options differ between panel versions, and some need a type flag | Read this version's `--help`, run the command once on one item with full output, and check its effect before a loop. |
| A step looked clean in the log | A filter or wrapper hid the usage text or the error | Run a new command unfiltered first; filter only after you have seen both its success and its failure output. |
| Creating two domains at once left one half made | The two runs collided on the panel's config locks | Create panel domains one at a time. |
| A bulk restore of many domains from one folder left sites without files or mailboxes | The batch restore failed to extract home folders, and reported success | Restore one domain per archive, then compare files, database row counts and per-mailbox message counts with the old server. |
| Restored mailboxes were short of messages | The restore dropped IMAP subfolders | Copy Maildirs with rsync (dry run first) and compare counts per folder, not per mailbox. |
| Something on the old server was missing after the move | It lived outside the panel's backups (a filter, a local resolver, custom jobs) | Inventory every service from its own config, and diff package lists and `/etc` between old and new. |
| Mail from local apps to a domain hosted elsewhere vanished or bounced with "User unknown in virtual alias table" | The domain's mail feature was on, so the server delivered locally | Turn the mail feature off for every domain whose MX is elsewhere, after a backup of its mailbox. |
| The panel's spam setting was off on both servers, yet spam had been filtered before | The real filter was set up outside the panel, so the panel showed nothing to carry | Never infer a stack from the panel's settings; read the mail server's own config. |
| A restored subdomain served its parent's certificate | The restore kept a certificate shared with the parent | Break the shared certificate and issue one per name; read each back with SNI from outside. |
| A Let's Encrypt request failed for names behind a CDN | The panel's DNS check saw the CDN's addresses, or asked for a `www` name with no record | Skip the DNS pre-check, allow a subset, request `www` only where it exists. Set the host name and a contact address before the first request, and confirm renewal is on after. |
| ufw or firewalld disappeared after the install | The installer removes other firewall tools and writes its own nftables profile with named port sets | Set up the firewall after the panel, through its profile; never run a second firewall tool. |
| Lines added to the firewall by hand (Docker bridges) were gone | Saving the firewall in the panel's interface regenerated the file | Keep additions where the panel doesn't rewrite them, and check them after any save from the interface. |
| A redirect made with the panel's command dropped the path | The generated rule sent every URL to the home page | Write the redirect yourself in the port-80 virtual host and test a deep path with a query string. |
| An alias name got no certificate or redirect | The alias command was rejected, and the certificate helper covers only `www` | Add the alias in both virtual hosts, list every name on the certificate, and extend the HTTPS rule to it. |
| WP-CLI or a check failed with "Permission denied" or a `proc_open` error | It ran as the admin login from a folder the site's user cannot read | Run per-site commands as the site's user (or root), from its home or document root, through one helper. |
| The panel was slow or hung | Stuck panel processes, the oldest months old | Look for stuck panel processes before blaming the network. |
| Commands run through the panel's web shell (SSH closed) seemed to do nothing | The theme wrapped the output, and a module was missing | Check that each command really ran; log out and delete the session cookie after. |
| An old webmail broke after the PHP upgrade | It did not support the newest PHP | Keep one older PHP version installed and set it per site. |
| WordPress updates failed on a fresh server | The minimal install lacked PHP extensions (zip, intl, imagick, bcmath) | Install the extensions updates need as part of the server base, in every PHP version. |
