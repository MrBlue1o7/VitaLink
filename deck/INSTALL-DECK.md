# Vita Link 0.1 — Steam Deck install

Vita Link shows your PS Vita's screen full-screen on the Steam Deck (USB cable) and lets the Deck's
controls drive the Vita over Wi-Fi (vitacompanion). Nothing is installed system-wide: no root,
no pacman, no read-only changes. Everything lives in `~/VitaLink`, so SteamOS updates won't remove it.

You need: the Vita on and on the same Wi-Fi (vitacompanion running, as now), the Vita plugged into the
Deck with your USB-C hub + micro-USB cable, and `vitalink-0.1-x86_64.tar.gz`.

## Route A — Warpinator (no SSH)
1. On the PC, send `~/vitalink/dist-deck/vitalink-0.1-x86_64.tar.gz` to the Deck with Warpinator.
2. On the Deck in Desktop Mode, open **Konsole** and run:
   ```
   cd ~/Downloads/Warpinator
   tar xzf vitalink-0.1-x86_64.tar.gz
   ./VitaLink-0.1/install-deck.sh
   ```
3. Read the check lines it prints (SDL OK, Vita video, Vita commands).
4. Add it to Steam: **Steam > Games > Add a Non-Steam Game to My Library**, tick **Vita Link**, then
   **Add Selected Programs**.

## Route B — SSH from the PC (only if you've enabled sshd on the Deck)
On the PC (replace `steamdeck` with the Deck's IP if the name doesn't resolve):
```
scp ~/vitalink/dist-deck/vitalink-0.1-x86_64.tar.gz deck@steamdeck:~/Downloads/
ssh deck@steamdeck 'cd ~/Downloads && tar xzf vitalink-0.1-x86_64.tar.gz && ./VitaLink-0.1/install-deck.sh'
```
Then do step 4 above on the Deck (adding to Steam needs the Steam UI).

## Controller layout (important)
Launch Vita Link **through Steam** (Game Mode, or from your Steam library in Desktop Mode) so Steam gives
it a gamepad. In Vita Link's controller settings choose the template **Gamepad with Mouse Trackpad**:
- Right trackpad moves a yellow cursor; clicking it touches the Vita's front screen there.
- Optional: set Left trackpad click to **Right Mouse Click** = rear touch at the cursor.
If you start it from Konsole or the app menu outside Steam, Steam's desktop layout may turn buttons into
keys (B = Esc); Vita Link ignores Esc while a gamepad is connected, but the Steam route is better.

## Controls
| Deck | Vita |
|---|---|
| A / B / X / Y | Cross / Circle / Square / Triangle |
| L1 / R1 | L / R |
| D-pad, Start | D-pad, Start |
| Select (tap) | Select (sent when you let go) |
| Left / right stick | Left / right stick (deadzone 15%) |
| Touchscreen | Front touch (up to 3 fingers) |
| Trackpad click (mouse) | Front touch at cursor; right click = rear touch |
| L2 / R2 | Rear touch upper-left / upper-right (PS TV style) |
| L3 / R3 | Rear touch lower-left / lower-right |
| Select + X | PS button |
| Select + Y | Show / hide status overlay |
| Select + A | Sharp / smooth scaling |
| Hold Select + Start 1.5 s | Quit Vita Link |

Settings live in `~/VitaLink/vitalink.conf` (Vita IP, smooth or sharp). Last run log: `~/VitaLink/last-run.log`.

## Good to know
- While Vita Link is open it holds the Vita's command port; PC commands (`vitalink.sh`) wait until you quit.
- If a button ever seems stuck after a Wi-Fi drop, quit and reopen Vita Link (it sends "release all"), or from
  the PC: `~/vitalink/vitalink.sh cmd 'release all'`.
- Don't press the Vita's Power button: it sleeps and drops Wi-Fi. Its own screen stays dark while USB video
  streams (udcd_uvc_lcd_off) — that's normal.
