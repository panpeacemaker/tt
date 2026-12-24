# tt

A small command-line client for the [Kimai](https://www.kimai.org/) time tracker. I use it to start and stop
timers from the terminal, and my coding agents use it to book the time they spend on a task.

It is one Python file with no dependencies outside the standard library.

## What you need

- Python 3.11 or newer on Linux or macOS (tt uses `fcntl`, so it does not run on Windows)
- The Bitwarden CLI (`bw`), logged in and unlocked. `tt login` reads the API token from your vault once and
  caches it.
- A Kimai API token
- Optional: [tea](https://gitea.com/gitea/tea) for `tt pr`. It expects the repo in `~/git/DIR` with a Forgejo or
  Gitea `origin` remote that tea can reach.
- Optional: T3 Code for `tt settle` and the thread tracking. tt looks for it at `~/.local/bin/t3` and reads
  `~/.t3/userdata/statev2.sqlite`.

## Setup

Put `tt` somewhere on your `PATH`, then create `~/.config/tt/config.json` (or `$XDG_CONFIG_HOME/tt/config.json`):

```json
{
  "url": "https://kimai.example.com/api",
  "bitwarden_item": "kimai-token",
  "cloudflare_item": "kimai-cloudflare",
  "default_activity": "Development",
  "default_project": "General",
  "dir_customer": {
    "example-repo": "example-customer",
    "website": "example-customer/Website"
  }
}
```

- `url`, `bitwarden_item` and `default_activity` are required. tt tells you which key is missing. The `url`
  must use https, except for localhost, and tt does not follow redirects.
- `bitwarden_item` needs a custom field `kimai_api_token` with your Kimai API token.
- `cloudflare_item` is only for a Kimai behind Cloudflare Access. That item needs the fields
  `CF-Access-Client-Id` and `CF-Access-Client-Secret`. Leave the key out and tt sends no Cloudflare headers.
- `default_project` is the project picked when a customer has several and you don't name one. Without it,
  tt stops and lists the projects so you can name one.
- `dir_customer` maps a repo directory name to the "number" field of a Kimai customer (optionally
  `number/project`). Without an entry, tt uses the directory name minus a `.cz`, `.com`, `.it` or `.eu` ending.

Then run `tt login`. Run it again after you change `url` or the Bitwarden or Cloudflare items.

## Commands

```
  tt login                       cache credentials from Bitwarden (only bw call)
  tt start CUSTOMER [ACTIVITY] [DESCRIPTION...]
  tt stop [--id N] [--end END] [DESCRIPTION...]  stop a running timer (optionally set description)
                                 END: last work time, HH:MM (today), YYYY-MM-DDTHH:MM or +1h30m from begin
  tt cancel [--id N]             delete a running timer, nothing booked
                                 --id is needed only when several timers run (parallel agents)
  tt auto                        SessionStart hook: start the default activity for the repo in cwd unless a timer
                                 for the same project already runs or the Kimai limit of running timers is
                                 reached (TT_NOAUTO=1 skips)
  tt settle [--dry-run]          T3 settle script: ask the settled thread to book the timers it ran
                                 (tt auto/start record the T3CODE_THREAD_ID that runs each timer)
  tt log CUSTOMER ACTIVITY BEGIN END DESCRIPTION... [--tag T] [--nonbillable]
                                 BEGIN: HH:MM or YYYY-MM-DDTHH:MM; END: same or +90m / +1h30m
  tt pr DIR N [ACTIVITY] [--begin HH:MM] [--customer NAME]
                                 log finished task PR ~/git/DIR #N (created..now, title + URL)
  tt status [--statusbar]
  tt customers
```

Customer, project and activity names match on any unique part, and case and accents don't matter.

`tt log` and `tt pr` skip an entry when one between a day before its begin and its end already has the same
description, so running them twice books the time once.

Kimai limits how many timers one user can run at once and silently ends the oldest one when you start one more.
`tt auto` reads that limit and starts no timer when it is reached or when Kimai does not report it. A lock keeps
parallel `tt auto` runs on one machine within the limit. `tt start` does not check it.

`tt status` shows each running timer as customer/project, elapsed time and description. `tt status --statusbar`
prints one short line for a status bar. Start, stop and cancel also send
`RTMIN+13` to dwmblocks so the bar updates right away. If you don't run dwmblocks, nothing happens.

## Tests

`python3 -m unittest test_tt` runs a few offline checks. They never contact Kimai; one test uses a local
server.

## License

MIT, see [LICENSE](LICENSE).
