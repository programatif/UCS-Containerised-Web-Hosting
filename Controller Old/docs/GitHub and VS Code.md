# GitHub and VS Code

Repository: [programatif/UCS-Containerised-Web-Hosting](https://github.com/programatif/UCS-Containerised-Web-Hosting)

Branch: `main`.

## Daily use on Arian's Mac

1. Open the `UCS-Container-Backend` folder in VS Code.
2. Edit or add your files. Auto Save saves editor changes after two seconds; Command-S also saves immediately.
3. GitDoc waits about 30 seconds after the last change, creates a commit and pushes it to GitHub. An internet connection and GitHub write access are required.
4. Refresh the repository page on GitHub to see the latest files. Source Control in VS Code shows pending changes and outgoing commits.

This records saved work, including unfinished code. It does not run tests. Local environments, caches, private keys and `.env` files are excluded by `.gitignore`. Put configuration examples in `.env.example` using placeholder values.

## Pause or resume

Press Command-Shift-P and run **GitDoc: Disable** to pause automatic commits and uploads. Run **GitDoc: Enable** to resume. These controls apply to this open project.

If an upload fails while offline, reconnect and run **Git: Push** from the Command Palette. Saved commits remain on your Mac until a push succeeds.

If a teammate changes `main` first, a push may be rejected. Review Source Control, pull the team's changes and resolve any conflicts before pushing again. Dismiss GitDoc's **Force Push** suggestion; ask for help with the conflict instead.

## Local setup

GitDoc (`vsls-contrib.gitdoc`) uses VS Code's existing GitHub sign-in. Automatic uploads use ordinary pushes. Automatic pulling is disabled, so remote edits are not merged into your files in the background.

The settings are in `.vscode/settings.json`, which is excluded locally through `.git/info/exclude`. They do not enable automation for your teammates or for your other projects.

The existing `container_sample.py` and the repository's earlier history are retained.

Automatic sync only runs while this folder is open in VS Code.
