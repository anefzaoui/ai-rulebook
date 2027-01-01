<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › GPU boxes and local models</sub>

# GPU boxes and local models

**Traps of serving open models on owned or rented accelerators: memory, downloads, container images, gateways, front ends, privacy and measuring quality.**

Used by: [Private AI host operator](../agents/roles/private-ai-host-operator.md),
[Server provisioner](../agents/roles/server-provisioner.md).

| Symptom | Cause | Rule |
|---|---|---|
| The whole machine froze at high memory use, with no process killed | On some unified-memory chips, exhaustion hangs the system instead of triggering the out-of-memory killer | Set a memory ceiling below the freeze point and a guard that stops the container first, before the first full-size load. |
| Flags and kernel names from the docs were rejected | The image's build differs from its documentation | Read flags and kernel names inside the image, with the accelerator attached. |
| A model download sat at zero bytes | The hub's accelerated transfer had stalled | Measure bytes per process within minutes; fall back to plain HTTPS, with a checksum for every file. |
| A community build behaved differently from the official model | Its code, config or weights differed | Diff its code and config byte for byte against the official files, compare shard and tensor shapes, and check the weights match its card. |
| A researched image tag did not exist | The research was wrong, or the tag was removed | Find each tag at the registry before use, and pin by digest. |
| A popular gateway had shipped compromised releases | A supply-chain attack on its packages | Read its advisories, pin a clean release line by digest, and run it with no route to the internet. |
| A port on an isolated container was never published | Docker skips publishing for internal-only networks | Publish through a small forwarder joined to both networks. |
| The chat front end showed errors on a no-egress host | Its knowledge feature sent embeddings to a public API by default | List every feature that calls out by default, turn it off or point it at the local service, and use the front end as the owner will before handing over. |
| Prompts would be readable at the edge | A CDN or hosted tunnel ends TLS before the box | Reach the API end to end (an SSH tunnel, a mesh VPN, the local network with authentication); keep the API itself on loopback. |
| The gateway forwarded settings the engine rejected | The gateway passed reasoning-effort values the engine did not accept | Map the values in the gateway to what the engine accepts, and test each one. |
| Answers in a non-English language carried stray words from other languages, about one in two | The model drifted between languages | Measure the rate over many runs; a one-line language instruction cut it to about one in eight here. Measure again after any change. |
| A quality gate script was flagged by a safety system | Its test prompts looked operational | Use benign prompts, dual-use ones included, and count answers against refusals. |
| A speed setting made answers worse | Several changes were tried at once without a gate | Measure a baseline, change one thing at a time, rerun the quality gate after each, and keep the baseline config beside the tuned one. |
| Prompts and client addresses were being kept | Logging was on by default in the engine, gateway or front end | List every log and usage setting with its value, and turn each off. |
| The vendor's and the OS's telemetry kept calling out | Services on by default | Mask the services and block their endpoints at DNS, with dated backups of what you changed; keep update checks on. |
| Advice on a model or chip turned out wrong | It came from memory, and the field moves in weeks | Recommend models, chips, engines and versions only from sources read now, with their dates. |
| Two research agents gave incompatible version advice | They covered the same component from different angles | One agent per component, and every version, tag and flag checked at its source. |
| A rented GPU instance kept billing after it was stopped | Billing runs until the instance is deleted | Record the billing rule for each provider, and say in every report what still bills. |
| SSH on a rented GPU container came from 127.0.0.1 and sudo asked for no password | The provider's tunnel and image work that way, and driver versions differ between machines | Check what the tunnel does to client addresses before adding fail2ban, and note the versions on each machine. |
