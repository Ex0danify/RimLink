# Recording the official app (Windows testers)

RimLink needs to see what the official Fanatec app does with real hardware. The capture tool
only watches: on its own it sends nothing to your devices and changes nothing.

**You will change settings, though.** Many steps ask you to change something in the official app
or on the wheel base (clutch bite point, LED colours, vibration strength, profiles, tuning values).
The tool does not put anything back. Before you start:

- back up the folder `%PUBLIC%\Fanatec\OneFanatec` (app settings and profiles),
- write down or photograph your tuning menu and other values you care about: the backup may not
  cover what is stored on the device itself.

## You need

- Windows with the Fanatec app **1.7.2.3** installed and working.
- [Python 3.14](https://www.python.org/downloads/) (3.12 or newer works). The first start downloads the
  libraries the tool needs (paho-mqtt, dpkt, PyYAML, rich) into a `.venv` folder next to it, so it needs
  an internet connection once and can take a few minutes. The window shows what it is doing.
- This repository.
- Optional but very helpful: [USBPcap](https://desowin.org/usbpcap/) (reboot after installing).
  It records the bytes sent to the wheel. USB capture sees **every** device on a hub, keyboards
  included: the tool keeps only Fanatec devices and drops everything else as it arrives, so
  nothing of your other devices is saved. Don't run Wireshark or USBPcapCMD yourself during the
  session: a hub can be recorded by one program only, and the tool then cannot record it.

## Run

1. Start the Fanatec app.
2. Double-click `capture.bat`. With USBPcap: right-click it, "Run as administrator".
3. With USBPcap, the tool first checks that it can see the wheel base, so have the base plugged in
   and switched on. If the check fails it tells you why; see "If the USB check fails" below.
4. **Required:** in the Fanatec app open Settings, then LOG SETTINGS, and tick
   SELECT ALL. Without this the app logs next to nothing. **Set it back when you are done** (untick,
   or DEFAULT LOG SETTINGS): the app's log files grow quickly while everything is on.
5. Follow the prompts. Each step tells you what to do in the official app.
   - `s` skips a step, `q` finishes and saves. You can stop at any time.
   - Ordinary setting changes start with Enter. Steps marked as changing stored settings (tuning
     values, profiles, calibration modes) need you to type `yes`, steps that move the motor `move`.
     Skip anything you don't want changed.
   - You don't need every part of the hardware: answer `n` to sections that don't apply.

To run only some sections: `capture.bat --sessions A,B,E` (list them with `capture.bat
--list`). A first run of `A,C,E` takes the least effort and is already useful.

**Never update firmware during a session.** Decline every update prompt, and don't open the
firmware page of the app: that alone starts the firmware updater.

### If the USB check fails

The tool lists each USB hub and what went wrong there. Most often:

- Another program is recording a hub: close Wireshark and every USBPcapCMD window, press Enter.
- The base's USB controller is not visible to USBPcap: plug the base into another USB port,
  directly on the computer and not through a hub, then press Enter.
- Some USB controllers need this once: open an administrator prompt, run
  `"C:\Program Files\USBPcap\USBPcapCMD.exe" -I`, restart Windows, and start the tool again.
  It briefly restarts the USB controllers it changes (keyboard and mouse included).

`n` carries on without USB; the rest of the session is still useful.

## Share

The result is `captures\rimlink-capture-<date>.zip`. Open it and look before you share it:

- `mqtt.jsonl`: the app's internal messages, which can include your list of games and profiles
- `logs/`: lines the app logged during the session
- `hid.jsonl`: bytes to and from Fanatec devices
- `manifest.json`, `steps.jsonl`: versions, your hardware and your answers

User and computer names, serial numbers, mail and LAN addresses are replaced automatically, but
no automatic filter is perfect. Attach the zip to a GitHub issue when you are happy with it.

## All steps

This is everything the tool can ask you to do, so you can decide beforehand what to skip.
**ordinary** steps start with Enter, **stored** steps need `yes`, **motor** steps need `move`,
**optional** steps only appear with `--include-optional` and need `yes`. With USB recording there
are two more steps before the sections: the automatic USB check, and setting the clutch bite point
to 37 (needs `yes`), which tells you whether the app's commands to the base are recorded.

At `[wait 30 s]` the tool counts down by itself, beeps and carries on; Ctrl+C stops only that wait.
Do what is written before it first, then press Enter to start the countdown.
A step that is nothing but a wait starts on its own: don't touch anything.

<!-- tools/gen_sessions.py builds the tool's step list from the tables below. Describe only what the
     tester does and sees. Keep step ids! Several questions in one cell: separate them with <br>. -->

### A. Attach and startup

Start with the app and its services running and the wheel base UNPLUGGED.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| A-01 | ordinary | Plug in the wheel base with your rim attached and power it on [wait 60 s] |  |
| A-02 | ordinary | Open the Fanatec app on the Home page and stay there [wait 30 s] |  |
| A-03 | ordinary | Visit each page in the app's navigation once, except the firmware page |  |
| A-04 | ordinary | [wait 60 s] |  |
| A-05 | optional | CSW V2 base only: switch the CSW V2 compatibility setting and replug the base |  |

### B. Tuning menu

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| B-01 | ordinary | Open the wheel base tuning page |  |
| B-02 | ordinary | Switch between standard and advanced mode |  |
| B-03 | ordinary | Select setup slot 2 (and slot 6 or 7 if shown) |  |
| B-04 | stored | Change FFB once, then set it back (note the old value first) |  |
| B-05 | stored | Each other slider, one at a time: to minimum, to maximum, then back |  |
| B-06 | ordinary | On the base's own tuning menu set SEN to AUT, then press Refresh in the app |  |
| B-07 | ordinary | Change FF, FOR or FFS on the base itself |  |
| B-08 | stored | Load the recommended force feedback profile of a game that uses SEN 1080 |  |
| B-09 | stored | Press the tuning reset button (your tuning values are lost) |  |

### C. Steering wheel settings

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| C-01 | ordinary | Set the clutch bite point to 50, then to 100 |  |
| C-02 | ordinary | Set the multi position switch mode to Constant, then select each other mode once |  |
| C-03 | ordinary | Select each clutch paddle mode and pull both paddles in each |  |
| C-04 | stored | Switch the rev stripe on and off twice |  |
| C-05 | ordinary | Switch button illumination off and on, if the app offers it |  |

### D. Inputs and mouse emulation

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| D-01 | ordinary | Open the Home page, then turn the wheel slowly: full left, centre, full right |  |
| D-02 | ordinary | On the function test page press each rim button and rotary once | Which buttons and rotaries did you press, in which order? |
| D-03 | ordinary | Press brake, throttle and clutch fully, one at a time | Did the app's bars follow all three pedals? |
| D-04 | ordinary | Switch mouse emulation on, use each mapped control once, move the stick, switch it off |  |

### E. LEDs

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| E-01 | ordinary | Run the rev LED, flag LED and button LED tests | Which LEDs lit up, in which colours and order? |
| E-02 | stored | Set button LED 1 to green and the others off, then apply or save | Which button LED turned green? |
| E-03 | ordinary | Set LED brightness to 50 % |  |
| E-04 | ordinary | Set the button colour to orange (255, 165, 0), with brightness 100 and then 50 | Did the buttons look orange? Did 50 % look dimmer? |
| E-05 | ordinary | Set a constant yellow rev LED colour | Which colour did the rev LEDs show? |
| E-06 | ordinary | Switch global LED output off [wait 30 s] Switch global LED output on again | Did the LEDs go dark, or keep their last state? |
| E-07 | ordinary | With no game running, open the LED status in the app |  |
| E-08 | ordinary | Set the pit limiter flag interval to 500 ms |  |

### F. 7-segment / OLED display

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| F-01 | ordinary | Press the display test button on the function test page | What did the display show? |
| F-02 | ordinary | In the display settings change the speed and gear priorities, then set both back as they were |  |

### G. ITM pages

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| G-01 | ordinary | On the ITM tab select each of the 5 pages, then switch analysis on and off |  |
| G-02 | ordinary | Step through the ITM pages with the tuning button on the device |  |
| G-03 | ordinary | Go to the Legacy page on the ITM display and back |  |
| G-04 | ordinary | ITM broadcast: enable it, change the port, connect a second device if you can, disable it |  |

### H. Vibration and rumble

The motors in the rim or pedals will vibrate.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| H-01 | ordinary | On the vibration page move each slider once, then to both ends |  |
| H-02 | ordinary | Press the rim and pedal rumble test buttons | Which motor vibrated (rim left/right, which pedal)? |

### I. Motor steps

THE WHEEL WILL MOVE. Clamp the base down, hands and cables off the rim, someone at the power switch, force feedback at 20.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| I-01 | motor | On the FFB test page start and then stop each effect | What did you feel for each effect? |
| I-02 | motor | Play the FullForce test and stop it by pulling a paddle |  |
| I-03 | motor | Dynamic FFB: speed sensitive only, threshold 20, range 50. Play the demo above 100 km/h while holding the wheel centred | Could you feel any damping or centring force? |

### J. Game telemetry

Needs one game (for example Assetto Corsa) or the app's telemetry demo.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| J-01 | ordinary | Play, pause and stop the telemetry demo |  |
| J-02 | ordinary | Start the game and drive one lap: full rev range, rev limiter, pit lane | Did the rev LEDs work while driving?<br>Did the flag LEDs work?<br>What did the display show while driving, and near the rev limiter? |
| J-03 | ordinary | Restart the Fanatec service, keep the app closed, then drive and shift once | What did the rev LEDs do on the first shift? |
| J-04 | ordinary | With engine vibration on, hit the rev limiter repeatedly |  |
| J-05 | ordinary | Quit the game [wait 30 s] |  |
| J-06 | ordinary | [wait 600 s after J-02] Trigger a flag or the rev LEDs again (restart the game if needed) |  |

### K. Profiles

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| K-01 | ordinary | Mark a game as favourite, hide one, refresh, and add a custom game named My Sim |  |
| K-02 | stored | Create a profile named GT3 wet: save, load, rename, delete it |  |
| K-03 | ordinary | Export one profile, import it again and open its summary |  |
| K-04 | stored | Change SEN on the base, then save a profile that includes the tuning menu |  |
| K-05 | stored | While driving a car that has a bound profile, load another profile by hand [wait 30 s] Save | Did your manually chosen profile stay loaded? |
| K-06 | ordinary | Change one app setting and the units |  |

### L. Rim swap

Needs a second rim.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| L-01 | ordinary | With the steering wheel page open, take the rim off [wait 10 s] |  |
| L-02 | ordinary | Attach the second rim [wait 20 s] Run the LED tests again | Which LEDs does the second rim have, and did they light up? |

### M. Detach and service stop

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| M-01 | ordinary | Unplug the pedals from the base and plug them back in |  |
| M-02 | ordinary | With the app on Home, unplug the base [wait 10 s] Plug it in and start the game | Did the LEDs work in the game after replugging? |
| M-03 | ordinary | Switch the base to console mode and back |  |
| M-04 | ordinary | Stop the Fanatec service in Windows Services and start it; then end its process in Task Manager |  |

### S2. USB pedals, shifter, handbrake

Only with USB pedals, shifter or handbrake. Keep them unplugged until the first step.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| P-01 | ordinary | Plug in the USB pedals (and adapter) |  |
| P-02 | stored | Set the brake force slider to 30, then to 100 |  |
| P-03 | stored | Switch manual pedal calibration on, set the throttle and brake end points, switch it off |  |
| P-04 | stored | Set handbrake minimum and maximum and open the shifter page (don't run the gear wizard unless you want to) |  |
| P-05 | ordinary | Run the pedal vibration test |  |

### S3. Podium pedals

Only with Podium Pedals. Keep them unplugged until the first step.

| step | kind | what you do | we ask afterwards |
|---|---|---|---|
| Q-01 | ordinary | Open the pedals page and expand each card |  |
| Q-02 | stored | Set brake force to 60 and select clutch curve 3 |  |
| Q-03 | stored | Save a custom pedal curve |  |
| Q-04 | stored | Run the end stop adjustment to the end, then start it again and cancel (NOT factory calibration) |  |
| Q-05 | optional | Reset the pedal settings to factory defaults (your pedal settings are lost) |  |

## Developers

```sh
pip install -e '.[test]'            # in a virtual environment
rimlink bundle show capture.zip   # what is in a bundle
python3 tools/gen_sessions.py     # after changing the step tables above
python3 -m pytest                 # tests/test_mqtt.py needs mosquitto installed
```
