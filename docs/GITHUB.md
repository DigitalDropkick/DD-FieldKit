# GitHub handoff

The repository source is prepared locally. It has not been pushed to a GitHub destination yet.

## Create the destination

Open https://github.com/new and create a repository with:

- Name: `ddk-fieldstation` (recommended).
- Visibility: **Private** initially.
- Description: `Portable VM fieldstation launcher, host setup, runtime preparation, and recovery tooling.`
- README, .gitignore and license initialization: leave off; this source tree supplies its own README and ignore rules. A license has not been selected.

Provide the resulting repository URL. If a README was already created, retain the existing history and import through a normal commit; do not force-push over it.

Official creation guide: https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository

## Review what belongs in Git

Track the prepared source tree, tests, recipes, release allowlist and documentation. Do not initialize Git in the root of the live Ventoy drive and stage everything there.

The provided `.gitignore` excludes common operational state, VM images, ISOs, runtime archives, host/session files, credentials and generated build artifacts. Ignore rules do not remove files that have already been tracked, so inspect staged paths before the first commit.

Operational `Fieldstation/fieldstation.json`, `Fieldstation/state/`, private runtime manifests and actual guest/drive backups belong in protected backup storage. The source includes documented hostnames, non-secret UUIDs and version records for this deployment; review those before choosing public distribution later.

GitHub blocks ordinary Git files larger than 100 MiB. The existing approximately 120 GB guest disk belongs in backup storage. Source releases can carry the small built installer ZIP and its checksum.

GitHub file-size reference: https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github

## First commit and future releases

Once the exact destination and access are established, import this tree on `main`, review the staged diff, and commit it as the 0.3.1 source baseline. Preserve any existing remote commits.

Recommended initial commit message:

```text
Preserve DDK Fieldstation 0.3.1 source and recovery documentation
```

Run the tests and installer builder before tagging a source release. Use release notes that distinguish automated tests, actual host verification and pending platform support. The initial source baseline includes verified Acer operation; Flux's actual guest lifecycle remains pending.

Retain the source tag, installer ZIP and checksum alongside each private recovery capture. A GitHub source tag alone does not contain the guest operating system, mutable state, host runtime binaries, or a complete Ventoy drive image.
