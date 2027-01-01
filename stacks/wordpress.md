<sub>[AI Rulebook](../README.md) › [Stacks](README.md) › WordPress</sub>

# WordPress

**Traps of WordPress sites, their plugins, caches and forms, and of moving them off shared hosting.**

Used by: [WordPress site maintainer](../agents/roles/wordpress-site-maintainer.md),
[Migration and cutover operator](../agents/roles/migration-cutover-operator.md),
[Legal and policy pages writer](../agents/roles/legal-pages-writer.md).

| Symptom | Cause | Rule |
|---|---|---|
| The home page returned 404 after a cleanup | The page set as the static front page was drafted with the demo pages | Before unpublishing, check the front-page, posts-page and privacy-page settings, menus, widgets and redirects; load the home page after. |
| A site moved from shared hosting broke or slowed | The old host's own plugins, cache plugin and drop-ins, file manager and hard-coded paths came along | Strip them on import and assert they are gone. |
| Core checksums failed on a site in another language | Checksums were compared with the English set | Verify against the site's own locale (`--locale`). |
| A site ran mixed core versions | An automatic update had failed half way months earlier | Verify checksums after import, and reinstall the version the database declares. |
| Updates failed on a fresh server | PHP's zip extension was missing (and intl, imagick, bcmath) | Install them in every PHP version as part of the base. |
| Options and widgets broke after a URL change | A raw SQL replace corrupted serialized data | Use `wp search-replace`, on changed rows only, then read `siteurl` and `home` back. |
| WP-CLI failed with a `proc_open` error | It ran from a folder the site's user cannot read | Run it as the site's user from its home or document root. |
| Turning on the object cache emptied every site's cache | The plugin's "enable" command calls FLUSHDB on the shared Redis | Install the drop-in by hand, and give each site an ACL user limited to its prefix with flushes denied. |
| 42% of requests recompiled | Six sites shared a full 128 MB OPcache | Size OPcache for every site on the host, and read its status from inside the PHP pool, not the command line. |
| A cached page showed every visitor the same country, or forms failed with expired tokens | Per-visitor output was cached, and the cache outlived the form token | Move per-visitor output to the browser; keep the cache shorter than form tokens; submit forms from cached pages in tests. |
| The cache plugin seemed not to cache | It skips requests without a browser's Accept header | Measure with real browser headers. |
| A deploy didn't show | The page cache still held the old pages | Clear the cache on every deploy. |
| Scheduled posts and jobs ran late | WordPress cron runs only on page loads | Disable page-load cron and call it from system cron, one line per site. |
| "Undefined array key -1" after a theme change | A template variable named `$page` overwrote WordPress's global | Never name template variables after WordPress globals; read the PHP log after every theme switch. |
| Duplicate meta tags, one locale on every language, a broken hreflang set | Themes printed their own head tags beside the SEO plugin | Let one plugin own every head tag; themes print none. Keep that plugin's config outside `mu-plugins`, where everything loads. |
| Forms created by a script didn't render or submit | The plugin's field format, honeypot name and REST endpoint were guessed | Read the plugin's code, write its own format, and test a real submission in a browser. |
| A honeypot check found nothing | It looked for the wrong class name | Prove a check finds a known positive before trusting "nothing found". |
| A bulk image converter rewrote an external URL | It matched every reference, not only local files | Rewrite only references to files held locally; dry run on one site and diff. |
| Rebuilt forms lost their entries | Forms were recreated with new ids | Rebuild forms in place by stable keys. |
| A remote-code loader sat in a plugin folder for months | Nobody verified plugin files | Verify core and plugin checksums, scan uploads and plugin folders on each sweep and move, and quarantine rather than delete. |
| A scanner kept half the server's cores busy | Each probe made WordPress render a full 404 page | Attribute load by PHP pool and site, ban for a fixed time, and serve a static 404 or a rate limit for scanner paths. |
| Rerunning a content script could replace an editor's changes | A seed that updates pages unconditionally | Update a page only if it is empty or still exactly the last seed; skip and list edited pages. |
