using System;
using HarmonyLib;
using CbrewTracker.Emit;
using MatchLogic;
using SharedSDKUtils;
using _Rainier.Scripts.BattleLog;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;

namespace CbrewTracker.Hooks
{
    /// <summary>
    /// Captures one record per match from the client's own match state.
    ///
    /// Three patches:
    ///   NetworkMatchController.OnMatchCreation()                  -> match_start
    ///   NetworkMatchController.StartVersusScene(PlayerDetails[])  -> match_start (direct)
    ///   EndGameHandler.LoadEndBattleScreen(...)                   -> match_end
    ///
    /// All three are read-only postfixes: they observe values the client has already
    /// computed and never influence what the game does with them.
    /// </summary>
    /// <remarks>
    /// The bare class-level [HarmonyPatch] is load-bearing. Harmony's class processor
    /// treats a type with no class-level annotation as "not a patch container" and returns
    /// without patching anything - silently, with no exception - however many method-level
    /// [HarmonyPatch] attributes it carries.
    /// </remarks>
    [HarmonyPatch]
    internal static class MatchHook
    {
        private static EventLog _events;

        // Carried from match start so the end record can be tied to the same match even
        // if currentMatch has already been torn down by the time results are shown.
        private static string _openMatchId;

        // Two hooks cover match start (see below) and both can fire for the same match,
        // so the first one to record wins and the other is ignored.
        private static string _lastRecordedMatchId;

        // Cache updates don't carry a match ID. Accept a refresh only just after
        // a ranked game that had ratings enabled at both ends.
        private static string _rankMatch;
        private static DateTime _rankUntil;
        private static bool _trackRank;
        public static bool UsesElo { get; private set; }
        public static string PendingRankMatch =>
            _rankMatch != null && DateTime.UtcNow <= _rankUntil && Capture().Contains("elo")
                ? _rankMatch : null;

        public static void RankRecorded(string matchId)
        {
            if (_rankMatch == matchId) _rankMatch = null;
        }

        private static string _dataDir;

        public static void Initialize(EventLog events, string dataDir)
        {
            _events = events;
            _dataDir = dataDir;
        }

        /// <summary>Player 1 is index 0. Mirrors EndGameHandler.GetWinningPlayerDetails.</summary>
        private static PlayerDetails Local(PlayerDetails[] players, bool isPlayer1) =>
            players[isPlayer1 ? 0 : 1];

        private static PlayerDetails Opponent(PlayerDetails[] players, bool isPlayer1) =>
            players[isPlayer1 ? 1 : 0];

        // Renewed by the tray. A crashed or stopped tracker must not keep recording.
        private static HashSet<string> _startedWith;
        private static HashSet<string> Capture()
        {
            try
            {
                var path = System.IO.Path.Combine(_dataDir, "capture.txt");
                var age = DateTime.UtcNow - System.IO.File.GetLastWriteTimeUtc(path);
                if (age.TotalSeconds >= -1 && age.TotalSeconds < 90)
                    return new HashSet<string>(System.IO.File.ReadAllText(path).Split(' '));
            }
            catch (Exception) { }
            return new HashSet<string>();
        }

        // Keep the two visible names, never the client's internal suffix.
        private static string DisplayName(string raw) =>
            string.IsNullOrEmpty(raw) ? null : raw.Split('{')[0];

        private static string DeckName(PlayerDetails p)
        {
            try { return p?.deckInfo?.deckName; }
            catch { return null; }
        }

        /// <summary>
        /// The key strings the server uses inside DeckInfo.ServerAuthoritativeMetadata.
        /// Taken from the game's own SERVER_METADATA_*_KEY constants where they are
        /// reachable, so a rename on their side turns into a miss we can see rather than
        /// a column that silently fills with nulls. The literals are only a fallback.
        /// </summary>
        private static readonly string WinsKey = MetadataKey("SERVER_METADATA_WINS_KEY", "wins");
        private static readonly string LossesKey = MetadataKey("SERVER_METADATA_LOSSES_KEY", "losses");

        private static string MetadataKey(string constName, string fallback)
        {
            try
            {
                var f = typeof(DeckInfo).GetField(
                    constName, BindingFlags.Public | BindingFlags.Static | BindingFlags.FlattenHierarchy);
                return (f?.GetValue(null) as string) ?? fallback;
            }
            catch { return fallback; }
        }

        /// <summary>
        /// Where a deck came from and how much it has been worked on.
        ///
        /// Both are private [JsonProperty] fields on DeckInfo, so they are populated but not
        /// reachable without reflection. `creationSource` is a string - observed values are
        /// Copy, Import, ImportRarest, ImportUnowned - and `iterationCount` counts edits.
        /// Together they separate a raw netdeck (Import, 0 iterations) from somebody's own
        /// tuned list, which is the one thing a deck name never tells you.
        ///
        /// Absent rather than defaulted when unreadable: "not reported" and "built from
        /// scratch" are different facts, the same rule DeckRecord follows.
        ///
        /// Read for both players. For the opponent these two fields are all the client
        /// receives about their deck: no cards, no name and no record.
        /// </summary>
        private static void DeckOrigin(PlayerDetails p, out object source, out object iterations)
        {
            source = null;
            iterations = null;
            try
            {
                var info = p?.deckInfo;
                if (info == null) return;

                var type = info.GetType();
                var srcField = type.GetField("creationSource",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (srcField != null)
                {
                    var raw = srcField.GetValue(info) as string;
                    if (!string.IsNullOrEmpty(raw)) source = raw;
                }

                var iterField = type.GetField("iterationCount",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (iterField != null) iterations = iterField.GetValue(info);
            }
            catch (Exception ex)
            {
                Log.Info("deck origin unavailable: " + ex.Message);
            }
        }

        /// <summary>
        /// The deck's lifetime record as the *server* reports it, not something we count.
        ///
        /// It rides along on the same object as the decklist and costs no extra call.
        /// Absent is recorded as absent - a deck with no metadata is not a deck with zero
        /// wins. Only the local player's deck carries it.
        ///
        /// Read through IDictionary rather than a concrete generic type, and parsed from
        /// the string form, because the value arrives boxed and its numeric type is not
        /// worth depending on.
        /// </summary>
        private static void DeckRecord(PlayerDetails p, out object wins, out object losses)
        {
            wins = null;
            losses = null;
            try
            {
                var meta = p?.deckInfo?.ServerAuthoritativeMetadata as IDictionary;
                if (meta == null || meta.Count == 0) return;
                wins = MetadataInt(meta, WinsKey);
                losses = MetadataInt(meta, LossesKey);
            }
            catch
            {
                // Never let a metadata shape change cost us the match record itself.
            }
        }

        private static object MetadataInt(IDictionary meta, string key)
        {
            try
            {
                if (key == null || !meta.Contains(key)) return null;
                var raw = meta[key];
                if (raw == null) return null;
                return int.TryParse(
                    Convert.ToString(raw, CultureInfo.InvariantCulture),
                    NumberStyles.Integer, CultureInfo.InvariantCulture, out var n)
                    ? (object)n : null;
            }
            catch { return null; }
        }

        /// <summary>
        /// The local player's decklist, as JSON tuples (format below). The opponent's list
        /// is not sent to the client, so there is no equivalent for them.
        /// </summary>
        private static string DeckList(PlayerDetails p)
        {
            try
            {
                var cards = p?.deckInfo?.cards;
                if (cards == null || cards.Count == 0) return null;

                var keys = new List<string>(cards.Keys);
                keys.Sort(StringComparer.Ordinal);

                // JSON tuples [id, name, count, category]. Card names can contain commas and
                // apostrophes, so a delimited string would need escaping anyway; name and
                // category are null when the card database cannot resolve them, and the id
                // always survives as the canonical key. Category ("Pokemon", "Item", ...) is
                // the deck section, read from the game database so a list sorts offline.
                var sb = new System.Text.StringBuilder("[");
                foreach (var key in keys)
                {
                    if (sb.Length > 1) sb.Append(',');
                    sb.Append('[');
                    Emit.Json.WriteQuoted(sb, key);
                    sb.Append(',');
                    var name = Discovery.CardNames.Get(key);
                    if (name == null) sb.Append("null");
                    else Emit.Json.WriteQuoted(sb, name);
                    sb.Append(',').Append(cards[key]).Append(',');
                    var category = Discovery.CardNames.GetCategory(key);
                    if (category == null) sb.Append("null");
                    else Emit.Json.WriteQuoted(sb, category);
                    sb.Append(']');
                }
                return sb.Append(']').ToString();
            }
            catch
            {
                return null;
            }
        }

        /// <summary>
        /// Every match arrives here: it is the single handler wired to
        /// MatchService.receiveMatchCreated, and it sets currentMatch and isPlayer1
        /// synchronously before we run.
        ///
        /// This is the hook that matters for ladder play. StartVersusScene (below) is only
        /// reached on the direct-match paths - ranked matchmaking goes through
        /// JoinMatchMaking, which invokes a caller-supplied delegate instead.
        /// </summary>
        [HarmonyPatch(typeof(NetworkMatchController), "OnMatchCreation")]
        [HarmonyPostfix]
        public static void OnMatchCreated()
        {
            try
            {
                var match = NetworkMatchController.currentMatch;
                Record(match?.players, match?.matchID, "OnMatchCreation");
            }
            catch (Exception ex)
            {
                // Never let a recording failure propagate into game code.
                Log.Error($"OnMatchCreation hook failed: {ex}");
            }
        }

        /// <summary>
        /// Direct matches (friend challenges, lobbies) only. Kept because it carries the
        /// player array directly and costs nothing when OnMatchCreation already recorded.
        /// </summary>
        [HarmonyPatch(typeof(NetworkMatchController), nameof(NetworkMatchController.StartVersusScene))]
        [HarmonyPostfix]
        public static void OnVersusScene(PlayerDetails[] details)
        {
            try
            {
                Record(details, NetworkMatchController.currentMatchID, "StartVersusScene");
            }
            catch (Exception ex)
            {
                Log.Error($"StartVersusScene hook failed: {ex}");
            }
        }

        private static void Record(PlayerDetails[] details, string matchId, string via)
        {
            if (details == null || details.Length < 2)
            {
                Log.Warn($"match_start skipped ({via}): expected 2 players, got {details?.Length ?? 0}");
                return;
            }

            if (matchId != null && matchId == _lastRecordedMatchId)
                return;   // the other hook already recorded this match

            _lastRecordedMatchId = matchId;
            _rankMatch = null;
            _trackRank = false;
            _openMatchId = null;
            _startedWith = Capture();
            if (_startedWith.Count == 0 || string.IsNullOrEmpty(matchId)) return;
            _openMatchId = matchId;

            var isP1 = NetworkMatchController.isPlayer1;
            var me = Local(details, isP1);
            var opp = Opponent(details, isP1);

            var fields = new List<KeyValuePair<string, object>>
            {
                New("schema_version", EventLog.SchemaVersion),
                New("event_type", "match_start"),
                New("timestamp", EventLog.Now()),
                New("match_id", matchId),
                New("gameplay_type", NetworkMatchController.gameplayType.ToString()),
                New("game_mode", NetworkMatchController.gameMode.ToString()),
                New("i_am_player1", isP1),
                New("my_display_name", DisplayName(me.playerName)),
                New("opponent_display_name", DisplayName(opp.playerName)),
                New("my_id_hash", _events.HashPlayerId(me.playerId)),
                New("client_version", Bootstrap.ClientVersion),
                New("capture_method", "mod")
            };
            if (_startedWith.Contains("elo"))
            {
                UsesElo = me.competitiveElo > 0 && opp.competitiveElo > 0;
                if (UsesElo)
                {
                    fields.Add(New("my_elo", me.competitiveElo));
                    fields.Add(New("opponent_elo", opp.competitiveElo));
                }
                else
                {
                    fields.Add(New("my_exp", me.playerExp));
                    fields.Add(New("opponent_exp", opp.playerExp));
                }
                // Zero ladder points is a valid opening standing in ranked play.
                _trackRank = NetworkMatchController.gameplayType.ToString() == "Ranked";
            }
            if (_startedWith.Contains("decklist"))
                fields.Add(New("my_decklist", DeckList(me)));
            if (_startedWith.Contains("deckinfo"))
            {
                DeckRecord(me, out var wins, out var losses);
                DeckOrigin(me, out var source, out var iterations);
                fields.Add(New("my_deck", DeckName(me)));
                fields.Add(New("my_deck_wins", wins));
                fields.Add(New("my_deck_losses", losses));
                fields.Add(New("my_deck_source", source));
                fields.Add(New("my_deck_iterations", iterations));
            }
            _events.Write(fields);
            Log.Info("match_start recorded");
        }

        /// <summary>
        /// The single point every match end passes through.
        ///
        /// LoadEndBattleScreen is the fork: it runs either the full results screen or the
        /// abbreviated one, and only the full branch reaches SetupMatchResultsScreen, so a
        /// hook there would miss every abbreviated end. That is not an edge case. Conceding
        /// takes the abbreviated branch whenever the server does not answer within five
        /// seconds:
        ///
        ///     MatchManager.LoadEndBattleScreen(useAbbreviatedResults: true,
        ///                                      "match_results_defeat_reason_concede")
        ///
        /// passing no EndGameModification at all. Offline matches always take it too.
        ///
        /// Hooking the fork rather than one of its branches costs nothing: modification,
        /// gameEndReasonLocID and __instance are the same objects the results screen would
        /// have been handed.
        /// </summary>
        /// <remarks>
        /// This is an iterator method, so the postfix runs when the coroutine object is
        /// created, not when its body executes - before the results scene loads. That is
        /// the earliest correct moment rather than a compromise: the match is already
        /// decided, and the stopwatch has not yet absorbed the scene-load time that the
        /// game itself excludes when it reads ElapsedMilliseconds at the top of this
        /// method.
        /// </remarks>
        [HarmonyPatch(typeof(EndGameHandler), "LoadEndBattleScreen")]
        [HarmonyPostfix]
        public static void OnEndBattleScreen(
            EndGameHandler __instance,
            bool useAbbreviatedResults,
            string gameEndReasonLocID,
            EndGameModification modification)
        {
            try
            {
                if (_openMatchId == null) return;
                var matchId = _openMatchId;
                _openMatchId = null;

                var isP1 = NetworkMatchController.isPlayer1;

                _startedWith.IntersectWith(Capture());
                if (_startedWith.Count == 0) return;
                long? durationMs = null;
                try
                {
                    var timer = AccessTools.Field(typeof(EndGameHandler), "_matchTimeStopWatch")
                        ?.GetValue(__instance) as System.Diagnostics.Stopwatch;
                    if (timer != null && timer.ElapsedMilliseconds > 0)
                        durationMs = timer.ElapsedMilliseconds;
                }
                catch (Exception)
                {
                    // Ingest can use the event timestamps if the game timer is unavailable.
                }
                string result = null;
                if (_startedWith.Contains("result") && modification != null &&
                    (modification.winner == 1 || modification.winner == 2))
                    result = modification.winner == (isP1 ? 1 : 2) ? "win" : "loss";

                string logPath = null;
                if (_startedWith.Contains("log"))
                {
                    try
                    {
                        var data = AccessTools.Field(typeof(EndGameHandler), "_battleLogExportData")
                            ?.GetValue(__instance) as IEnumerable<IBattleLogData>;
                        logPath = BattleLogWriter.Save(
                            System.IO.Path.Combine(_dataDir, "battlelogs"), matchId, data);
                    }
                    catch (Exception ex)
                    {
                        Log.Warn($"battle log not saved: {ex.Message}");
                    }
                }

                var fields = new List<KeyValuePair<string, object>>
                {
                    New("schema_version", EventLog.SchemaVersion),
                    New("event_type", "match_end"),
                    New("timestamp", EventLog.Now()),
                    New("match_id", matchId),
                    New("duration_ms", durationMs),
                    New("abbreviated", useAbbreviatedResults),
                    New("result", result),
                    New("battle_log", logPath)
                };
                if (_startedWith.Contains("result"))
                    fields.Add(New("end_reason", gameEndReasonLocID));
                if (_startedWith.Contains("log"))
                {
                    // Stats belong to the player's seat regardless of who won.
                    var mine = isP1 ? modification?.player1Stats : modification?.player2Stats;
                    var theirs = isP1 ? modification?.player2Stats : modification?.player1Stats;
                    fields.Add(New("my_damage_dealt", mine?.damageDealt));
                    fields.Add(New("my_coin_flips_won", mine?.coinFlipsWon));
                    fields.Add(New("my_mvp_card", mine?.mvpCardSourceID));
                    fields.Add(New("opponent_damage_dealt", theirs?.damageDealt));
                    fields.Add(New("opponent_coin_flips_won", theirs?.coinFlipsWon));
                    fields.Add(New("opponent_mvp_card", theirs?.mvpCardSourceID));
                }
                _events.Write(fields);
                if (_trackRank && _startedWith.Contains("elo"))
                {
                    _rankUntil = DateTime.UtcNow.AddMinutes(2);
                    _rankMatch = matchId;
                }
                Log.Info("match_end recorded");
            }
            catch (Exception ex)
            {
                Log.Error($"end-battle hook failed: {ex}");
            }
        }

        // There is deliberately no hook on SetupMatchResultsScreen or on
        // GetWinningPlayerDetails.
        //
        // Both sit *inside* the full-results branch of LoadEndBattleScreen, so both miss
        // every abbreviated end - which is how conceding usually finishes. Worse, either
        // one runs while the match is still open and would claim it, starving the hook
        // above of the record. A hook nested inside the thing it is meant to back up is
        // not a fallback.

        private static KeyValuePair<string, object> New(string k, object v) =>
            new KeyValuePair<string, object>(k, v);
    }
}
