# Start the Updates From Your Machine

`notion-mirror init --schedule` makes your Mac or Linux server start the updates by itself.

You need this in two cases:

- Your data repo is updated on a machine (`local` runner). Without a schedule, you start each update by hand.
- Your data repo is updated on GitHub, but GitHub starts the nightly run too late, or not at all. Then your machine only starts the run on GitHub.

The machine starts the tool several times per day, because it can be off or without network. Only the first start does the full update. The next ones see that it's done, and stop.


## Create

1. In your data repo, run `uv run notion-mirror init --schedule`. It creates one file, for launchd on a Mac or for cron on Linux.
2. If you want other start times, change them in this file.
3. Run the command that `init` prints at the end. It moves the file to its place, and activates it.
4. Run `uv run notion-mirror status`. The line “This machine” shows the start times and the path of the file.

- With the `local` runner, the token must be in `.env`. The schedule can't see the variables of your shell.
- The file is only valid for this machine and this folder. If you move the folder, stop the schedule and create a new one.
- On a Mac, the tool doesn't use cron: cron skips the runs during sleep.


## Commands

`<folder>` is the name of your data repo's folder. Characters other than `A-Z`, `a-z`, `0-9`, `_` and `-` become `-`.


### Mac

The active file: `~/Library/LaunchAgents/notion-mirror.<folder>.plist`

- Start it now, as a test:

    ```shell
    launchctl kickstart gui/$(id -u)/notion-mirror.<folder>
    ```

- See what the runs say:

    ```shell
    tail ~/Library/Logs/notion-mirror.<folder>.log
    ```

- Stop the schedule:

    ```shell
    launchctl bootout gui/$(id -u)/notion-mirror.<folder>
    rm ~/Library/LaunchAgents/notion-mirror.<folder>.plist
    ```

- Load the file again after a change:

    ```shell
    launchctl bootout gui/$(id -u)/notion-mirror.<folder>
    launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/notion-mirror.<folder>.plist
    ```


### Linux

The active file: `/etc/cron.d/notion-mirror-<folder>`. cron sees a change by itself.

- See what the runs say:

    ```shell
    journalctl -t notion-mirror
    ```

- Stop the schedule:

    ```shell
    sudo rm /etc/cron.d/notion-mirror-<folder>
    ```
