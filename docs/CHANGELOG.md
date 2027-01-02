# Changelog

### 2.0.0-rc.2 • Rating and match uploads

- The macOS and Windows uninstallers exit after successful removal without asking for another keypress. Errors stay visible.
- Use Elo when both players have positive Elo. Otherwise send both players’ ladder points, including zero in ranked matches. Matches starting at zero also receive post-match point updates.
- Restore the tracker label, name source, season, seat, schema version and abbreviated ending flag.
- With ratings enabled, capture your final Elo or your final points and point change for ranked games. A delayed refresh can update a completed match once. Previous delivery receipts stay final.

### 2.0.0-rc.1 • Desktop release candidate

- Split setup into Game, Recording, Sharing, Startup and Review. Go back to revise choices before finishing setup.
- Added **Quit Tracker** below **Settings** in the Windows tray and macOS menu bar. Match settings and Startup & updates have separate tabs. Uninstall is available from either tab and the downloaded uninstallers remain available for recovery.
- Preserved the installation ID for the same HTTPS destination on 1.x upgrades. Setup preselects sharing and all fields on every install, including upgrades and reinstalls.

- Added Windows tray and macOS menu bar controls with dark mode, setup warnings and separate recording and sharing settings.
- Added three recording and sharing options for each HTTPS destination. Saving a Battle Log selection applies it without another checkbox. Ratings use paired Elo or ladder points, and one deck switch covers cards and stats. Older partial deck selections remain available.
- Restored queue, format, game version and capture method at match start and finish so Dialga can label Casual games even without ratings. The final update includes the available end reason and, with Battle Log sharing, battle stats for matches with known results.
- Sharing includes both display names and match timing, then the result when available. Clearing the last Share box switches sharing off. Setup preselects daily update checks on both fresh installs and reinstalls.
- Added upgrade checks, startup verification, local rollback for game file changes, and automatic repair after supported game updates. Errors use local status and OS notifications.
- Preserved 1.x history. Sharing requires review when moving from 1.x. Removed the season rank hook and separate account fields from new submissions.
- Fixed the first Match settings window staying hidden after Windows setup.
- Test the default receiver, live game updates, sign-in and macOS signing before general distribution.

### v1.0.1 - macOS Keychain fix

Fixed unnecessary macOS Keychain prompts on repeat installations. The installer now keeps the game's valid signature when the tracker files are unchanged. macOS may still ask for access after a first install or game update.

### v1.0.0 - First open-source release

Records ranked Pokémon TCG Live matches from inside the client and sends them to a
leaderboard server - dialga.org by default, or your own.

- Runs in the background at login on Windows and macOS. No interface, nothing to open.
- Records both players, ratings and ladder points, your own decklist and its record, the
  result and end-of-match stats, the battle log, and your standing after each match.
- Sends each match at start and again at end; resubmission is idempotent.
- Puts itself back after a game update - at the update itself, or within a couple of minutes
  of the game closing - and opens an alert page only when it cannot.
- Installing replaces any other build of this tracker already in the game, and the watcher
  any other build registered, so two never run side by side.
- `analysis/submit.py --off` stops sending and keeps recording.
