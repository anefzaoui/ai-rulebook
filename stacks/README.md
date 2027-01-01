<sub>[AI Rulebook](../README.md) › Stacks</sub>

# Stacks: trap sheets

**One sheet per stack. Each line is a symptom, its cause, and the rule it left, for anyone running that product.**

A row says how a kind of work is done on any stack: a [Server provisioner](../agents/roles/server-provisioner.md)
works the same way on any provider. Some lessons belong to one product: a panel command that prints its
usage text and changes nothing, an SSH server that keeps the first value it reads, a firewall file that
wipes Docker's rules. Those don't go in a row, where everyone would carry them. They go here, one sheet
per stack, and a project's [overlay](../agents/overlays/README.md) links the sheets its stack needs. A
row names the sheets it usually needs in the line under its prompt.

## How a sheet reads

Each line has three parts:
- **Symptom:** what you see, in the words you would search for (a 503 after DNS moved, a port that
  answers on no interface).
- **Cause:** why it happens, as far as a real run proved it.
- **Rule:** what to do instead, said so that it holds on the next box too.

The sheets are for an agent to read before it works on that stack, and for a person to search when
something looks wrong. They are not step lists: a real procedure goes in a script or a
[toolbox](../toolbox/README.md) recipe.

## Adding a line

- It came from a real run: something someone saw or nearly hit, and a cause that was shown, not
  guessed. Keep the evidence (the date, the log, the commit) in your own notes; the line carries none.
- It is general enough for anyone on that stack. A choice of your own (a user name, a folder layout)
  goes in your overlay, not here.
- Where the behaviour belongs to a version, the line names the product and the version.
- Check the rule against the product's current documentation before you add it, and say so in the pull
  request.
- One trap per line. A trap that every stack shares belongs in the [common block](../agents/common.md) or
  a row; a step that can be enforced belongs in a script or the [kit](../kit/README.md).
- When a product fixes a trap, delete the line. Sheets only grow if left alone
  ([Principles](../principles.md), rule 12).

The privacy rules are the rest of the rulebook's: no host names, addresses, domains, client, company or
person names, machine names, or paths from your machines. Run the
[pre-push](../toolbox/recipes/pre-push.md) recipe before a sheet goes out.

## The sheets

| Sheet | For |
|---|---|
| [Virtualmin and Webmin](virtualmin.md) | The hosting panel: its commands, restores, certificates, firewall profile and mail feature |
| [SSH and cloud images](ssh-and-cloud-images.md) | Reaching and hardening cloud and office machines, and scripts that run on them |
| [Firewall and Docker](firewall-and-docker.md) | nftables, fail2ban and Docker on one host, and how they undo each other |
| [CDN, DNS and certificates](cdn-dns-certificates.md) | A CDN in front of an origin, DNS moves, and certificates behind a proxy |
| [Mail](mail.md) | A server's mail: which domains it delivers for, TLS, signing, filtering, restores |
| [WordPress](wordpress.md) | Sites, plugins, caches, forms and moves |
| [Node and PM2](node-and-pm2.md) | Node through nvm for several users, PM2, and app deploys |
| [The owner's Mac as the working host](mac-host.md) | An agent working from macOS: zsh, BSD tools, the laptop's network |
| [GPU boxes and local models](gpu-and-local-models.md) | Serving open models on owned or rented accelerators |
