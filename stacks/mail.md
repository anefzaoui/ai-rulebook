<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › Mail</sub>

# Mail

**Traps of a server's own mail (Postfix, Dovecot, a spam filter such as rspamd, webmail): which domains it delivers for, TLS on every name, signing, filtering, and moving mailboxes.**

Used by: [Mail administrator](../agents/roles/mail-administrator.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Server-standard keeper](../agents/roles/server-standard-keeper.md).

| Symptom | Cause | Rule |
|---|---|---|
| Mail from local apps and forms to a domain hosted elsewhere vanished, or bounced with "User unknown in virtual alias table" | The server also hosted that domain's mail, so it delivered locally | For every domain, local mail hosting must match the public MX. Back up the mailbox before you turn local hosting off, and list the domains the owner keeps. |
| Mail broke at a web cutover | MX, SPF, DKIM or DMARC records were changed along with the web records | When mail lives elsewhere, a web cutover changes only the web records. |
| Webmail could not send for weeks after a move, while a quick openssl probe looked fine | The SNI map served the leaf certificate without its chain, and the probe didn't verify | Run `openssl s_client -starttls smtp -servername <name>` for every name and require "Verify return code: 0", then test with the app's own strict client. |
| Spam came back days after a move | The filter (milter, postscreen with blocklists, a local resolver, learned data, sieve learning) lived outside the panel's backups | Inventory the old host from the daemons' own config (`postconf -n`, `master.cf`, milters, resolver, sieve), diff it with the new host, and test with a known spam sample and a normal message before cutover. |
| Blocklist lookups failed or were refused | They went through a shared public resolver | Run a local resolver for blocklist lookups. |
| Moving mail to Junk taught the filter nothing | The sieve learning plugins were not loaded | Check the plugins are loaded, move one message, and see the learned count change. |
| The Bayes count didn't move | With nearly all mail spam, the filter skipped learning it | Train normal mail as well; read the counts, don't assume. |
| SPF failed after the move | An include named a host the registrar served without showing it | Expand includes into real records, and copy every third-party sender's records. |
| Signatures failed after the move | A new DKIM key was generated | Carry the key and its selector over, and check they match the published record. |
| Outbound mail never left a new cloud server | The provider blocks port 25 by default, and there was no reverse DNS | Test outbound port 25 and the PTR record before mail moves; both are owner or provider acts. |
| Containers could not send through the host's mail server | Their bridge network was neither trusted by the MTA nor allowed by the firewall | Add the bridge range to the MTA's trusted networks and allow it in the firewall, nothing wider. |
| IMAP authentication kept failing for one user | A webmail plugin kept the old saved password after a change | Trace failures to the client process and its stored credentials in the auth log before changing the server's auth settings. |
| Restored mailboxes were missing thousands of messages, while totals looked close | The restore dropped subfolders | Compare counts per mailbox per folder; resync Maildirs with a dry run, then for real. |
| Password hashes came over, but nobody knows the passwords | Only hashes move | Say so in the access record and mark the resets; don't try to recover them. |
| Mail ports were open with no protection | No jails for the mail services | Add fail2ban jails for SMTP, SASL and IMAP on every mail host. |
| A config file changed that morning was blamed | Its change time is not when the problem began | Read the config's history and the first error in the logs. |
| A test copy of an app could have sent real mail | It ran with outbound mail and jobs on | Test copies run with outbound mail, scheduled jobs and fetchers off, and you check they sent nothing. |
| A fix needed a real test message | A message sent from a test reaches real people | Check at the protocol level; the owner sends the one real test. |
| A spam cleanup could have lost real mail | A cleanup by score also catches some real mail | Move to Junk, never delete, and check a keep-list of senders first. |
