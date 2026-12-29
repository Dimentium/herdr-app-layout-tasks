# herdr-app-layout-tasks

A layout for herdr-app that groups your spaces by task. It has a column on the left
with the groups and a status block under the column. The status block has a pixel cat and the limits of
your AI accounts.

![The layout: a column of groups, a status block, the terminal](docs/overview.svg)

*The picture is an illustration, not a screenshot.*

The repository has these parts:

| Part | What it is |
|------|------------|
| `layouts/tasks.json` | The layout: the column Tasks on the left, the terminal on the right. No tab bar |
| `mods/tasks/` | The mod that draws the column, its menu and its name dialog |
| `mods/web-page/` | The mod that shows a web page for `tools/html-overlay/herdr-html` |
| `mods/status-block/` | The mod for the status block: a cat that taps while agents work, and the limits of your AI accounts |
| `mods/status-block/usage/` | The usage scripts for Claude, Codex and DeepSeek |
| `themes/` | Analyzed Light and Dark from [agterm](https://github.com/umputun/agterm) ([license](docs/agterm-LICENSE)), and Catppuccin Mocha |
| `keys.tasks.json` | The keys of the layout. You add them to your `keys.json` |
| `install.sh` | Links the files above into the folder of herdr-app |
| `Casks/herdr-own.rb` | A Homebrew cask for a build of herdr-app that can show web pages |

The two mods are independent. You can use the column without the status block, and the status block
in a layout of your own.

## What you need

- herdr-app and herdr-core (`hc`). The layout was made with herdr-app 0.1.21 and herdr-core 0.1.23.
- `git`, to show `repository/branch` in the rows.
- A Nerd Font in the terminal font, for the mark of a space on another machine (the character
  U+F0318). Without it the mark shows as an empty box.
- Optional: `lazygit` and `yazi`, for the two items of the menu that start them.
- For the limits of accounts: `curl` and `jq`, and a login of Claude Code, Codex or Pi. See
  [The services](#the-services).

## Install

```sh
git clone <url of this repository>
cd herdr-app-layout-tasks
./install.sh            # a dry run: it prints what it would do
./install.sh --apply    # it does it
```

`install.sh` makes links, one for each entry, in the folder of herdr-app (`~/.config/herdr-app`, or
`$HERDR_APP_HOME`):

- `layouts/tasks.json`
- `mods/tasks`, `mods/status-block` and `mods/web-page`
- `themes/analyzed-light.json`, `themes/analyzed-dark.json` and `themes/catppuccin-mocha.json`

Other files in these folders stay as they are. If a file is in the way, the script renames it to
`<name>.bak-<time>`. It never deletes a file. A second run changes nothing. Move a backup of a mod out of
`mods/`, because the app can load it as a mod.

The script never edits `keys.json`, `settings.json` or `shared.json`. Add the entries of
`keys.tasks.json` to your `keys.json` yourself: the entries of `global` to the section `global`, and
the entries of `layout:tasks` to the section `layout:tasks`. The script says if they are missing.
Then show the layout with `f12`, or with the layout switch of the app.

To switch between the Analyzed themes with the system appearance, set `theme` in the app's
`settings.json`. This applies to all layouts without their own theme.

```json
{
  "theme": { "light": "analyzed-light", "dark": "analyzed-dark" }
}
```

The script runs from a normal clone, not from a git worktree, because the links point into the clone.
Do not move or delete the clone after the install. The app saves `gpui-kit.d.ts` and `jsconfig.json`
in the folder of each mod. `.gitignore` hides these two files.

The app loads a linked mod when the link appears, but it does not notice an edit of a file inside a
linked folder (seen with herdr-app 0.1.21 on macOS). After you edit a mod in the clone, make its link
again, and the app loads the mod again:

```sh
ln -sfn "$PWD/mods/tasks" ~/.config/herdr-app/mods/tasks
```

To go back: delete the links, and move the `.bak` files back.

## Full setup of a Mac, with web pages and webrev

The layout works with the official herdr-app. Web pages from agents need a build of herdr-app that can
show them (see [HTML pages and webrev](#html-pages-and-webrev)). These steps set up both, on a Mac with
Apple Silicon.

1. Install the app. The first time, use the full name of the cask: Homebrew 7 trusts a cask of another
   tap only then.

   ```sh
   brew tap dimentium/herdr https://github.com/Dimentium/herdr-app-layout-tasks
   brew install --cask dimentium/herdr/herdr-own
   ```

   It goes to `~/Applications/Herdr Own.app`, next to the official app, and uses the same settings.

2. Install the layout.

   ```sh
   git clone https://github.com/Dimentium/herdr-app-layout-tasks.git
   cd herdr-app-layout-tasks
   ./install.sh --apply
   ```

   If you have a clone from another address, run
   `git remote set-url origin https://github.com/Dimentium/herdr-app-layout-tasks.git` and
   `git pull --ff-only` in it instead of `git clone`. Add the keys that the script names to `keys.json`.

3. Add `"native_views": true` to `~/.config/herdr-app/settings.json`.

4. Give the agents the skill `webrev`. Link it from the clone, so that it finds `herdr-html` beside it.

   ```sh
   mkdir -p ~/.agents/skills ~/.claude/skills
   ln -sfn "$PWD/tools/webrev" ~/.agents/skills/webrev     # Pi and Codex
   ln -sfn "$PWD/tools/webrev" ~/.claude/skills/webrev     # Claude Code
   ```

   - **Codex**: start it with `codex --no-daemon`. Its shared background server can have the variables
     of another terminal, and then the page opens over the tab of that one. Codex asks for permission to
     run the script outside its sandbox: the script talks to herdr-app.
   - **Claude Code**, optional: a session that you resume can pick up the page it was waiting for. Add
     this entry to the list `hooks.SessionStart` in `~/.claude/settings.json`:

     ```json
     {"matcher": "resume", "hooks": [{"type": "command", "command": "~/.claude/skills/webrev/scripts/webrev.py claude-hook", "asyncRewake": true, "timeout": 60}]}
     ```

5. Quit the official Herdr and open `~/Applications/Herdr Own.app`. macOS can ask once if you want to open
   an app from the internet. For the name `Herdr`, macOS opens the official app.

6. Optional: give the agents a shared memory of tasks and knowledge,
   [lorebook-keeper](https://github.com/Dimentium/lorebook-keeper). Install `lb` first, as its README says.

   ```sh
   git clone https://github.com/Dimentium/lorebook-keeper.git
   cd lorebook-keeper
   ./install.sh pi claude codex     # the agents that you use
   ```

7. Start the agents again, and ask one: `webrev README.md`. The page opens over its tab, and the agent gets
   your answer.

On another machine that Herdr is connected to, only steps 2 and 4 are needed, without `install.sh`: a
clone and the links. It needs Python 3.9 or later.

To update: `git pull` in the clone, `brew update`, `brew upgrade --cask herdr-own`, then quit Herdr Own and
open it again. Terminals and agents go on. It does not update itself.

To go back: quit Herdr Own and open the official app. The layout and the settings stay as they are; only
the web pages and webrev do not work there.

## The column

- Every space is in one group. A group has a free name and a number: its place in the column, from 1.
  The group `main` is always there. You cannot rename or delete it. A space that no rule places goes to
  `main`. A group stays until you delete it. Its spaces then go to `main`.
- A row shows `repository/branch` of the place where the program of the space works. If the place is
  not a repository, the row shows the name of the space. The tooltip shows the space, the machine and
  the folder. The row has the status mark of the agent and a mark when the space is on another machine.
- The row of a space is also its first tab: a click shows that tab, and the status mark is the one of
  that tab. The other tabs are rows under the space, one level deeper. Such a row shows the name of the
  tab. If the tab has no name of its own, the row shows:
  - for an agent, its title;
  - for a shell, `repository/branch`, or the name of the folder (`logs/`) if it is not in a repository. If the
    repository and the branch are those of the space, it shows the path in the work tree: `./mods/`;
  - for ssh, the host. If the other side sets the title of the terminal, the path or the program from
    that title comes after the host;
  - for another program, its name.
- The status marks: a green dot (an agent works), a red dot (it is blocked), a blue dot (it is done),
  a small grey dot (idle). The mark "needs attention" (see the keys) is a ring with a dot.
- A new space goes to the group of the space that its terminal names in the label `wt.from`. If there
  is no label, it goes to the group of the space that was shown when it appeared. If there was none, it
  goes to `main`. A tool that starts terminals can set the label, for example
  `hc run --label wt.from=<id of the space> ...`. The id is the one without the name of the machine.
- **Hidden terminals.** A live terminal without a space is not on the screen of the app: a terminal of
  `hc run --bg`, a helper that an agent started, or one that you hid with the menu. When there is one, the row "N hidden terminals" is under the
  groups, with the most urgent status mark. It counts the helpers too. A click on it shows the list (see the menu).
- The groups and the other data are in the shared values of the app (`shared.json`): `tasks.groups`,
  `tasks.last`, `tasks.marks`, `tasks.stack`, `tasks.home`, `tasks.prev`. The repository has none of
  them.

### The keys

| Key | Command | What it does |
|-----|---------|--------------|
| `f1` - `f9` | `tasks.group1` - `tasks.group9` | Go to the group with that number: its space that was shown last, or its first space |
| `alt-tab`, `alt-shift-tab`, `cmd-alt-]`, `cmd-alt-[` | `tasks.next`, `tasks.prev` | The next and the previous space, at its first tab. They go over all spaces of the column, or round the group of the shown space (the setting `cycle`) |
| `ctrl-tab`, `ctrl-shift-tab` | `tasks.next_tab`, `tasks.prev_tab` | The next and the previous tab of the shown space. They stop at the last and at the first tab |
| `f10` | `tasks.mark` | Put the mark "needs attention" on the shown space, or take it off |
| `f11` | `tasks.back` | Go to the space that was shown before this one |
| `f12` | `tasks.attention` | Go to the newest agent that asked for you (blocked or done), or page that waits for your answer, and that you have not shown since: to its space, its tab and its pane. A blocked agent or a page that you leave without an answer goes to the end of this queue. If there is none, go to the space "home" |
| `ctrl-b` | `tasks.menu` | The menu of the shown space. The key again closes it |
| `cmd-shift-n` | `tasks.new_home` | A new space in your home folder, on the machine of the shown space (this computer, or the machine of an ssh space) |
| - | `tasks.next_task`, `tasks.prev_task` | The next and the previous group. No key is set |
| - | `tasks.new_home_local` | A new space in your home folder on this computer, also when the shown space is on another machine. No key is set |
| - | `tasks.lazygit`, `tasks.yazi` | The program for the place of the shown space. No key is set |

The key `f12` of the section `global` switches to this layout. In this layout `f12` is
`tasks.attention`. To leave the layout, use the layout switch of the app (`layout.switch`).

The app has its own keys for the tabs, `cmd-shift-]` and `cmd-shift-[`. They go round from the last tab to
the first one, and they also work while the column is hidden.

A key of the mod works only while the column is shown. `cmd-b` hides the column.

**The mark "needs attention".** It is a ring with a dot instead of the status mark. Use it for a space
that you want to come back to. The app takes its own marks off when you show the space. This mark stays.
It goes when you use the key or the menu item again, and when the agent of the space starts to work or
asks for you.

**The space "home".** The space that you showed last in another way than with `f12` is "home". While you
work in another space, the row of "home" has a ring round its mark. `f11` also makes the space that it
leaves "home".

### The menu

Right-click on a row or on a group heading, or press `ctrl-b`. Each item has a key. A lower case
letter is the key alone. An upper case letter is the key with Shift. Moves keep the menu open.

| Key | Item |
|-----|------|
| `m` | The mark "needs attention" |
| `1` - `9` | Go to a space of the same group, at its first tab. The number is its place in the group |
| `u`, `d` | Move the space up or down in its group |
| `s` | Send the space to another group. The key of a group is `F1` - `F9`, the same as to go to it, and `n` is a new group. On the other pages of the menu `F1` - `F9` do nothing, except on the page of a hidden terminal |
| `g` | lazygit over the shown tab (only in a work tree). Each tab can have its own program; `ctrl-b` and the other tabs stay usable |
| `y` | yazi over the shown tab |
| `H` | Hide a terminal, after a question that names it (`enter`: yes, `esc`: no): it goes on without a space, and `h` brings it back. From the key `ctrl-b` it is the terminal with the focus, from a right-click one of that row. A space without a terminal closes |
| `h` | The hidden terminals (only when there is one) |
| `r` | Rename the group |
| `U`, `D` | Move the group up or down |
| `f` | Fold or unfold the group |

The list of the hidden terminals has the plain ones first, then the helpers of agents. Beside it is the end
of the screen of the chosen terminal, as text without colors. It is read again every second, and long lines are cut.
The arrows or the mouse choose a terminal. `enter` or its number opens the page that gives it a space:

| Key | Item |
|-----|------|
| `F1` - `F9` | Give it a new space in the group with that number. The group of the shown space is chosen when the page opens |
| `n` | Give it a new space in a new group |
| `1` - `9` | Give it a space that is there: it becomes a new tab. Only the spaces on the machine of the terminal are in the list |

The shown space does not change. A helper with a space still ends together with the agent that started it,
unless it was started with `--outlive-parent`.

## Settings

A setting is a prop of a block in the layout file. The layout file of the repository has the defaults.
You cannot change it without a change in the clone, so there is a settings file for you:

`~/.config/herdr-app/layout-tasks.settings.json` (or `$HERDR_APP_HOME/layout-tasks.settings.json`).

The file is not in the repository. The mods read it again every five seconds. Its values replace the
props of the layout. If the file is not valid JSON, the mods keep the last good settings. The status
block shows the error in its tooltip.

```json
{
  "tasks": { "cycle": "all" },
  "blocks": {
    "default": {
      "cat": "pixel-right",
      "agents": ["claude-code"],
      "usage": { "services": ["claude", "codex"] }
    }
  }
}
```

### The column (`tasks`)

| Setting | Default | Meaning |
|---------|---------|---------|
| `cycle` | `"group"` | `"all"`: the keys of the next and the previous space go over every space of the column (the rows of a folded group are passed). `"group"`: they stay in the group of the shown space |

### The status block (`blocks.<name>`)

You find a block by its prop `name` in the layout file. The block of the layout is `default`. To make a
second block, add a block with another mod prop `name` to the layout, and a section with that name to
the settings file.

| Setting | Default | Meaning |
|---------|---------|---------|
| `cat` | `true` | `false`: no cat. A text: the name of the cat that is shown first. A click on the cat shows the next one |
| `agents` | all agents | A list of the programs whose working agents move the cat. A name is the `app` that the agent reports, for example `claude-code`. To see the name of an agent, run `hc get <terminal> --json` and read `status.app` |
| `usage` | the three services | What the block shows beside the cat. `null`: nothing |
| `usage.services` | `["claude", "codex", "deepseek"]` | The services whose limits the block shows while you use them. See [The services](#the-services) |
| `usage.command` | - | A script of your own in place of the services: the program and its arguments, as a list. See below |
| `usage.title` | `"Usage"` | The text for a meter that has no label |
| `usage.every` | `300` | Seconds between two runs of the script. The least is 30 |
| `usage.after_error` | `300` | Seconds to wait after an error. The least is 60. Without the layout of the repository the default is 900 |
| `usage.timeout` | `30` | Seconds after which the block stops the script. From 1 to 120 |
| `usage.on` | this computer | Only for `usage.command`: the name of a machine of herdr-core. The script runs there |

`usage.command`: the first item is the program. A name that starts with `~/` is in your home folder.
A path with a `/` that is not absolute is in the folder of the app. A name without a `/` is searched in
`PATH`. The mod starts the program directly, without a shell. The other items are the arguments.

A wrong value is replaced by its default. A wrong setting never stops the block.

## The status block

The block is one row, and it has two parts. Each part is optional.

**The cat.** The cat follows the number of agents that work. Nobody works: it rests and blinks. One
agent: it lifts a paw now and then. Two: the paws tap in turn. Three or more: both paws tap. The mod does
not get the keys that you type in a terminal, so the cat cannot follow your typing. The choice of the cat
is saved for each block, under its name.

**The limits.** Scripts give the numbers (see below). A meter is drawn in one of two ways:

- *What is left*, as a text. A subscription has one row, for example `Claude 72% 37m 40% 11h`: 72% of the
  window of five hours is left, and it is full again in 37 minutes. Then the same for the window of seven
  days. The number is yellow from 25% down and red from 10% down. A prepaid account shows its balance.
- *The use against a limit*, as a bar of 20 segments. A budget of a month is drawn so. A taller segment
  shows how much of the period is gone. The bar has the color of a blocked agent when the use is ahead of
  the time. The text shows what is left of the money and of the period.

The tooltip has the details, for example the clock time at which a window is full again. If a script
fails, the last good numbers stay and are dim, and the tooltip has the reason. Without earlier numbers the
block shows "<title>: no data". The scripts run in the background. A slow script does not stop the window.

The block keeps the last answer and its time in a shared value. When you reload the mod, it does not
ask again before the time. This protects services that limit the number of requests.

**Several blocks.** You can show several blocks. Each block has its own timers, its own cat (it counts
only its `agents`) and its own `usage`. Blocks that have the same service or command share the answer.

**The size.** The block of the layout is 72 pixels high. It has room for three rows, and one of them can
be a bar. A block with more needs more room: change `size.px` of the block in a layout of your own.

### Your own cats

The cats of the mod are in `mods/status-block/cats/<name>/`. Your own cat is a folder
`cats/<name>/` in the folder of the app. A cat of yours replaces a cat of the mod that has the same name.
A cat has three frames at least:

| Frame | When it shows |
|-------|---------------|
| `up` | Nobody works |
| `left`, `right` | A paw is down: an agent works. The two frames change |

More frames are optional: `left2` and `right2` (the hit of a paw), `both` and `both2` (both paws down,
and their hit), `rest` (the cat at rest, with open eyes; it blinks with `both`). A cat without the
frames of a mode gets the nearest mode that it has. A frame of the type `svg` takes the color of the
theme. A frame of the type `png`, `jpg`, `gif` or `webp` shows as it is. An animated GIF or WebP shows only
its first frame. A cat is drawn at 60 x 40. A file `cat.json` with `{ "width": N, "height": N }` gives
another size, up to 160 x 80.

## The services

The block shows a service only while you use it: an agent of it is open in herdr-app, or was open in the
last 24 hours, or Pi used it in the last 24 hours. The block does not ask a service that is not shown.

| Service | In use when | The numbers come from | The login |
|---------|-------------|-----------------------|-----------|
| `claude` | Claude Code is open, or Pi uses `anthropic` | The endpoint of the usage screen of Claude Code | Claude Code (the Keychain, or `~/.claude/.credentials.json` on Linux), then Pi |
| `codex` | Codex is open, or Pi uses `openai-codex` | Codex itself: `codex app-server` | Codex reads its own |
| `deepseek` | Pi uses `deepseek` | The [public endpoint](https://api-docs.deepseek.com/api/get-user-balance) for the balance | The API key of Pi |

**Where the block asks.** If an agent is open on this computer, the block asks here. If it is open only on
another machine of herdr-core, the script runs on that machine, because the agent keeps its login valid
there. The machine needs `jq` and `curl`, but no copy of this repository. Only the numbers come back. If
that machine does not answer, the block asks here.

**Pi.** herdr-app sees that an agent is Pi, but not which provider it uses. The block reads the names of
the providers from the session files of Pi (`~/.pi/agent/sessions`) on this computer. It also counts
subagent answers saved in the parent session. It does not know the providers of Pi on another machine.

**The logins.** The scripts read a login that is already there. They never renew it, because that would log
the agent out. A login goes only to its own service, on the standard input of `curl`. The scripts never
print it, and the mod never sees it. If the block says that there is no valid login, start the agent.

**The endpoint of Claude is not a public API.** It can change or stop at any time. The service answers with
HTTP 429 when it is asked too often: do not set `usage.every` to a low value.

An account without limits, such as an API key in Codex, has no row.

### A second Claude account

`mods/status-block/usage/claude-usage.sh [KEYCHAIN_SERVICE]` reads only the login in the Keychain record
that you name. Use it as `usage.command` in a block of its own:

```json
"usage": { "title": "Work", "command": ["mods/status-block/usage/claude-usage.sh", "<record>"] }
```

## Usage scripts

For another service, write a script and name it in `usage.command`. A usage script is any program that prints JSON on its standard output and exits with 0. If it fails,
it exits with another code and writes the reason on its standard error. The last line is the reason that
the block shows.

The answer is one object with a list of meters:

```json
{
  "meters": [
    {
      "label": "5 hours",
      "used": 37,
      "limit": 100,
      "unit": "%",
      "period": { "start": "2026-12-16T10:00:00Z", "end": "2026-12-16T15:00:00Z" }
    },
    { "label": "week", "left": 80, "unit": "%" }
  ]
}
```

One meter can also be the answer itself: `{ "used": 1234, "limit": 5000, "exponent": 2, "unit": "USD" }`.

| Field | Meaning |
|-------|---------|
| `used`, `limit` | Numbers. The meter is a bar. `limit` is more than 0. A `used` above `limit` is shown as it is |
| `left` | A number, in place of `used` and `limit`. The meter is a text. All the texts of a script share one row, in the order of the list |
| `label` | The text over a bar, and the name of a text in the tooltip. Default: `usage.title` |
| `exponent` | The numbers are in units of 10 to the power of minus `exponent`. For `1234`, `2` and `USD`, the block shows `$12.34`. Default 0 |
| `unit` | The text after the numbers, for example `USD` or `%`. `currency` is read as the same field |
| `period` | `start` and `end` as ISO 8601 times. For a bar, the taller segment is the part of the period that is gone. For a text, the block shows the time to `end` |

A meter can be a monthly spend, a window of five hours, a week, or a percent. The script decides.
The block only draws what the script says.

If the answer is not JSON, has no meter, or has a meter with wrong numbers, the block treats it as an
error.

## Limits

- A key of the mod works only while the column is shown.
- The mod never calls `space.move`. The layout `main` of the app moves the spaces itself, and the two
  would fight.
- `space.new` does not expand `~`. For that reason `tasks.new_home` takes the home folder from the app. For a space on another
  machine it asks that machine for its home folder (`pwd` through herdr-core) and shows a notification if the machine does not answer.
- lazygit 0.67.0 draws its commit graph with the characters U+F5D0 to U+F60D when the terminal says
  that it is Ghostty. herdr-app says so and does not draw them, so the graph shows boxes.
- Every new frame of the cat draws the window again. Each frame costs processor time, so the cat has
  a block of its own, and the column does not draw again at each frame.

## Tests

```sh
node tests/tasks-model.test.mjs     # the groups, the marks, the jump keys
node tests/status-model.test.mjs    # the settings, the cats, the usage answer
node tests/usage.test.mjs           # fake usage scripts and the scripts of the services (needs jq)
```

Check a mod in the app with `herdr-app check mods/<name>`. Run it on a copy of the folder, because the
check writes `gpui-kit.d.ts` and `jsconfig.json` into it.

## Licenses

The code is under the MIT license (`LICENSE`).

The frames of the cat `pixel-right` come from the bitmaps of
[zmk-dongle-display-view](https://github.com/mctechnology17/zmk-dongle-display-view), which is under the
MIT license. The notice and the changes are in `NOTE.md` in the folder of the cat.

## HTML pages and webrev

`tools/html-overlay/herdr-html` shows a local HTML file over one tab: the tab of the terminal it runs
in, so an agent can ask something and get the answer back. The page covers that tab only; the column,
the other tabs and the spaces stay usable, and the terminal under it keeps its size and runs on.

This needs a herdr-app that is not released yet: overlays over a tab (`overlay.open`) and the web view
of [herdr-app#1787](https://github.com/herdrdev/herdr-app/pull/1787), with `"native_views": true` in
`settings.json`. macOS only. The rest of the layout works without it: in herdr-app 0.1.21, lazygit and
yazi open in a dialog over the window, one at a time.

A build with both, from the branch `native-web` of [this fork](https://github.com/Dimentium/herdr-app),
is in the cask `herdr-own` (signed and notarized). To install it, see
[Full setup of a Mac](#full-setup-of-a-mac-with-web-pages-and-webrev). For a new release
(`scripts/release-own` in the fork), change `version` and `sha256` in `Casks/herdr-own.rb`.

```sh
tools/html-overlay/herdr-html open --html page.html --js     # prints {"id", "result"}
tools/html-overlay/herdr-html wait <page-id>                 # {"outcome": "submitted", "value": ...}
tools/html-overlay/herdr-html state <page-id>
tools/html-overlay/herdr-html close <page-id>
```

- The page answers with requests relative to its own address:
  `fetch('submit', {method: 'POST', body: JSON.stringify(value)})` or
  `fetch('cancel', {method: 'POST'})`. Both close it.
- Its scripts run only with `--js`. It loads files only from the folder of `--cwd`. A clicked web link
  opens in the browser.
- One page per tab; a second is refused. `--target TERMINAL` takes the tab of another terminal,
  `--follow` shows the tab. A page over a hidden tab loads when the tab is shown.
- While it waits for an answer, its tab counts as blocked in the column, and `f12` goes to it. A page with
  `--close-keys` only shows something and does not ask for you.
- `Esc` is for the page. The keys that close a tab do nothing over it, so a half-written answer is not
  lost; `--close-keys` lets them close a page that only shows something.
- The size is `--size-percent` of the tab (95 by default) or `--width` and `--height` in px.

### From another machine

An agent on a machine that Herdr is connected to (`hc machine add`) uses the same commands, and the page
opens on the Mac over the tab of that agent. The machine needs Python 3.9 and the folder `tools/` of this
repository, for example a clone; it needs no herdr-app, no open port and no tunnel.

- `open` leaves the page in a folder of the machine and puts the label `tasks.page` with that folder on
  the terminal of the agent. The column looks for the label each second, so the layout `tasks` must be
  shown. It fetches the page, shows it, and writes the answer back over the connection of Herdr.
- When the connection is lost, the page stays open and tells that the answer was not sent; send it again
  later. After a restart of Herdr, a page without an answer opens again by itself.
- When the page can not be shown (no tab shows the terminal, or this herdr-app has no overlays over a
  tab), the agent gets an error and does not wait.
- `--cwd` is refused there: only the page itself is fetched. Put pictures and styles into it as `data:`.

### webrev

`tools/webrev/` is an adaptation of agterm's `annotate-document` cookbook (see `NOTICE.md`): it
shows a markdown, text or HTML file this way and returns the annotations to the agent. It finds
`herdr-html` next to it in the repository; to use another one, put it on `PATH` or set `HERDR_HTML`.

```sh
tools/webrev/scripts/webrev.py review docs/plan.md --output /tmp/webrev-result
tools/webrev/scripts/webrev.py review page.html --render
tools/webrev/scripts/webrev.py result <page-id>
tools/webrev/scripts/webrev.py wait <page-id>
```

To give the agents the skill, see step 4 of
[Full setup of a Mac](#full-setup-of-a-mac-with-web-pages-and-webrev).

Notes that were not sent are kept: the same document opened again shows them, also after a restart of
Herdr. A changed document starts clean.

Tests: `python3 tests/herdr_html_test.py` and `python3 tests/webrev_test.py`.
