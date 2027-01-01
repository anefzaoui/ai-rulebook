<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › SSH and cloud images</sub>

# SSH and cloud images

**Traps of reaching and hardening cloud instances, VPSes and office machines over OpenSSH, of the provider images they start from, and of the shell scripts sent to them.**

Used by: [Server provisioner](../agents/roles/server-provisioner.md),
[Server-standard keeper](../agents/roles/server-standard-keeper.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Incident responder](../agents/roles/incident-responder.md),
[Remote machine setup](../agents/roles/remote-machine-setup.md),
[Private AI host operator](../agents/roles/private-ai-host-operator.md).

| Symptom | Cause | Rule |
|---|---|---|
| Password login still worked after hardening | sshd keeps the first value it reads, and the image's cloud-init drop-in that allows passwords sorted before yours | Name the hardening drop-in to sort first (`00-…`), and prove the result with `sshd -T -C user=<name>` for each class of user, never by reading the file. |
| The only way in is a root password from the provider | The image ships that way | Create a key-only admin with sudo and prove it from a fresh login before turning passwords off. |
| An edit to sshd could lock everyone out | A broken file stops new logins | `sshd -t` first, keep the current session open, reload rather than restart, and log in from a new session before closing the old one. |
| SSH refused connections for about a minute after the first upgrade | The upgrade was replacing the SSH server itself | Retry in a bounded loop with a short connect timeout. |
| The host name went back to the provider's after a restart | cloud-init resets it | Set `preserve_hostname: true` and put the full name in `/etc/hosts`. |
| A new instance answered on no port while its siblings did | It had a different public address than the one being probed | Confirm the address in the provider's console before debugging the network. |
| The address changed after a resize | A stop and start gives a new address unless one is reserved | Attach a fixed address before any stop-and-start. |
| A busy stack crawled on a new instance | A burstable type ran out of CPU credits (steal around 25%) | Read idle memory and CPU steal on the real instance; put always-busy stacks on non-burstable types. |
| A vendor repository failed to install on a new OS release | The vendor did not publish for that codename yet | Read the codename from the machine and check the vendor supports it before adding the repository. |
| `apt` waited on a lock | A background upgrade held it | Find the holder and wait for it; never kill it. |
| The unattended-upgrades service reads "inactive" | A timer runs the upgrades, not the service | Judge it by its timer and by a sibling server. |
| SSH was slow and kept retrying | A changed host key plus an old address in the SSH config, and an editor extension retrying | Time each stage with `ssh -v`; ask whether the server was rebuilt before replacing its known_hosts entry, and keep a backup. |
| "REMOTE HOST IDENTIFICATION HAS CHANGED" during a move | The old host's SSH alias was a domain name that now pointed at the new host | Address both hosts by fixed addresses or dedicated aliases during a move. A changed host key is a stop, never an accepted prompt. |
| A changed host key on a cloud address | The instance was deleted and the address reused | Never accept it; read the machine's notes for its status first. |
| An office machine was unreachable after a restart | The router handed out a new address | Reach it by its local name, or ask for a reserved address. |
| Behind a provider's tunnel, every SSH login came from 127.0.0.1 | The tunnel ends on the machine itself | Check what the tunnel does to client addresses before adding fail2ban: it would ban everyone. |
| A password check hung | The client waited at an interactive prompt | Test non-interactively: force password-only auth with keys off, run only `hostname`, and read the server's auth log when the client says nothing. |
| The owner's address was banned while you tested logins | fail2ban counted the failures | Budget two or three attempts, never guess user names, and check for a ban without logging in. |
| Logins took seconds | Heavy MOTD scripts ran at every login | Disable the heavy ones; keep the reboot and disk warnings. |
| `pkill -f` inside `ssh host '…'` dropped the session | The pattern matched its own remote command line | Stop processes by their id, also over SSH. |
| Quoting broke through ssh, sudo and docker | Each shell layer re-parsed the string | Send a script file (`ssh host 'bash -s' < file`) or a quoted heredoc, and name the shell. |
| A password showed up in process listings | It was passed inside the remote command string | Send secrets on stdin or in a mode-600 file deleted in a step that always runs. |
| A setup script stopped silently with nothing done | Under `pipefail`, a cut pipe (`tr` into `head`) or an early-exit reader died of SIGPIPE, and a `grep` with no match ended a `set -e` script | Generate secrets with one command, read whole streams, add `\|\| true` only where no match is normal, and treat a script that printed nothing as failed. |
| A test server died with the SSH session | It was not detached | Run it inside the session of its test or in tmux, and remove it in the same step. |
| Keys nobody recognised in `authorized_keys` | Another service enrolled the machine during setup | Read `authorized_keys`, last logins and agents on each box, and report keys that aren't yours. |
