<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/rimlink-logo-dark.svg">
    <img src="assets/rimlink-logo-light.svg" alt="RimLink" width="360">
  </picture>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-under%20development-yellow" alt="Status: under development">
  <img src="https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white" alt="Python 3">
  <img src="https://img.shields.io/badge/Qt-6%20(PySide6)-41CD52?logo=qt&logoColor=white" alt="Qt 6 (PySide6)">
  <img src="https://img.shields.io/badge/vibecoded%20with-Claude-D97757?logo=claude&logoColor=white" alt="Vibecoded with Claude">
</p>

# RimLink

RimLink aims to bring the full Fanatec desktop experience to Linux: wheel base and rim
settings, the tuning menu, pedals, profiles, rev and flag LEDs, wheel displays and in-game
telemetry, as close to the official Windows app as possible.

It builds on the [hid-fanatecff](https://github.com/gotzl/hid-fanatecff) kernel driver,
which already handles force feedback and the basics. RimLink adds the rest as a native
Python and Qt 6 application. It isn't a wrapper around the Windows app, and it doesn't use
Wine.

## Status

**Under development.** There is an early preview that shows what your wheel does and lets you
change the tuning menu of the wheel base, which has been tried on real hardware. Before the first
change to a setup, RimLink saves its values so you can restore them.

To install it, [download RimLink](https://github.com/Ex0danify/RimLink/archive/refs/heads/master.zip),
unpack it, open a terminal in the folder and run

    bash setup.sh

It needs Python 3.12 or newer and offers to install Mosquitto if that is missing. RimLink then shows up
in your apps menu, and you can delete the download. The system check page tells you if the
[driver](https://github.com/gotzl/hid-fanatecff) or anything else is missing, and how to fix it.

    rimlink              # with a wheel base
    rimlink run --sim    # with a virtual one
    rimlink update       # get the latest version
    rimlink uninstall

Your button names and the backups of your wheel settings are in `~/.config/rimlink`. Updates never touch
them.

RimLink asks GitHub for a new version when it starts and shows a hint if there is one. You install it
with a click on the system check page.

The virtual one can pretend to be other hardware, for example

    rimlink run --sim --base csl-dd --rim "formula v2"
    rimlink run --sim --rim list    # all steering wheels

The buttons page shows what you press. You can name each button and click its place on the wheel.
Press Export to save the names of your steering wheel as a file. If you send it to us, everyone with
the same one gets them.

The rev LEDs page sets when each light of your steering wheel comes on, for all gears or each one, how
the lights flash and what they show in the pits. They cannot follow a game yet, but you can try them
with a slider for fake revs.

The monitor page shows what RimLink sends to the wheel base and what it answers. If something goes
wrong, open it and press Save to get a file you can attach to a bug report. To catch a problem while
it happens, press Record, do what causes it, type a note and press Mark when you see it, then press
Stop recording. `rimlink bundle timeline <file>` lists the actions, the game data and the bytes of
such a file in order.

## Help wanted: hardware captures

**On Linux** you can record what your wheel base, steering wheel and pedals report. Open the Record page,
pick what you have and follow the steps, or run

    rimlink record

It changes no settings on its own and only asks the wheel base to describe itself. Look at the file before
you attach it to a GitHub issue.

**On Windows**, the capture tool records what the official
app does while you follow its steps. The tool itself changes nothing, but many steps ask you to
change settings, so back them up first: see [docs/capture.md](docs/capture.md).

## Disclaimer

RimLink is an independent, unofficial project. It is not affiliated with, endorsed by or
supported by Fanatec or Endor AG. "Fanatec" is used only to describe hardware
compatibility; all trademarks belong to their owners. This repository contains no Fanatec
software, code or data.
