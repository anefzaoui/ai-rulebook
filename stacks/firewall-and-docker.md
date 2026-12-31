<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › Firewall and Docker</sub>

# Firewall and Docker

**Traps of a provider's security group, nftables, fail2ban and Docker on the same host, and of the ways each one quietly undoes another.**

Used by: [Server provisioner](../agents/roles/server-provisioner.md),
[Server-standard keeper](../agents/roles/server-standard-keeper.md),
[Self-hosted app operator](../agents/roles/self-hosted-app-operator.md),
[Server exposure reviewer](../agents/roles/server-exposure-reviewer.md),
[Private AI host operator](../agents/roles/private-ai-host-operator.md).

| Symptom | Cause | Rule |
|---|---|---|
| Ports could not be reached from outside, though the host firewall allowed them | The provider's security group lacked them | Prove where the packet stops (a capture on the host showing no SYN, a probe from outside) before touching the host; the console change is the owner's, given as exact steps. |
| A capture showed traffic it shouldn't have | Its subnet filter included the host's own private range | Check the host's own range is outside the filter before reading the result. |
| A published service went dark and fail2ban's bans vanished after a firewall restart | The nftables file starts with `flush ruleset`, which wipes Docker's and fail2ban's tables | Never restart nftables on a host running Docker or fail2ban without restarting them right after (a drop-in on the nftables unit can do it). Prefer adding a rule live and persisting it. |
| Containers had no DNS, or published ports were dropped | The forward chain's policy is drop and Docker's bridges were not accepted | Accept `docker0` and `br-*` in the forward chain, then test a running container through a firewall reload. |
| A database inside Docker was reachable from the internet | Published ports bypass the host's input rules | Bind container ports to 127.0.0.1, list listening sockets after every `up`, and probe from outside. |
| `"ip": "127.0.0.1"` was set in `daemon.json`, yet an app and its database listened on every interface | A compose file that names `0.0.0.0` overrides the daemon's default | Set ports in a git-ignored override (`ports: !override`) and leave the upstream file unchanged. |
| An app's public ports (a game server) were unreachable | The localhost default made every published port local, as designed | Keep the default; give that app its own bind setting. Check your own defaults before patching anyone's code. |
| A port was never published, with no error | The container's network was internal-only | Publish through a small forwarder joined to the internal network and a normal one. |
| A network attached by hand was gone after an upgrade | `docker network connect` does not survive a recreate | Declare every network in the compose file. |
| Old containers would come back on reboot after a move | Their restart policy was `always` (or `unless-stopped` without a deliberate stop) | Stop a moved service and disable its start at boot in the same step, then check both. |
| A stack stayed down after a reboot | Upstream used `restart: on-failure`, which a clean boot doesn't trigger | Start stacks at boot with a oneshot systemd unit or `unless-stopped`. |
| A daemon restart dropped every container | `live-restore` was off | Turn on `live-restore`, so the restarts a firewall drop-in causes don't stop containers. |
| Container logs filled the disk | The default log driver never rotated | Use the `local` log driver with a size cap and a file count. |
| An app came up empty after an upgrade | Upstream added a volume that the override did not bind, so it started on a fresh one | Bind-mount state into named folders, check binds with `docker inspect`, and stop an upgrade that adds an unbound volume. |
| A setting saved in an app's panel did nothing | The container reads it only when rebuilt | Verify the running state after a change, not the saved setting. |
| Rebuilds and watchers failed with "Permission denied" | They ran as a user outside the `docker` group, or as root over the app user's files | Run as the app's owner, in the docker group. |
| A vendor stack reported usage home with no setting to stop it | Phone-home built into the image | Route container DNS through a local resolver that refuses the vendor's domains and logs every lookup; watch it for an hour and list each outside company contacted. |
| A fail2ban ban behind a CDN cut off many visitors | On proxied HTTP the TCP peer is the CDN, so the host banned an edge address | Block web abuse at the CDN, or in the web server on the restored visitor address. |
| fail2ban would have banned every SSH user | Behind a provider's tunnel all logins come from one address | Don't use fail2ban where the tunnel hides client addresses. |
| Firewall lines added by hand disappeared after a save in the hosting panel | The panel regenerated its profile | Keep additions where the panel doesn't rewrite them and re-check after any save from its interface. |
