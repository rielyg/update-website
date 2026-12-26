# Thoracic Oncology Update archive

Public archive of the weekly newsletter. Every sent issue and every image in it is stored in this repository, so the site does not change if a post is deleted from X or a broadcast is deleted from Resend.

## How it works

The `archive` workflow runs every six hours, on every push to main, and from the "Run workflow" button.

1. `python archive.py sync` asks Resend for sent broadcasts whose name starts with "Thoracic Oncology Update". New ones are saved to `issues/DATE.html` and `issues/DATE.json`. Drafts, other names, and anything with TEST in the name or subject are skipped. Subscribe and unsubscribe lines are removed before saving.
2. `python archive.py images` downloads each image once, at original resolution when X offers it, to `images/`. `images/index.json` records which file replaces which address.
3. The new files are committed.
4. `python archive.py build` builds the site from the saved files only, and the workflow publishes it to GitHub Pages.

Saved issues and images are never fetched again or overwritten. The published pages never load an image from another site. If an image cannot be saved, the page shows a labeled box in its place and the run is marked failed, so GitHub sends an email. Temporary errors are retried at the next run. An image already deleted at the source is reported once.

## Setup

1. Settings, Pages: set Source to "GitHub Actions".
2. Settings, Secrets and variables, Actions: add the secret `RESEND_API_KEY`. Resend requires "Full access" permission to read broadcasts. Without the key, the saved issues still publish but new ones are not added.
3. Address: `www.thoraciconcologyupdate.com` is set under Settings, Pages. At Namecheap, `www` is a CNAME record to `rielyg.github.io`, and `@` has A records to 185.199.108.153, 185.199.109.153, 185.199.110.153 and 185.199.111.153. If the address changes, also change `base_url` in `config.json`. If the site is ever taken down, delete those DNS records.

## Weekly routine

Send the broadcast from Resend as usual. The issue appears within several hours. To publish at once, open Actions, archive, Run workflow.

## Corrections

- Site text is in `config.json`.
- The browser tab icon is in `icons/`.
- To correct an archived issue, edit `issues/DATE.html`. Editing it in Resend has no effect on a saved issue.
- To supply a missing image, add the file to `images/` and enter its file name in `images/index.json` beside the original address.
- To remove an issue, delete the broadcast in Resend first, then delete both `issues/DATE` files. Otherwise the next run saves it again.
