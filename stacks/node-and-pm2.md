<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › Node and PM2</sub>

# Node and PM2

**Traps of Node installed through nvm for several users on one server, of the PM2 process manager, and of copying and deploying Node apps.**

Used by: [Server-standard keeper](../agents/roles/server-standard-keeper.md),
[Server provisioner](../agents/roles/server-provisioner.md),
[Self-hosted app operator](../agents/roles/self-hosted-app-operator.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md).

| Symptom | Cause | Rule |
|---|---|---|
| Node failed to start on a fresh minimal image | `libatomic1` was missing | Install it as part of the server base. |
| A global npm install as the app user failed with EACCES | A login shell (`bash -lc`) loaded the root-owned system nvm | Run the app user's commands as `sudo -u <user> -H bash -ic '…'`, or source that user's nvm explicitly. |
| A command failed for the app user with "Permission denied" on the current folder | It ran from root's working folder | Change into a folder that user can read first. |
| Node was missing in cron, sudo and scripts | nvm loads only through the shell profile | Link the system Node into a system path, and relink after changing the default version. |
| pnpm or yarn was missing on a new Node | Newer Node releases no longer bundle corepack | Install corepack or the package manager explicitly, per user. |
| PM2 ran the app on the wrong Node | It was started from a shell that hadn't loaded the app user's nvm | Start PM2 from the shell that loads that user's nvm, and check `node -v` inside it. |
| PM2's boot unit read "inactive" | The daemon was started by hand, outside the unit | Hand the daemon to the unit and check the unit is active; without a reboot, say start at boot is not verified. |
| An app returned 503 for days after its DNS moved | It was copied but never started or saved | Per app: start, `pm2 save`, check the public address. |
| A script failed to parse PM2's output | PM2 printed a banner before its JSON | Use `pm2 jlist` and parse only the JSON line. |
| A server ran out of memory after two months | Node processes crept upward | Set a per-app memory cap with automatic restart, instead of reboots. |
| `npm ci` failed on the server | The lock file was out of sync with `package.json` | Install the runtime set (`npm install --omit=dev`), report the drift, and leave the lock file to the project. |
| Install scripts failed in production mode | `prepare` scripts needed dev tools | Read the scripts first; install what they need, or build elsewhere. |
| The app ran old front-end code after a pull | Built assets are not in git | Rebuild after every pull, and read the release's upgrade notes first. |
| "0 commits behind" was false | A silent `git fetch` failure | Check the upstream releases or `git ls-remote` directly. |
| The first mirror deploy would have deleted the server's `.git` and tool folders | `rsync --delete` without excludes | Exclude version control and tool folders; read the first dry run line by line; prove the repo head equals the running code before deploying from the repo. |
| An upload set was gigabytes too big | It carried generated output and `node_modules` | Size by folder and follow the project's `.gitignore`. |
| A copied app went live in maintenance mode, with a stub payment provider and links to localhost | Data and env files carry public-facing switches | List the settings copied data and env files carry before calling the app live. |
| A watcher or rebuild failed with "Permission denied" | It ran as a user other than the app's owner | Run as the app's owner, in the docker group where containers are involved. |
