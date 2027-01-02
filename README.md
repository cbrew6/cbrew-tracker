# cbrew Tracker 2.0.0-rc.2

An unofficial desktop tracker for Pokémon TCG Live on Windows and macOS. This is a release candidate for testing.

**Account risk** · This tracker modifies the game in violation of its [Terms of Use](https://www.pokemon.com/us/legal/terms-of-use/). You could lose access to your account. Setup requires you to acknowledge that risk. The acknowledgement gives the tracker your consent and does not change the game's rules. On macOS setup also changes the game's code signature, which can cause Keychain prompts.

## Install or upgrade

1. Extract the whole ZIP to a writable folder. Use the same computer account you used for the old version. You can upgrade directly from 1.0.1.
2. On Windows x64, open **Install-Windows.cmd**. On macOS 12 or later, open **Install-macOS.command**. The Mac package targets Intel and Apple silicon. Setup downloads the desktop libraries on first use. It needs 64-bit Python 3.9 through 3.13. Windows can fetch a private copy. On Mac, setup explains how to get Python if needed.
3. Use **Next** to move through setup. Check the game folder and review the warning. Choose what to record on this device, then what to share with each destination. For an offline test, turn off **Enable sharing** on the Sharing page and **Check for tracker updates daily** on the Startup page.
4. Review your settings. Use **Back** to make changes or choose **Finish setup** to apply them. If the game or its updater is running, close it normally. Setup waits and continues automatically. An older tracker may keep working under its old settings until the upgrade proceeds.
5. Wait for startup confirmation. Open the amber icon by the Windows clock or in the macOS menu bar. Launch the game normally.

Setup replaces recognized older tracker registrations and installs the background program in your home folder. It preserves match history. Every install, upgrade and reinstall starts with **Enable sharing** on and all recording and sharing fields selected for enabled destinations. If none are enabled, setup proposes Dialga. Review the destinations and selected fields before finishing. You can turn sharing off or choose fewer fields. Canceling leaves the current settings unchanged. The original destination keeps its valid installation ID, and new destinations receive separate IDs.

## Control what leaves the device

**Record** controls new local data. **Share** controls what each destination receives. If you add multiple destinations, select **Edit fields** to choose which one to edit. Fresh installations start with every field selected and [dialga.org](https://dialga.org) as the destination. No new tracker settings take effect until you finish setup. You can add, disable or remove HTTPS destinations. Choose **Finish setup** or **Save changes** to apply the selected fields for each recipient.

| Choice | What it includes |
| --- | --- |
| Battle Log | The full log, including usernames and card draws, and available battle stats. These include who went first, turns, prizes, cards played, knockouts, damage, coin flips won and MVP cards. The tracker sends the full log only when the result is known. It can reveal cards even with deck sharing off. |
| Both Players’ Ratings | Elo when both players have positive Elo. Otherwise, both players’ ladder points when available. Zero points count in ranked matches. Ranked matches can include your final Elo or, for points matches, your final points and point change. |
| Deck Info and Stats | Your cards, quantities, deck name, wins, losses, source and edit count when available. |

Sharing includes basic match information with each selected option. Clearing the last Share box turns **Enable sharing** off. You can select a Share box to turn it back on. With no options selected, the tracker sends nothing. Clearing the choices for one destination leaves other destinations alone. Save to apply your changes. To stop recording, clear all three Record boxes too.

A dash in the deck row means an older choice still covers only cards or only deck details. Click once to clear it, then again to include both. Record both before sharing both.

The tracker records both players’ display names, the queue (such as Casual or Ranked) and the format (such as Standard or Expanded) with each match. It uses a match ID, timestamps, game version and a salted local player identifier to organize recordings. Sharing binds to the first observed profile after enabling it. Other profiles stay local. Each destination receives the tracker version and its own persistent random installation key. A server also sees your IP address. Recipients control how they store or publish what you send.

When you share **any option**, each enabled destination receives both display names, the source of your name, queue, format, season, player seat, game version, capture method, schema version, match ID, start time and its selected data as available when play begins. When play ends, the tracker updates the same entry with the end time, duration, result, end reason, whether the ending was abbreviated and available selected fields. If the game refreshes your ranked standing within two minutes and before the next match, ratings sharing can send one more update to the same entry. Duration comes from the game timer when available, otherwise from the event timestamps. Results and end reasons are included when the game reports them, even when you leave the battle log unchecked.

Dialga shows **Unfinished** until it receives a result. Some abbreviated endings have no reported winner and can keep that label after the end update arrives. Use **All profiles** to see unnamed submissions.

Only matches that begin after you save these choices are eligible. Each destination retries independently. Changing its permissions starts a new sharing window. Earlier matches and unsent matches from a previous window stay local. Turning off sharing cannot recall a request already in flight or erase data a server received. Stopping sharing mid-match can leave an unfinished entry on Dialga.

Open **Settings** from the Windows tray or macOS menu bar. Under **Match settings**, turn off **Enable sharing** to keep recording locally or clear the Record boxes to stop recording. Choose **Save changes**. If an older version left recording paused, use the resume checkbox here to start it again.

Choose **Quit Tracker** from the Windows tray or macOS menu bar to stop the desktop app. You can also quit from **Startup & updates** in Settings. Reopen **cbrew Tracker** from the Windows Start menu or **Settings-macOS.command** from the extracted folder. **Start when I sign in** is on by default under **Startup & updates**. If disabled, the login helper exits immediately. Removing the game modification requires uninstalling.

## Updates and troubleshooting

The desktop app checks the game installation about every two minutes. It tries to restore missing tracker files from a local copy after game updates, once the game and updater have closed. On supported updates it also attempts repair before the game reopens. If a game change breaks compatibility, recording may stop until a tracker update is available.

**Settings → Startup & updates → Check now** asks GitHub for the latest stable tracker release. Setup preselects daily checks, including on upgrades and reinstalls. You can uncheck the box under **Startup & updates** before finishing setup or change it later in Settings. While the tracker runs, it checks about once every 24 hours when enabled. It notifies you of newer versions. You download and install updates yourself.

* If the icon is missing, reopen the tracker. If it still fails, close the game and rerun setup from the extracted ZIP. This also restores startup registration if setup was interrupted.
* If the game moved, run setup with the new path using `scripts/install.ps1 -GamePath "<game folder>"` or `scripts/install.sh --game-path "<game.app>"`.
* If sharing says **Retry pending**, check the destination and your connection. Other destinations can still work.
* For help, open **Startup & updates** and choose **Preview support report**. It includes the tracker version, OS platform, Python version and status. Review it before using **Copy support report**. Keep your full logs, keys and match database private.

## Uninstall

1. Open **Settings** from the Windows tray or macOS menu bar and choose **Uninstall tracker…** at the top right. Check the game folder and confirm **Uninstall**.
2. Close the game and its updater normally. You can cancel while waiting. Once removal begins, keep the game closed until the tracker reports that removal finished.
3. Choose **Close**. The uninstaller removes recognized tracker files from the game, login entries, installed scripts and automatic repair copies. On Mac, reinstall the official game to restore its original publisher signature.

If you already removed the game, choose **Remove desktop tracker**. If you moved the game, run setup at the new location first so the uninstaller can find its files. If the tracker will not start, close the game and run **Uninstall-Windows.cmd** or **Uninstall-macOS.command** from the extracted ZIP.

Your local history, logs, settings, keys and cached runtimes remain in `%USERPROFILE%\.ptcgl-tracker` on Windows or `~/.ptcgl-tracker` on Mac. Back up what you want to keep before deleting that folder after uninstall. Uninstalling cannot erase data already sent to servers.

Upgrade and uninstall leave downloaded ZIPs, extracted folders and their backups alone. After confirming the new version works, you can delete the old download and extracted copy if you no longer need anything in them. The installed tracker runs from your home folder.

## Receiver compatibility

The client posts JSON over HTTPS to `https://dialga.org/tracker/submit.php` or your chosen endpoint. The request carries `X-Tracker-Key`, `payload_version` 1, `client.version` and a `matches` array. Names are sent as `my_display_name` and `opponent_display_name`. The tracker repeats your display name in `account.display_name` for the installation label. Game account IDs and the local profile hash stay on the device.

Respond with HTTP 200 and `{"ok":true}`. If present, `accepted` and `projected` must equal the batch size and `skipped` must be zero. Update existing rows by installation key and match ID. All snapshots contain `match_id`, `started_at` and the selected fields available at that point. When available, each includes `gameplay_type`, `game_mode`, `client_version`, `capture_method`, `season_id`, `schema_version`, `my_name_source` and `i_am_player1`. A completed snapshot adds `ended_at` and the available result fields including `abbreviated`. It may arrive without a start. A late ranked refresh repeats the completed snapshot with `my_elo_after` for an Elo pair or the available `my_exp_after` and `exp_delta` for a ladder points pair. See [the local example](examples/receiver.py) and [the sender](analysis/submit.py). The example requires a separate HTTPS frontend for client use. Older command-line options to force uploads, verify a server or switch destinations have been retired. Use Settings to configure sharing.

## Build and test

The ZIP includes the compiled tracker and Harmony. For a source build, use a .NET SDK and references from your own game install. Keep the game's assemblies private.

```
python scripts/copy-game-libs.py "<path to the game>"
dotnet build mod/CbrewTracker -c Release -o mod/build
```

Copy the rebuilt CbrewTracker.dll into mod/dist before packaging. The installer builds automatically when the SDK and game references are present.

```
python -m unittest discover -s tests -v
dotnet run --project mod/tests/UpdaterHandoffTests -c Release
python scripts/package.py
```

Run the platform-specific tests on their respective operating systems. Packaging writes a ZIP and SHA-256 checksum to the local dist directory.

### Test sharing without playing a match

Run these from the project root. Both checks use synthetic data and temporary profiles. The checkbox test requires PySide6.

```
python -m unittest discover -s tests -p test_desktop_ui.py -k all_share_checkbox -v
python -m unittest discover -s tests -p test_sharing_matrix.py -v
```

The first check tries all eight Share selections and verifies the saved settings. Turn off sharing to save an empty selection.

The second check tries all 27 combinations of off, record only, and record and share across the three options. It also covers 243 combinations from older profiles. It checks the local recording flags and exact opening and final requests against the example receiver, including repeat polls. It verifies that local-only settings send nothing and invalid settings are rejected.

Run `python -m unittest discover -s tests -p test_dialga_fields.py` to check delayed ratings and compare the sender against Dialga’s PHP projection. The field comparison looks for a sibling `ptcgl-tracker-server` checkout or the path set in `DIALGA_SERVER`. It skips the comparison if neither is available.

From a Windows source checkout, you can repeat the second check against a local copy of Dialga's PHP endpoint and schema. Supply the server checkout, a portable MariaDB bin directory and PHP CGI with mbstring and pdo_mysql.

```powershell
python tests/check_dialga_windows.py --server ..\ptcgl-tracker-server --bin C:\MariaDB\bin --php C:\php\php-cgi.exe
```

The runner creates a temporary database on loopback and checks the stored fields after each submission. It uses generated credentials and never contacts the live site.

## License

See [LICENSE](LICENSE), [third-party notices](THIRD-PARTY-NOTICES.md) and the [changelog](docs/CHANGELOG.md).
