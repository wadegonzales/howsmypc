# howsmyPC (留守番, "the one who watches the house")

See whether your home PC is on, look at its screen, and control it from your phone or another computer.

## Set up

**On the PC (Windows 10 or 11)**

1. Unzip the folder anywhere.
2. Double-click `Install.bat`. It asks for a PC name and a password, and Windows asks for permission once.
   If SmartScreen warns you, choose *More info*, then *Run anyway*.
3. Install [Tailscale](https://tailscale.com/download/windows) and sign in.
4. Double-click `Connect phone.bat`. The first time, it shows a link where you turn on HTTPS. Then it prints your private address.

**On your phone**

1. Install Tailscale and sign in with the **same account**.
2. Open the address from step 4 and sign in with your password.
3. Add it to your Home Screen.

Open the address once while the PC is on. After that the page also opens when the PC is off, and tells you so.

**Before you rely on it:** Windows may put the PC to sleep while you're out, which makes it unreachable. To stop that, go to Settings > System > Power and set sleep to *Never* while plugged in.

## Controls

| | Phone | Computer |
|---|---|---|
| Click | Tap | Click |
| Right-click | Hold, then let go | Right-click |
| Drag | Hold, then move | Drag |
| Scroll | Two fingers up or down | Mouse wheel |
| Zoom | Pinch | Mouse wheel, with Control off |
| Move around when zoomed | One finger | Drag, with Control off |

The dashboard shows a small live picture of the screen while it's open. Tap it for the full view and control. On a phone the small picture updates once a second to save data, and it stops when you leave the page.

Control is off each time you open the screen, so you can't click something by accident.

## Alerts

Turn on *Tell me when the PC turns on* in the dashboard and follow the steps there. Alerts go through the free ntfy.sh service. They contain only the PC's name and the time. Anyone who knows your topic name could read them, so keep it to yourself.

## What it can't do

- **Turn on or wake the PC.** That needs another device at home that is always on.
- **Get past the lock screen or admin prompts.** Windows hides those from normal apps. If you lock or restart the PC, someone has to sign in there before you can see the screen again.
- **Control apps that run as administrator**, such as Task Manager on some PCs. You can see them but clicks are ignored.
- **Send sound or files.**

## Privacy and safety

- The app listens only on the PC itself. Tailscale carries it to devices on your account. Nothing is opened on your router.
- Never use `tailscale funnel` with it. That would put it on the public internet.
- After 5 wrong passwords, sign-in pauses, and the pause doubles with each further try.
- Nothing shows on the PC while the screen is being viewed, by design.
- Nothing on the screen is recorded or saved.
- Turning on HTTPS lists your PC's Tailscale name in public certificate records. The name is visible, but the PC isn't reachable from it.

## Changing things

- New password: `Change password.bat`. It signs out every device.
- Update: run `Install.bat` from the new folder. Your password and history stay.
- Remove: `Uninstall.bat`.
- Dashboard says the screen part isn't running? Run `Install.bat` again. It starts it, checks it, and shows the reason if it can't.
- Something wrong? Look in `%LOCALAPPDATA%\Rusuban\data` for `server.log` and `helper.log`.

## Files

```
app/server.py   starts with Windows; status, sign-in, dashboard
app/helper.py   runs once you're signed in; screen, mouse, keyboard
web/            the dashboard (plain HTML, CSS and JS)
windows/        installer scripts
```
