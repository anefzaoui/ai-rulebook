<sub>[AI Rulebook](../../README.md) › [Agents](../README.md) › [Overlays](README.md) › Server standard</sub>

# Server standard: one worked example

**One owner's standard for the servers they run, every choice with its reason or the trap behind it. Copy it, change it, and paste its last block into `{PROJECT_RULES}`.**

This is a worked example, not the rulebook's advice for every server. It describes a small fleet of
cloud servers running a hosting panel with PHP sites, plus Docker and Node apps behind the same web
server, built and changed by agents. It is opinionated on purpose: an agent follows a standard far
better than a list of options. Where your choice differs, change the line and keep the reason. See
[Overlays](README.md) for how an overlay is used.

The server rows paste it: [Server provisioner](../roles/server-provisioner.md),
[Server-standard keeper](../roles/server-standard-keeper.md),
[Migration and cutover operator](../roles/migration-cutover-operator.md),
[Mail administrator](../roles/mail-administrator.md), [Incident responder](../roles/incident-responder.md),
[Self-hosted app operator](../roles/self-hosted-app-operator.md),
[Server exposure reviewer](../roles/server-exposure-reviewer.md),
[WordPress site maintainer](../roles/wordpress-site-maintainer.md) and
[Private AI host operator](../roles/private-ai-host-operator.md). The traps behind many lines are in the
[trap sheets](../../stacks/README.md).

## Template and targets

- One numbered script set is the standard: hardening, panel install, post-install, certificates, system
  Node, apps user, forced HTTPS, proxied app site, self-hosted stack. Servers differ only by parameters.
  A fix found on one box goes into the script the same day; until it does, that box's notes say "do not
  re-run X here". Why: a fix made by hand on one box came back as a bug on the next box built from the
  script.
- Every script takes its target as a required argument with no default, prints it before acting, and
  refuses without it. Why: a forgotten variable sent a site-setup script to a production server, the
  helper's default.
- Every value comes from the target, and a file written from a template is read back. Why: a new
  record carried the previous server's address.
- Versions are read from the machine (the PHP version, the OS codename a vendor repository needs), never
  written into the script. Why: a hard-coded PHP version broke on another release.
- Scripts are idempotent: each step checks a marker and prints "already" when nothing changes. Each
  script ends with a self-check against the real thing: a request with forced resolution, the served
  certificate read with SNI, the effective SSH settings, a container run.
- Script style: `set -euo pipefail`, an explicit umask, secrets made by one command (a cut pipe such as
  `tr | head` dies of SIGPIPE under pipefail, and the script stops without a word), `|| true` only where
  no match is normal. Every config is checked before it is applied (`sshd -t`, `nft -c`, `apachectl
  configtest`, `php -l`, `php-fpm -t`, `fail2ban-client -t`, `docker compose config`), written to a
  temporary file and moved into place, and each edit is asserted to have landed. Why: a broken SSH or
  firewall file on a remote box locks everyone out.
- Remote work goes as a script file or a quoted heredoc (`ssh host 'bash -s' < script`), run as the user
  that owns the files, never silenced. Why: quoting through ssh, sudo and docker broke six times, and
  silenced installs had not run. The kit's guard judges a one-line ssh command but not a script sent on
  stdin, so such a script is linted first with [ops-script-lint](../../toolbox/docs/ops-script-lint.md).

## Base

- The current Ubuntu LTS from the provider's image. Full upgrade at build, keeping config-file defaults;
  unattended security upgrades on (the service reads "inactive" because a timer runs it).
- The hostname set once and protected from cloud-init, which otherwise resets it.
- What minimal images lack is part of the base: `libatomic1` for Node, the PHP extensions below.
- Size from measurement: idle memory and CPU steal on the real instance. Stacks that are always busy go
  on non-burstable types. Why: a busy stack on a burstable instance ran out of credits at 25% steal and
  its migrations ran four times slower.
- A fixed public address before any stop-and-start resize.

## Users

- Root login off. One admin user, key-only, with sudo. Where the provider gives only a root password,
  the admin gets its key and sudo and is proven from a fresh login before anything is hardened.
- One Unix user per site, with its own PHP-FPM pool, database and database user, so one site's fault
  stays in its pool.
- One apps user, in the sudo and docker groups, owns every Docker and Node app: one owner, one place to
  look, no root-owned app files.
- Passwordless sudo, where used, through a sudoers drop-in checked with `visudo -c`, its reach stated.
- Fresh credentials on every new server, saved to the record before they are set.

## SSH

- Hardening is a drop-in named to sort first (`00-hardening.conf`): no root login, no passwords, no
  keyboard-interactive, four auth tries, no X11. Why: sshd keeps the first value it reads, and a
  provider's cloud-init drop-in that turns passwords on sorted before the old `99-` file.
- A `Match` block at the end turns passwords back on only for site and app users who need SFTP.
- Proven with `sshd -T -C user=<name>` for each class of user (root, admin, site user, apps user), never
  by reading the file. The current session stays open while sshd reloads.
- Behind a provider's SSH tunnel every login comes from one address, so fail2ban is not used for SSH
  there.

## Firewall

- Two layers: the provider's security group, then nftables on the host. The server's record holds a
  port table: each inbound port, its source, and why. Mail, DNS and FTP ports only where the box serves
  them; admin ports from the owner's addresses only. Where the provider has no network firewall, the
  record says the host is the only filter. Console changes are the owner's, from exact steps.
- The panel installs its own nftables profile with named port sets and removes other firewall tools, so
  the firewall is set after the panel, through that profile.
- Docker's bridges are accepted in the forward chain, whose policy is drop.
- The firewall file starts with `flush ruleset`, which wipes Docker's and fail2ban's tables. Never
  restart nftables on a host running either without restarting them right after; a drop-in on the
  nftables unit does it. Prefer adding a rule live and persisting it.
- fail2ban for SSH, the panel login and repeat offenders (one-hour bans, one week for repeats); mail
  hosts add their own jails. Behind a CDN a host ban bans the CDN's edge, so web abuse is blocked at the
  edge or in the web server, on the restored visitor address.

## Panel and web

- Virtualmin, LAMP, minimal install. Mail, DNS, spam, virus and FTP features off unless the box is a mail
  host. The panel's own password regenerated and stored.
- A blank catch-all site on ports 80 and 443 answers unknown host names and the bare address, so
  scanners and made-up subdomains never see a real site.
- The real visitor address comes from the CDN's published ranges, refreshed by a weekly job that
  validates the list, writes it atomically, tests the config and rolls back on failure. The CDN's
  location headers are stripped from peers that are not the CDN: a directly reachable origin lets anyone
  forge them.
- A proxied app site is a panel site with no mail and no database, and a reverse proxy in both virtual
  hosts: the certificate challenge path served locally, `X-Forwarded-For` reset to the one restored
  address, the scheme forwarded, WebSocket upgrades on, a long timeout. A 503 until the app listens is
  expected.
- Panel domains are created one at a time; a panel command that prints its usage text has failed.

## PHP, database, caches

- The newest PHP as default, plus one older version set per site for old apps. Why: an old webmail broke
  on the newest PHP.
- One shared WordPress ini in every FPM version (memory, uploads, time limit, input vars, `expose_php`
  off), and the extensions updates need: zip, intl, imagick, bcmath. Why: updates failed without zip.
- Shared caches sized for every tenant: OPcache (a full 128 MB for six sites meant 42% recompiles), the
  database buffer pool, a large packet limit (a small one truncated a dump). A durability trade-off is
  written beside its loss window and offered before it is applied.
- Redis on a unix socket only, its default user off, one ACL user per site limited to its key prefix,
  with the flush commands denied: one site's flush must not empty every site.
- System cron instead of page-load cron, one line per site.

## HTTPS

- Let's Encrypt through the panel, validated over HTTP through the CDN: the DNS pre-check skipped
  (names resolve to the CDN), a subset allowed, no `www` where it has no record, then the served
  certificate read back with SNI. Every name gets its own certificate, including a restored subdomain
  that came back on its parent's.
- HTTPS is forced per site in the port-80 virtual host, keyed on the CDN's visitor-scheme header so it
  cannot loop in any CDN mode, with `/.well-known/` left on HTTP for renewals. Why: the CMS's own redirect
  covered home pages only, assets and robots.txt stayed on HTTP, and the panel's redirect command dropped
  the path.
- The CDN in Full (strict) once origin certificates exist. Mail records are never proxied.

## Mail

- No mail on web servers. The mail feature is off for every domain whose mail lives elsewhere, so the
  box never delivers it locally. Sites send through the mail provider's relay; until that exists, forms
  store their entries. Why: with the feature on, mail from local apps to such a domain stayed on the box.
- A mail host gets the full stack (MTA, IMAP with sieve, filtering, SASL, DKIM) with its own jails, and
  its filtering is carried in a migration as its own inventory, since panel backups leave it out.

## Docker

- Docker from the vendor's repository. In `daemon.json`: `"ip": "127.0.0.1"`, so a published port binds
  to localhost unless published on purpose; `"live-restore": true`, so containers survive the daemon
  restarts the firewall drop-in causes; the `local` log driver with rotation.
- The daemon default is not a guarantee: a compose file that names `0.0.0.0` still publishes on every
  interface. Ports are set in a git-ignored override (`ports: !override`), upstream files stay
  unchanged, and listening sockets are listed after every `up`, with a probe from outside. Why: a vendor
  compose file published an app and its database to the internet.
- An app that needs a public port gets its own bind setting, and the default stays. Why: the localhost
  default once hid a game panel's ports, and the panel's code was being patched before anyone checked
  our own default.
- State is bind-mounted into the app's `data/` folder, never left in unnamed or named volumes. An
  upgrade that adds a volume the override doesn't bind stops, or it starts empty.
- Stacks start at boot through a oneshot unit run as the apps user, or `unless-stopped`. A moved or
  retired stack is stopped and disabled at boot in the same step.

## Node and the process manager

- System Node through nvm, for root, cron and sudo, with links in a system path for shells that don't
  load a profile. The apps user has its own nvm. Current LTS only on production.
- The apps user's commands run as that user in an interactive shell, from a folder it can read
  (`sudo -u <apps-user> -H bash -ic '...'`). Why: a login shell loaded the root-owned system nvm, and
  global installs failed with permission errors.
- PM2 runs as the apps user with its boot unit active (a daemon started by hand leaves the unit
  inactive), one ecosystem file, and `pm2 save` after every start. A per-app memory cap with restart,
  instead of reboots. Runtime dependencies only. Why: an app copied over but never started or saved
  served 503 for days once its DNS moved.

## App layout

- One folder per app in the apps user's home: the compose or ecosystem file, a `.env` only that user can
  read, `data/`, and a README. A top README indexes them. An app that no longer runs moves to
  `_archive/`; nothing is deleted.

## Records

- A git-ignored folder per machine: its key, one access file that holds everything (mode 600), a todo
  file, dated research notes. Scripts write generated secrets straight into the access file over stdin,
  never into a remote command string, a reply or a log.
- The repository README has a dated section per server: base, deviations, traps, decisions marked as the
  owner's with their dates, the owner's open items, and the "do not re-run" lines. A revert says why. A
  requirement the owner states goes into the notes in their words the same turn. Why: the owner had to
  repeat requirements three times.
- A retired machine is marked retired, with the date and its billing state, the same day. Why: a retired
  fleet was probed weeks later because its notes still read as live.
- Anything left running past the session (a monitor, a test server) has an end time and a line in the
  notes. Why: a monitor a forgotten session started ran on production for 15 days.

## Backups and health

- Before every change, a dated copy of each file changed, in one backup folder on the server, path
  printed; a database dump before any app or CMS change.
- Scheduled backups by kind with retention: full and incremental where the app has them, skipped when
  the disk is over 80% full, and a prune job where an app never deletes its own dumps (116 of them once
  filled 13 GB).
- Restores are tested in a throwaway container with no network and compared with live by counts. A
  backup nobody restored is a guess.
- Health checks every five minutes (disk, containers, health endpoints, backup age, queue lag), alerting
  on a change of state and daily while critical. The alert path is tested once.

## Long jobs

- On the server, in tmux, with logs in a fixed folder, and one watcher on the laptop. Why: a laptop's
  connection drops, and that must break nothing.

## Deploys

- CI pushes over SSH with a key restricted to one deploy command; servers never pull from the code host.
  Why: the code host's organization disables deploy keys, and a forced command can't open a shell
  (tested).
- The deploy script takes a lock, unpacks beside the old tree and keeps it as the previous one, keeps the
  `.env` and the override, dumps the database before a backend deploy, rebuilds, waits for health, and
  logs.
- The first mirror deploy is a dry run read line by line, with version-control and tool folders excluded.

## Hands-off machines

- Production machines the task doesn't name are not inspected, planned on or deployed to, and reads
  count. A jump host is only passed through, and the agent says so before its first command.
- No reboots of remote machines without the owner. Start at boot is proven from enabled units and
  restart policies, and the report says the box was not rebooted. A poweroff needs someone at the
  provider's panel to start it again.
- The owner changes DNS, the registrar and provider consoles, from an exact list the agent writes; the
  agent does the server side.
- During a move the old host is still production: changing it needs the owner's word.

## Paste into `{PROJECT_RULES}`

```text
Server standard (this project's; it overrides general advice where they differ).
- The numbered scripts are the standard. Change a server through them; a fix made by hand goes into
  the script the same day, and the box's notes say "do not re-run X here" until it does.
- Every command that changes a server takes its target as a required argument and prints it first.
  Read versions and values from the target, never from a template, and read written files back.
- Before each change: a dated backup in the server's backup folder, path printed; a database dump
  before any app change. Check every config before applying it (sshd -t, nft -c, apachectl
  configtest, php -l, docker compose config) and assert each edit landed. Read the running state back.
- Remote work goes as a script file or quoted heredoc, run as the owner of the files, with set -euo
  pipefail, never silenced. The guard does not judge a script sent on stdin: lint it first with the
  toolbox's ops-script-lint. Secrets reach another machine on stdin or in a file only you can read,
  never inside a command string (both machines' process lists show it), a reply or a log.
- SSH: hardening drop-in sorts first; prove it with sshd -T -C user=<name> per user class.
- Firewall: provider group plus host nftables through the panel's profile. Never restart nftables on
  a host running Docker or fail2ban without restarting them right after. Docker binds to 127.0.0.1;
  public ports are published on purpose and listening sockets are checked after every up.
- Web: no mail on web servers, and the mail feature off for every domain whose mail lives elsewhere.
  HTTPS forced in the port-80 site on the CDN's scheme header, /.well-known/ left on HTTP.
- Apps: one folder per app in the apps user's home, owned by that user; its commands run as
  sudo -u <apps-user> -H bash -ic from a folder it can read; pm2 save after every start; state
  bind-mounted into data/; apps that stop running go to _archive/, never deleted.
- Long jobs run on the server in tmux with logs.
- Machines not named in the brief are not touched, reads included (read-only checks on busy
  production boxes were not wanted); a jump host is only passed
  through, and you say so first. No reboot of a remote machine without the owner's word (the
  guard refuses one unless allowed).
- DNS, registrar and provider consoles are the owner's: write the exact list. The old host in a move
  is still production.
- Write requirements, decisions and traps into the server's notes the same turn. Anything left
  running gets an end time and a line there.
- Trap sheets: stacks/virtualmin.md, stacks/ssh-and-cloud-images.md, stacks/firewall-and-docker.md,
  stacks/cdn-dns-certificates.md, stacks/mail.md, stacks/node-and-pm2.md.
```
