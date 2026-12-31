<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › The owner's Mac as the working host</sub>

# The owner's Mac as the working host

**Traps of an agent that works from macOS: zsh as the shell, BSD tools in place of GNU ones, a case-insensitive disk, and a laptop's network.**

Used by any row whose agent runs on a Mac, most often: [Server provisioner](../agents/roles/server-provisioner.md),
[Server-standard keeper](../agents/roles/server-standard-keeper.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Incident responder](../agents/roles/incident-responder.md),
[Remote machine setup](../agents/roles/remote-machine-setup.md).

| Symptom | Cause | Rule |
|---|---|---|
| A loop over a variable ran once, with every item in one string | zsh does not split unquoted variables into words | Run anything that relies on word splitting as a bash script file or under `bash -c`, or use an array. |
| A scan with `--include=*.php` silently did nothing, or zsh said "no matches found" | zsh expanded the unquoted glob before the tool saw it | Quote every glob you pass to a tool. |
| A command with a URL failed with "no matches found" | zsh read the `?` in the URL as a glob | Quote every URL. |
| A recursive diff "found no differences" | BSD `diff` has no `--include`, and it compared nothing | Use `git diff --no-index` or GNU tools where flags differ, and prove a check finds a known difference first. |
| `cat -A`, `timeout` or another familiar command failed | BSD and macOS lack GNU-only flags and tools | Name the host OS in the overlay; use portable flags, or SSH's `ConnectTimeout` in place of `timeout`. |
| A transfer flag was rejected | macOS ships an old rsync without newer options such as `--append-verify` | Use options every rsync supports, and verify transfers by checksums on both ends. |
| Archives made on the Mac unpacked with `._*` files | macOS tar adds extended attributes and resource forks | Set `COPYFILE_DISABLE=1` or use `--no-mac-metadata` when creating archives for servers. |
| A path worked on the Mac and failed on the server | The Mac's disk is case-insensitive | Use the exact case, and check paths on the Linux side. |
| A README written through the shell held literal `\n` sequences | `echo` and quoting differ between shells | Write files with the editor or a quoted heredoc, and read the file back once. |
| A video tool produced zero frames without an error | The installed version had removed a flag the command used | Check the installed tool's options and features first; zero outputs count as a failure. |
| A "light" screenshot came out dark | The headless browser followed the Mac's dark mode | Set the colour scheme, reduced motion and viewport explicitly for every shot. |
| DNS failures and very slow downloads during diagnosis | A VPN or proxy was on | Ask about a VPN or proxy before diagnosing the network from the laptop. |
| A large archive crawled through the laptop | It went server to laptop to server on slow Wi-Fi | Copy server to server, with a key limited to the copy. |
| A migration step died when the laptop's connection dropped | It ran in the laptop's terminal | Run long jobs on the server in tmux, with logs, and watch from the laptop. |
| A debugging port stayed open on the laptop after a session | Browser remote debugging was turned on for automation and left on | Tell the owner in one line what was left on, and how to turn it off. |
