# Changelog

## Unreleased
- **Post a message as Pingwin.** `python -m pingwin.say --channel NAME --file note.txt`, on the PC that's answering,
  shows the message; running it again with the code it gives posts exactly that. It never pings anyone, and signed-in
  admins can't use it from outside the PC. See *Posting a message as Pingwin* in docs/FEATURES.md.

## 0.55.0 (2026-12-30)
- **"Skipped till next week" on the "did movie night happen?" card.** Next to *We skipped it*, in Discord and on the
  movie pages. Nothing joins the history, and the movie is kept for the next showing (past any break). The next
  automatic poll waits until that night is answered, event reminders name the movie, and the mods get its card when it
  starts. A poll that's already running for that night stays open one showing longer and keeps its votes. To undo it:
  `/pingwin movie unskip`, or **Let it go** under the series' next showing on the movie pages.

## 0.54.0 (2026-12-28)
- **A Mac can be a backup PC.** `scripts/macos/` has what the Windows scripts do: set up, start in the background,
  update before starting, start at sign-in, open the dashboard and stop, plus a Pingwin Dashboard app. See *A Mac as
  a backup* in docs/BACKUP-PC.md.
- **Laptops.** A backup that sleeps and travels (`PINGWIN_LAPTOP=yes` in its `.env`) stays silent whenever it can't
  tell who's answering, and its line in the status channel says *💤 asleep or away* instead of raising an alarm. While
  it answers and is plugged in, a Mac doesn't idle to sleep. If it takes over with shared files that may be out of
  date, it pays no attendance until they're in sync (`PINGWIN_TAKE_OVER_WITH_OLD_FILES=no` keeps it on standby).
- **Backups take their turn.** With three or more PCs, all backups waited equally long, so the last one in the list
  could take over before the one ahead of it. Each PC further down now waits that long again.
- **Two PCs no longer overlap at a handover.** The returning PC asks for the job, the answering one stops, and only
  then hands it over (a second or two). If it doesn't reply, the returning PC waits until it must have gone silent.
- **Waking up or losing the internet doesn't leave a PC answering.** It goes silent by itself before another PC may
  take over, and time asleep counts.
- **Taking the job back waits for the right PC's files**: those of the PC that was answering, not of any connected PC.

## 0.53.0 (2026-12-24)
- **PCs install releases, not every push.** Pingwin now updates only to signed version tags (like `v0.53.0`) on
  GitHub's `main` branch, so unfinished work there never reaches a running PC, and tests can pass before anyone
  gets an update. The signature check moved to the tag: a release that isn't signed with a trusted key is held
  back and the Status tab says why. PCs on an older version still get this one by the old rule, then switch.
- The backup-PC installer downloads the newest release too.

## 0.52.1 (2026-12-24)
- **A one-week break moves a late-evening event.** A break for a single Friday left a 9:30 PM event where it was,
  because Pingwin compared the break with the event's UTC date, which is already Saturday. It now uses the
  server's local date. Longer breaks weren't affected.

## 0.52.0 (2026-12-19)
- **Attendance: a mod can approve each payout.** Turn on *A mod approves each event's payout* (Features → Event
  attendance) and, when an event ends, Pingwin posts who it counted with **Pay them** and **Skip (paid by
  hand)** buttons, and pings the host, instead of paying straight away. People can still be added or removed
  until then. On 2026-12-18 a mod paid one event by hand at 11:51 PM and Pingwin paid the same six at 12:22 AM.
- **Sync conflicts in Pingwin's lists are merged on their own.** After a handover, the answering PC merges
  conflict copies of movienight.json, movielib.json and attendance.json when it can be sure how: the other
  copy's new records, votes in open polls, newer ratings, decided night cards, and every payment made or taken
  back. Older things the other copy still has (deleted or tidied away here) stay gone. Anything it can't be sure
  about, and every settings file, stays on the dashboard with the reason. Merged copies are kept in
  state/backups/conflicts.

## 0.51.0 (2026-12-18)
- **A cleaner status channel: one line per PC.** The status message is one line saying which PC is answering.
  Every other PC keeps one line of its own: *🛟 on standby* while it checks in, and *⚠️ hasn't checked in
  since…* when it stops, edited in place instead of a new alert message for every outage. Pingwin tidies away
  the old alert messages, duplicate lines, and the answering PC's own line.

## 0.50.0 (2026-12-15)
- **Attendance: tick any number of voice channels to watch.** *Also count people in* (Frumples by event) is now a
  list: Pingwin counts every channel ticked plus the event's own, and moving between them keeps your time going.
  A single channel saved before still works.
- Dashboard tables can have a voice-channel list column.

## 0.49.1 (2026-12-15)
- **Attendance counts the event's own voice channel too.** *Count people in* is now *Also count people in*:
  Pingwin counts that channel and the event's own, and moving between the two keeps your time going. On
  2026-12-14 the event was started and everyone moved to its own channel, so counting only the other one saw
  nobody.

## 0.49.0 (2026-12-13)
- **Fewer watchlist notifications.** A day's additions to a watchlist share one post that Pingwin updates as
  movies come in (grouped by who added them), instead of a new message, and a notification, for every movie.
  *Watchlist additions* (Features → Movie night) can switch back to a post per movie, or turn them off.
- **Watchlist posts are removed after a week**, or after *Remove watchlist posts after* days (0 keeps them).

## 0.48.0 (2026-12-07)
- **Attendance: count people in another voice channel.** *Frumples by event* has a *Count people in* column: the
  voice channel people actually gather in, when the event lists another one (MMM and FFF list Streaming, but
  everyone watches in Beanbag Chairs). Empty means the event's own channel.
- **Attendance changes happen one at a time.** Two at once (a double click, two mods, or a repeated request) could
  pay someone twice or take back twice, because each waited on UnbelievaBoat between loading and saving.
- The dashboard lists voice channels for pickers that need one.

## 0.47.0 (2026-12-07)
- **Rate for someone else.** The Rate it post has a second button, **Rate for someone else**, for whoever's
  watching with you: a member who isn't rating themselves, a guest who rated before, or someone not in the
  Discord (type their name). Same form, saved as theirs; guests are saved under their name like the movie pages'
  guest reviews. The post shows *via* whoever entered it. You can change what you entered, not someone's own
  rating or one someone else entered for them (movie mods can).
- The movie pages remember which admin entered a review for a member or guest.
- Open Rate it posts are redrawn once when Pingwin starts, so posts from before an update get its new buttons.
- **Attendance:** an empty voice channel only ends an event once someone has stayed long enough to count. Before,
  someone looking in for a few seconds at the start meant the event ended 15 minutes later, before the others
  arrived.

## 0.46.1 (2026-12-02)
- **Attendance: recaps and payouts can each have their own channel.** *Post recaps in* (for example the mod log)
  takes the recap; empty means the check-in channel, as before. The new *Post payouts in* (for example the channel
  where people check their balance) gets a message whenever Pingwin adds Frumples or takes them back, since
  UnbelievaBoat's API doesn't post anything itself. Mentions in it don't ping. Check-in buttons stay in *Post
  check-in buttons in*.

## 0.46.0 (2026-12-02)
- **Attendance rewards per event.** On the dashboard, *Event attendance and Frumples* has a new *Frumples by event*
  list: keywords and an amount, like the event reminders' roles (e.g. "game day" 25, "MMM" 5, "FFF" 0). An event uses
  the first row whose keywords are in its name, or in its description when no row matches the name. 0 means Pingwin
  doesn't take attendance at those events. *Events that match no row* get the usual amount (as before) or are
  skipped. Each event keeps the amount it started with, so a payout, a late `/pingwin attendance add` or a retry pays
  what the event was worth.
- Dashboard tables can have number columns.
- The UnbelievaBoat token steps say how the site actually works: you paste your bot's client ID under *New
  application*; there's no Create button.

## 0.45.1 (2026-11-30)
- **One series' poll no longer counts for another.** Pingwin reads Discord's own polls in the polls channel for
  event reminders and the "Did ... happen?" card, but it took them all as the series' polls: on MMM's night, an
  FFF poll posted after MMM's became "what MMM is watching" in the reminder, and its movies were offered on MMM's
  card. Now a Discord poll whose question names a series (its short or full name, like "December 4th FFF") only
  counts for that series. Polls that name no series still count for all of them, as before.

## 0.45.0 (2026-11-25)
- **Swap a movie from the dashboard.** The **Movie watchlists** panel has **Swap a movie** beside a running poll:
  pick the movie to take out and a watchlist movie (or type one) to put in. Voters get the same DM as from Discord.
- **`/pingwin movie swap` takes a typed movie too:** any title or IMDb link, looked up and added to the watchlist.
- **Who voted (mods)** under every poll shows the movie mods who voted for what, just for them (a ranked poll
  shows each person's ranking). Discord's own polls showed this; Pingwin's now do too.

## 0.44.0 (2026-11-25)
- **Under the hood: the movie night code is split up.** `cogs/movienight.py` (about 4,250 lines) is now a
  folder: the cog with its settings, loops and commands, plus a file each for movie details, franchise queues,
  changes and approvals, night cards, weeks off, ratings and polls, the shared helpers, and the buttons and forms.
  Nothing changes in Discord or on the dashboard.

## 0.43.0 (2026-11-25)
- **Every PC installs the same library versions.** `constraints.txt` lists the exact versions; Pingwin installs
  from it after each update (so do the installer, `setup.cmd` and CI), so NOVA and BMAX can't drift apart. To move
  to newer versions, update the file (it says how).
- Needs discord.py 2.7 or newer, which brings what Python 3.13 took out (`audioop`), so a Python upgrade doesn't
  break Pingwin. CI already tests Python 3.11 to 3.13.
- Dashboard sign-in redirects are plain responses (aiohttp is phasing out returning its redirect errors).

## 0.42.0 (2026-11-25)
- **Every poll is Pingwin's own message now**, not a Discord poll: a button for each movie (one vote each, or as
  many as you like on an Approval poll) with the votes so far as bars, or the Vote button on a ranked poll. Tap a
  movie again to take the vote back. A Discord poll that's already running finishes as before.
- **How many to rank, for each poll:** `/pingwin movie poll`'s `ranks` (2 to 5) and *How many to rank* in the
  dashboard's **Start a poll**, so a poll of 5 movies can ask for the top 3 or all 5 (never more than it has).
  *Ranked polls: choices to rank* is the usual when it's left blank.
- **`/pingwin movie swap series old new`** swaps a movie in a running poll for another from the watchlist (movie
  mods, and whoever started the poll). Votes for it come off (on a ranked ballot the later picks move up), Pingwin
  DMs those voters with a link back to the poll, and the poll notes the swap.
- Event reminders count people, not votes, on an Approval poll.
- **Polls that post themselves.** Tick *Post the next poll by itself* on a series. After each showing (*Post
  the next poll*, 90 minutes after showtime by default), once a movie mod has answered the night's "Did ...
  happen?" card, Pingwin posts next week's poll. Not after a week off, while a poll is running, or for
  franchise queues; turning it on starts with the next showing.
- **New ways to pick a poll's movies** (*Movies in a poll*, and *Automatic polls pick*): **last poll's movies**,
  with the one you watched swapped for a random movie from the same watchlist list (Horror for Horror); or a
  **random mix** by watchlist list or by IMDb genre (*Mix for random by list or genre*, like Horror 2, Not horror 4).
- **`/pingwin movie poll` has `poll-type`** instead of `ranked`: **Plurality** (one vote each), **Ranked**
  (instant runoff) or **Approval** (vote for every movie you'd be happy to watch). Blank keeps the series' setting.
  The dashboard's **Start a poll** has the same **Poll type** choice instead of its Ranked choice box.

## 0.41.0 (2026-11-23)
- **The movie pages warn movie mods about a waiting night.** While a night's "Did ... happen?" card is waiting,
  the top of the movie pages says so, with **Post the Rate it button**, **Log it, no Rate it** and **We didn't
  watch it**. The card under *Waiting for a mod* gets a **Post the Rate it button when it's logged** box.
- **Adding that night with "Add a movie we watched" asks first.** It answers the waiting card, so the page asks
  whether the night gets its Rate it button (before, it closed the card with no button unless a box was ticked).
  The button still waits until the movie is over.

## 0.40.0 (2026-11-17)
- **`/pingwin movie pollinfo`:** anyone can get the movies in a running poll with their IMDb links, ratings,
  runtimes, genres and short plots, in a message only they see. Each poll mentions the command (a link you
  can click); turn that off with *Point polls to the movie details* under Movie night → Polls.

## 0.39.0 (2026-11-17)
- **Start a movie poll from the dashboard.** Features → Movie night → *Movie watchlists* has a **Start a
  poll** button for each series: tick watchlist movies and/or type some (one per line), and optionally set
  the question, the hours and ranked choice. Only the answering PC posts.
- **Up to 10 movies in a hand-picked poll.** *How many Pingwin picks* now only applies when Pingwin picks
  the movies (oldest or random); picking or typing them yourself allows up to 10, the most a Discord poll
  holds. **Type movies** is one box with a movie per line, so you can type more than five.

## 0.38.0 (2026-11-17)
- **Type movies into a poll.** `/pingwin movie poll` now lets whoever starts it type movies in (**Type
  movies**: up to five at a time, like `Alien (1979)` or an IMDb link), pick from the watchlist, or both, then
  **Post poll**. Typed movies are looked up and added to the watchlist when the poll is posted, so the winner
  is handled as usual. A watchlist with fewer than 2 movies opens the same picker instead of refusing.

## 0.37.1 (2026-11-16)
- **Imported ratings no longer double up for someone with two accounts.** When a name in the ratings
  document fits more than one member, the history import now uses the one who already has ratings (or keeps
  the rating by name), and it recognises lines it imported before whatever account they were filed under. A
  re-import used to file them again under whichever account Discord listed first.

## 0.37.0 (2026-11-13)
- **The main PC takes the job back right away.** When it comes back, it no longer waits 3 minutes: it asks
  SyncThing on the same PC whether the backup's changes have arrived and takes over as soon as they have
  (right away if the backup PC is off). It only waits the 3 minutes if SyncThing can't say.
- **The backup steps aside at once** when the status message names the main PC, instead of at its next
  check-in, so both don't answer for up to 30 seconds.
- The dashboard says what a returning PC is waiting for.

## 0.36.0 (2026-11-11)
- **Signed updates:** every PC installs an update only if GitHub's newest commit is signed with a key in
  `.github/allowed_signers` (checked against the PC's own copy). Both the restart-time pull and the regular
  update check verify it, and the Status tab says why when an update is held back. GitHub now also refuses
  unsigned commits on `main`. See [Signing commits](CONTRIBUTING.md#signing-commits).
- New screenshot of the PCs & failover tab.

## 0.35.0 (2026-11-11)
A review of the whole bot, its pages and its security:
- **Security:** secrets.env only sets key names (like `OMDB_API_KEY`) on each PC, never things like
  `GIT_CONFIG_*`, and the updater's git ignores `GIT_*` settings. A personal movie-page link opens only the
  movie pages, even for an admin. The dashboard admin role (and the movie mods role) is the highest role with
  that name, so a lower copy someone makes doesn't count. Exported reviews can't run as spreadsheet formulas.
  User text (movie titles, event names) can't ping roles. The ratings-document import can't freeze Pingwin
  on a huge line, and Google downloads are capped at 4 MB. Movie mods can post the movie pages link only in
  channels they can post in. The view-only link no longer shows raters' Discord IDs.
- **Discord:** the Rate it form opens for long reviews written on the movie pages; *Who rates first?* finds
  the person without the member list; voice ratings by DM work without it too, and only real voice
  messages are transcribed. A mod's click on a card that was already handled (or still needs a movie)
  tells only them instead of replacing the card. Private menus say when they've expired.
- **Pages:** pressing Enter on a History row opens the movie; messages show above open dialogs and can be
  clicked away; the Sections button no longer covers buttons; checkboxes keep their size; Stop and *Add a
  backup PC* only show for the PC's owner (or full access); and smaller fixes.
- **The invite link asks for Manage Events** (repeating events keep their local time by default).
- **CI:** the secret scan uses a `.gitleaks.toml` allowlist (the old one stopped matching after the history
  was tidied), actions are pinned to commits, and gitleaks' download is checked.

## Since 0.24 (up to 0.34.1)

A summary by feature. Each version's details are in the
[commit history on GitHub](https://github.com/brandonbtm29/Pingwin/commits/main).

- **"Did movie night happen?"** A poll's winner, a franchise queue's part or `/pingwin movie tonight` no
  longer goes straight into the history. The movie mods get one card for the night: **Yes, we watched it**,
  pick another movie, or **We skipped it**. The Rate it button comes once it's confirmed and the movie is over.
- **Breaks:** `/pingwin movie skip` and `unskip` (or the movie pages' Watchlists tab) take a week or a few off.
  Skipped nights get no poll closing, no franchise post and no voice check, and Pingwin moves the series'
  Discord Event to the next real showing. A finished franchise asks the movie mods how long a break to take.
- **Ranked-choice polls:** tick *Ranked polls* on a series (or `ranked:True`). Everyone ranks up to 3 to 5
  picks, and the count is an instant runoff, shown round by round.
- **Polls go to:** Pingwin posts movie polls in that channel (like #polls), not just reads them there.
- **The question game:** ask your question of someone by name (they get pinged with their own Rate it
  button) or of whoever rates next; one question each per movie. **Pick who starts** on the Rate it post, or
  *Who rates first?* on the night's card.
- **Rate by voice message:** send Pingwin a voice message (in a DM, or as a reply to the Rate it post), check
  the score and words it heard, and tap Save. Speech-to-text runs on the PC with Whisper; install it with the
  optional `voice` extra.
- **⭐ Star birthdays:** people without Discord share one message that's updated each day, with today's
  birthdays, ages, the movie nights they were in, and who's coming up.
- **Repeating events:** one message per event in the reminders channel, a "next one is..." post when a date
  is over, a movie card in movie night posts, and repeating events moved back to their local time after a
  clock change (needs *Manage Events*).
- **Mod log, quieter:** edited messages are off by default, quick fixes are skipped, and mod-only channels,
  bots and a list of channels you pick are never logged.
- **Dashboard and movie pages:** an **On this page** list to jump between sections, and sections that fold
  up (remembered per browser).
- The invite link also asks for Send Messages in Threads, Mention All Roles, Create Polls and Pin Messages.

## 0.24.0 (2026-11-02)
- **More event reminders:** as many as you like (1 day, 2 hours, 15 min…), each for every event or only events
  with certain keywords, with its own message and its own choice of pinging. If Pingwin was off and several
  are due, only the nearest one is sent.
- **Movie night reminders say where the vote stands:** "🗳️ Horror is ahead (3–2), so it's looking like
  Monster Squad", from the movie polls channel (it follows Horror / Not Horror rounds and shows both sides on a
  tie), or tonight's part for a franchise queue.
- **Vote nudges:** reminders add a message when few people have voted ("Only 3 people have voted so far!"),
  with thresholds and messages in Features → Movie night → Polls.

## 0.23.0 (2026-11-01)
- **Birthdays for people without Discord:** friends who aren't on Discord, or celebrities you like to celebrate
  (Features → Birthdays, or `/pingwin birthday add_other` / `remove_other`). Pingwin wishes them a happy birthday
  in the birthdays channel with no pings, adds their age if you give the year ("who would have been…" if they've
  died), and lists the movie nights they were in. They show in `/pingwin birthday upcoming` with a ⭐.
- **Movie night announcements channel:** franchise queue posts and new watchlist suggestions can go to their own
  channel, like #events (Features → Movie night → Announcements go to). Polls and Rate it stay in the series'
  channel.
- **Game day** cards post in the game day channel when one is set, wherever `/pingwin gameday` is run.

## 0.22.1 (2026-10-29)
- **Personal sign-in links work again.** Pressing *Open the movie pages* was refused ("That sign-in didn't come
  from this page") because browsers send `Origin: null` for that button (the pages ask browsers not to send
  referrers). Pingwin now accepts that, and checks a real origin against the dashboard's public address.

## 0.22.0 (2026-10-29)
- **Noticing movie nights in voice** (Features → Movie night → Voice check): from 15 minutes before each
  showtime, Pingwin notes who's in the movie night's voice channel (its Discord Event channel, or the busiest
  one). If enough people stay long enough (3 people for 45 minutes by default) and the night isn't in the history
  yet, the movie mods get a card in the approvals channel: **Which movie was it?**, with likely picks from the
  polls (it understands Horror / Not Horror rounds), the franchise queue and the watchlist, plus *Something else…*
  and *We skipped it*. The same card shows under *Waiting for a mod* on the movie pages. Picking one adds it to
  the history, takes it off the watchlist and posts the Rate it button. Nights that are already logged just get
  their turnout noted, shown as *In voice* in the movie's details.
- Movie nights with no date now get a 🦕 label and sort as the oldest.

## 0.21.2 (2026-10-24)
- Fixing a movie's title or year in the history corrects that movie in place (keeping its poster, IMDb link and
  details). It only switches to a different movie when one with exactly that title and year already exists.

## 0.21.1 (2026-10-24)
- Matching a movie to IMDb by hand keeps our year (OMDb sometimes gives the US release year).
- Editing a franchise list keeps watched marks only for the same title *and* year (a 2026 remake no longer
  inherits the 2002 movie's mark).

## 0.21.0 (2026-10-24)
- **Movie mods:** a new *Movie mods* role setting (Features → Movie night → Who can do what). Members with it
  approve movie requests (Discord cards or the movie pages) and get the movie pages' Admin tools, without the rest
  of the dashboard. Server admins always can.
- **Friends can add a movie we watched:** the History form is open to everyone signed in. With approvals on, a
  member's request goes to the movie mods as an approval card in Discord and under *Waiting for a mod* on the
  movie pages; movie mods add it straight away.

## 0.20.0 (2026-10-24)
- **Add a movie we watched:** on History, admins add a movie night that already happened (title with IMDb
  suggestions, year, date, event). It's taken off that event's watchlist, opens so anyone can review it, and can
  also post a Rate it button in Discord.
- **Guests:** the guest name box lists the guests who have reviewed before, so picking a name adds to that
  guest's reviews and a new name makes a new guest.
- **Backups:** one backup copy of the movie library instead of 14, refreshed before the first change each day.

## 0.19.0 (2026-10-24)
- **Guests without Discord:** mods can enter a review for someone who watched along without a Discord
  account (Write a review → *A guest without Discord…*). It's saved under their name, like imported ratings.
- **Combine:** on People, tick several names and press **Combine** to count them all as one Discord member or
  one name (including someone's old and new Discord accounts).
- **Admin tab** is split into **People**, **Imports**, **Movie details** and **Backups**, with counts of names
  not linked yet and movies not matched to IMDb. People works as cards on phones.
- **Backups:** Pingwin keeps a dated copy of the movie library from before each day's first change, for 14 days
  (`state/backups`). The Backups tab lists them and downloads the reviews as a spreadsheet (.csv) or everything
  as JSON.
- **Stats:** long titles and names end in "…" (hover for the whole thing) instead of running past the chart,
  each person's average stays visible, and the bar values always fit. On phones, labels sit above their bars.

## 0.18.0 (2026-10-24)
- **Search warnings:** when fewer than a tenth of the day's OMDb requests are left, title suggestions on the
  movie pages (and in `/pingwin movie nominate`) say so. The background details filler now leaves the last
  eighth of the day's requests for people searching.
- **Match movies to IMDb by hand:** the Admin tab lists movies OMDb couldn't find (*Not matched to IMDb*).
  **Find it** searches IMDb's catalog so you can pick the right one, or paste its IMDb link. A wrong match is
  fixed from the movie itself (**Wrong movie?**). **Try them all again** retries every unmatched movie.
- **Better automatic matching:** when OMDb's year is one off ours, Pingwin searches without the year and
  keeps a match within a year.
- **IMDb links:** each movie's details show **Open on IMDb**, and watchlist titles link to IMDb.
- **Review IMDb lists before saving:** uploading an export opens a review of every row (watched, on a
  watchlist or not yet, the library movie it matches, and what it would fill in). Untick what you don't want,
  then save.

## 0.17.0 (2026-10-24)
- **Personal sign-in links work again.** Discord opens links to make previews, which used up the
  single-use code before the person clicked. Now the link opens a page with an **Open the movie pages**
  button, and only pressing it signs in. The `/pingwin movie page` reply also no longer shows previews.
- **Who asked whom:** the funny question chain shows **From** (who asked you) and **To** (who your question
  went to) on reviews and in each movie's ratings. Imported ratings documents are read for `To Alex:` and
  `To Jordan from Alex and Sam:` lines; running the import again links ratings imported earlier.
- **People** on the Admin tab groups every name under the person it counts as (a member or a typed name),
  with each person's total, and lists names that aren't linked yet at the bottom.
- **Title suggestions:** typing in *Suggest a movie* (and the title in `/pingwin movie nominate`) suggests
  matches from our library and from IMDb's catalog via OMDb, with posters and IMDb links. Picking one keeps
  its IMDb ID, so the details are exactly the right movie. Needs the OMDb key; searches are cached and count
  toward the daily OMDb budget.
- **IMDb lists:** upload an IMDb list or ratings export (CSV) on the Admin tab. A new **IMDb lists** tab shows
  each movie as watched at movie night (when, which event, our score), on a watchlist, or not yet (with an
  **Add** button), plus the movie nights that aren't on the list. Library movies also get missing details
  from the file, and OMDb uses the IMDb ID when it has one.

## 0.16.0 (2026-10-24)
- **Franchise queues:** a series can work through one franchise in order. Pingwin announces each showtime's
  part ("part 7 of 10"), logs it when the movie starts (Rate it still comes), and when the franchise is done,
  a poll picks the next one, whose queue starts automatically. Mods manage the list on the movie pages
  (reorder, skip, mark watched, not this week, pause, suggest from OMDb) or with `/pingwin movie franchise`;
  `/pingwin movie queue` shows progress.
- The pinned movie pages post now explains what's on the site and how to get in.

## 0.15.0 (2026-10-24)
- **Movie pages without the Discord sign-in screen:** a shared **view-only link** (copy it, or post and pin
  it from Features → Movie night; reset it any time), and **personal sign-in links** from `/pingwin movie page`
  that sign a member in for reviews (single use, 15 minutes).
- **Movie night settings** are grouped into compact cards (Who can do what, Polls, Ratings, Movie details),
  with side-by-side fields, shorter wording, and the movie pages link and sharing tools at the top.
- **Settings only show when they apply** (e.g. *Which role* appears only for *Members with a role*), and role
  pickers leave out bot roles, @everyone and time zone roles.
- **Mod log and Welcome:** a **Create a private #mod-log** (or #approvals) button when no channel is picked.
  The Discord intents note only warns when an intent is actually missing.
- **Dashboard:** tabs reordered (Status, Role menu, Features, PCs & failover, Setup, Logs); *Where things
  live* moved under Controls; the tab bar scrolls on phones.
- Typed `-pingwin` commands were removed; everything is under `/pingwin`.

## 0.14.0 (2026-10-24)
- **Features tab:** one feature at a time, picked from a row of sub-tabs with on/off dots.
- **Role menus:** remove posted menus from the dashboard; **Add every time zone** (about 20, US and abroad);
  menus with more than 10 roles show as a dropdown in Discord; *Who can use the menus* only lists roles that
  existed before the first menu.
- **Backup check-ins:** standby PCs check in every 30 minutes in the status channel; the answering PC alerts
  once if a PC goes quiet for over an hour, and the PCs & failover tab shows each PC's last check-in.
- **More personality:** movie night, game day, event and check-in announcements now come from the persona,
  and Pingwin's are penguin-flavored, with several versions of each.
- The dashboard's access check now flags channels where Pingwin can't read message history, and the invite
  link asks for exactly what Pingwin uses.
- **History cleanup:** friends' names were removed from the repository's history. PCs on an old version
  switch over on their next update (see `.github/rewritten-commits.txt`).

## 0.13.0 (2026-10-23)
- **Write a review on the movie pages:** score, comment, the question chain; again to update. Admins can
  enter one for a member. Reviews show up in the open Rate it message in Discord too.
- **Series full names** (new column under Movie night → Series) are shown on the movie pages and used to
  recognise series when importing, replacing names that were built in. History calls the column **Event**.
- **General watchlist** for movies that aren't for a particular series.
- **Poster links:** admins (or members, via Suggest a fix) can set a movie's picture by link.

## 0.12.0 (2026-10-23)
- **Movie details fill in by themselves:** with an OMDb key, Pingwin looks up a few movies every 20 minutes
  (history, then watchlists) within a daily request budget, waits a day when OMDb's limit is reached, and
  retries misses a week later. Lookups now fill in the existing movie instead of adding a near-match, and a
  result from a different year counts as a miss. Progress shows on the movie pages' Admin tab.
- **People:** link each name to a Discord member from a dropdown (likely matches first); their imported and
  Discord ratings count as one person, shown with their server name.
- **Stats tab:** colorful charts (nights per year by series, favorites, us vs IMDb, score spread, critics,
  genres, directors) with hover details.

## 0.11.0 (2026-10-23)
- **Movie pages, new look:** a cinema-style header with live counts, pill tabs, color-coded scores,
  initials avatars, and poster cards for the watchlists.
- **Reviews tab:** every rating and comment, filterable by person, series and score, with a card per person
  (their average, how they compare with the group, favorites).
- **History columns:** choose which columns show (year, ratings, us vs IMDb, director, writers, stars,
  genre) and sort by clicking a heading.
- **People:** admins set who each rater name counts as, merging nicknames, typos and Discord names.
- **Import a watchlist from Discord:** paste a pinned list's message link; ✅ lines are skipped, the rest join
  the watchlist under a list name like *Horror*.

## 0.10.0 (2026-10-23)
- **All commands under /pingwin:** `/pingwin movie ...`, `/pingwin birthday ...`, `/pingwin timezone ...` and
  so on, so Pingwin's commands stay together next to other bots. Press Ctrl+R in Discord if the old ones linger.
- **Typed commands:** optionally answer `-pingwin movie nominate MM The Thing 1982`, `-pingwin movie
  history`, `-pingwin birthday set 9 3` and more (General → *Also answer typed -pingwin commands*; needs the
  Message Content intent).
- **Movie approvals:** members' nominations, removals, watched marks and history fixes go to the mods as
  Approve/Deny cards. Mods' own changes go straight through.
- **Rate it:** after each movie night, Pingwin posts a Rate it button (score, comment, and a question
  passed to the next person), with a live average next to IMDb's. New `/pingwin movie tonight`, `history`,
  `rate` and `page`.
- **Movie details from OMDb:** runtime, director, writers, stars, poster and IMDb rating, looked up once per
  movie and saved (add a free OMDb key under Features → Movie night).
- **Movie pages:** members with the Friend role sign in with Discord at `/movies` on the dashboard's link
  to browse the history, ratings, watchlists and stats, and suggest movies or fixes. The rest of the
  dashboard stays admin-only.
- **Import movie history** from a spreadsheet log and a ratings document (Google links or uploaded files),
  safe to run more than once.

## 0.9.3 (2026-10-23)
- **Movie night showtimes:** each series can have a weekly showtime (like `Mon 8:30pm`). Polls then close
  right when the movie starts, and the poll message says when voting closes.

## 0.9.2 (2026-10-23)
- **Stream alerts for Discord Go Live:** when a listed streamer starts streaming (screen share) in a voice
  channel, Pingwin posts right away with the channel to join. No keys needed; add their Discord username to
  their row. Twitch and YouTube work as before.

## 0.9.1 (2026-10-23)
- Dashboard: every feature on the Features tab links to its setup guide, and the About section links to the
  features and remote access guides. The stream alerts guide explains how to find Twitch and YouTube handles.

## 0.9.0 (2026-10-22)
- **Event attendance:** Pingwin notes who's in a Discord Event's voice channel (or taps **I'm here** at
  in-person events, optionally with a code from the host). When the event ends, everyone who stayed long
  enough gets a reward added to their **UnbelievaBoat** balance (like Frumples), plus an optional host bonus,
  and Pingwin posts a recap. `/attendance add | remove | code | history`, and an Event attendance panel on
  the Features tab to fix attendance and retry payments.

## 0.8.2 (2026-10-22)
- If Discord hasn't allowed a privileged intent that a feature needs, Pingwin now starts anyway and pauses
  just that feature (welcome, mod log), instead of staying offline. The Features and Setup tabs say how to fix it.

## 0.8.1 (2026-10-20)
- Pingwin starts **in the background** with no window (`scripts\start_hidden.vbs`, used at sign-in). If a
  settings problem stops it, a window opens to say what's wrong.
- **Pingwin Dashboard** shortcut on the desktop and in the Start menu, with Pingwin's icon: opens the
  dashboard, starting Pingwin first if needed. `scripts\install_autostart.cmd` adds it (or
  `scripts\create_shortcuts.cmd` on its own). The backup PC installer adds both too.
- **Stop Pingwin** button on the Status tab (owner only), and `scripts\stop_pingwin.cmd`.

## 0.8.0 (2026-10-19)
- **Co-admins can use the dashboard from anywhere:** put it online with Tailscale Funnel (port 10000) from
  **Status → Remote access**, and admins sign in with Discord. Only people with Manage Server (or a role
  you pick) get in, rechecked every few minutes. Backup PCs and remote access stay owner-only unless you
  allow more. `/pingwin dashboard` gives admins the link(s). Guide: [docs/REMOTE-DASHBOARD.md](docs/REMOTE-DASHBOARD.md).
- **Editing together:** the dashboard shows who else has it open (on any PC), which tab, and whether they
  have unsaved changes; a save that would overwrite someone's newer change is stopped with a note saying who
  changed what; and SyncThing conflict copies are listed with a diff so you can keep one.
- **More than one role menu:** each its own message, with "pick any" or "pick one" behaviour.
  `/rolemenu post` takes a `menu`.
- **Time zone menu:** one click on the Role menu tab. Picking a time zone role sets your `/timezone`, and
  `/timezone set` gives the matching role.
- **Birthday list** on the Features tab: add, change or remove anyone's birthday, with a member search.
- **Can Pingwin reach everything?** on the Setup tab: checks every channel in use, the role order, and how
  many channels Pingwin can see, with how to fix each problem.

## 0.7.1 (2026-10-19)
- **Time zones per member:** `/timezone set | show | remove`. Times typed into `/gameday create` mean the
  creator's own time, or add a zone (`sat 7pm CT`, `8pm MT`); Pingwin replies with how it read the time.
- Birthday shout-outs go out at the chosen hour in each member's own time zone.

## 0.7.0 (2026-10-19)
Seven optional features, all off by default. Set them up on the dashboard's new **Features** tab, or see
[docs/FEATURES.md](docs/FEATURES.md).
- **Event reminders:** pings roles whose keywords match a new Discord Event, reminds before it starts, and
  posts when it starts.
- **Birthdays:** `/birthday set | remove | upcoming` (and `set_for` / `remove_for` for mods), a daily
  shout-out at the hour you choose, and an optional role for the day.
- **Movie night:** a watchlist per series, `/movienight nominate | list | poll | endpoll | watched | remove`,
  native Discord polls that ping the series' role and announce the winner. Admins choose who can nominate
  and start polls, how options are picked (hand-picked, oldest or random), poll length, single or multiple
  votes, and tie handling.
- **Game day sign-ups:** `/gameday create | cancel`, with I'm in / Maybe / Can't buttons and reminders.
- **Stream alerts:** Twitch and YouTube, one post per stream.
- **Welcome and approval:** a welcome message plus Approve / Deny buttons for mods; Approve gives the member role.
- **Mod log:** joins, leaves, kicks, bans, role changes, and edited or deleted messages.
- Pingwin explains which privileged intent to turn on if a feature needs one, and the dashboard says when
  a restart is needed.
- Feature data (birthdays, watchlists, sign-ups) is kept in the shared settings folder under `state/`, so
  backup PCs pick up where the main PC left off.

## 0.6.0 (2026-10-19)
- **Uninstaller** (`Uninstall-Pingwin.cmd`): stops Pingwin, removes startup items, takes the PC off the list,
  stops syncing before offering to delete settings (so deletes can't spread), optionally removes SyncThing,
  Python or Git if the installer added them, and deletes the Pingwin folder.
- The backup installer records what it changed (`install-record.json`) so the uninstaller undoes exactly that.
- Dashboard: **Stop sharing** with a backup PC, which also takes it off the PC list.
- `python -m pingwin.pairing leave | unsync | shared | forget`.

## 0.5.0 (2026-10-19)
- **Backup PC installer** (`scripts/install-backup.ps1`, `Install-Pingwin-Backup.cmd`): checks what's already
  installed, asks before installing Python, Git or SyncThing with winget, downloads Pingwin, connects
  SyncThing to the main PC, sets up startup, and shows a reply code.
- **Add a backup PC** on the dashboard: create an invite message, then paste the reply code to share the
  settings folder and add the PC to the list. Also available as `python -m pingwin.pairing`.
- A backup PC now waits for its shared settings to arrive instead of stopping.

## 0.4.1 (2026-10-19)
- Backup PC guide: a full walkthrough of the PCs & failover tab, with a screenshot and the channel permissions it needs.
- Pingwin won't start twice on the same PC; the second window says so and stops.
- Slash commands are only re-registered when they change, so quick restarts don't hit Discord's
  rate limits (which made startup look stuck for up to a minute).

## 0.4.0 (2026-10-19)
- Backup PC guide (`docs/BACKUP-PC.md`): both sides of the setup, testing, removing a PC, troubleshooting.
- Privacy notice (`PRIVACY.md`), linked from the README, the setup guide and the dashboard.
- Pingwin has an icon (`assets/`), used on the dashboard and README too.
- **Setup guide** (`docs/SETUP.md`): step by step from creating the bot to posting the first menu, with troubleshooting.
- **Setup tab** on the dashboard: a live checklist of what's done and what's left, with Go buttons, plus an About section
  (version, links, invite link).
- `setup.cmd` now asks for the bot token and server ID, so new installs need no file editing.
- `scripts\install_autostart.cmd` / `remove_autostart.cmd`: start Pingwin when you sign in (no admin needed).

## 0.3.0 (2026-10-19)
- **Dashboard**: a settings page in your browser (`scripts\open_dashboard.cmd`), on each PC running Pingwin.
  - Status and controls: which PC is answering, connection, version; reload, restart, check for updates.
  - Role menu editor: add, remove, reorder roles; emoji, descriptions, gate role; live "ready / not pingable" checks.
  - PCs & failover: order of PCs, status channel, timing.
  - Recent log with a warnings filter.
  - Only answers on 127.0.0.1, needs a sign-in key, and blocks requests from other websites.
- Posted menus are remembered (`menus.json` in the settings folder) and can be updated in place:
  `/rolemenu refresh` or "Update posted menus" on the dashboard.
- Settings edits keep the comments in `config.toml` and are checked before they're saved.

## 0.2.0 (2026-10-18)
- Shared settings folder (`PINGWIN_DATA`), meant for SyncThing: `config.toml`, `secrets.env`, `personas\`.
- Failover: several PCs can run Pingwin; one answers, backups take over if it goes quiet.
- Self-updating from GitHub; `run_pingwin.cmd` pulls and reinstalls before each start.
- Settings reload automatically when the files change.
- New commands: `/pingwin status`, `/pingwin restart`.
- `[failover] pcs` lists PCs in order of preference; unlisted PCs only step in when all listed ones are offline.
- `setup.cmd` now asks for the settings folder and this PC's name.

## 0.1.0 (2026-10-18)
- Opt-in ping role menu with buttons, gated by the Friend role.
- `/rolemenu setup | check | post`, `/pingwin about | reload`.
- Swappable personas (`pingwin`, `deadpan`).
