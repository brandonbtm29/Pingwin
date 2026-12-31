# Pingwin's features

Besides the ping menu, Pingwin has eight optional features. They're all **off** until you turn them on.

The easiest way to set them up is the dashboard's **Features** tab (`scripts\open_dashboard.cmd`). Pick a
feature from the row of sub-tabs (a green dot means it's on), switch it on, and fill it in. Changes save to the shared `config.toml`, so
every PC gets them. You can also edit `config.toml` by hand: each feature is its own `[section]`.

| Feature | What it does | Needs |
|---|---|---|
| [Event reminders](#event-reminders) | Pings the right roles when a Discord Event is created, and before it starts | Nothing extra (*Manage Events* to keep repeating events at their local time) |
| [Birthdays](#birthdays) | Members save their birthday; Pingwin posts a shout-out on the day, plus a Star birthdays message for people without Discord | Nothing extra |
| [Movie night](#movie-night) | Watchlists, polls (one vote each, ranked or approval; a movie can be swapped mid-poll), a Rate it button after each movie (typed or by voice message), and movie pages with your history | Optional free OMDb key; optional `voice` install |
| [Game day sign-ups](#game-day-sign-ups) | A "Who's in?" card with buttons, plus a reminder to everyone who's in | Nothing extra |
| [Event attendance](#event-attendance-and-frumples) | Takes attendance at Discord Events and adds a reward (like Frumples) in UnbelievaBoat | A free UnbelievaBoat API token |
| [Stream alerts](#stream-alerts) | Posts once when a streamer goes live on Twitch, YouTube or Discord (Go Live) | Free Twitch and/or YouTube keys (none for Go Live) |
| [Welcome and approval](#welcome-and-approval) | Welcomes new members; mods approve them with a button | **Server Members** intent |
| [Mod log](#mod-log) | Records joins, leaves, role changes and deleted messages (edits too, if you want) in a private channel | **Server Members** intent (+ **Message Content** for messages) |

Before you start:

- **New slash commands** show up after Pingwin restarts (updates restart it on their own, or use
  `/pingwin restart`). If one still doesn't show, press Ctrl+R in Discord.
- **Pingwin has to be able to see and post in** every channel you pick. If a channel is private, add
  Pingwin (or its role) to it with *View Channel*, *Send Messages*, *Embed Links* and *Read Message History*.
- **The invite link includes *Manage Events*** (keeping repeating events at their local time, and moving a
  movie night's event past a break). If you invited Pingwin before 0.35, give its role *Manage Events*.
  *Kick Members* isn't in the link: give it only if the welcome card's Deny should kick. The **Setup** tab
  (or the log) says when one is missing.
- **Time zones:** under *General*, set the server's time zone (like `America/New_York`). Members in other
  zones can pick their own with `/pingwin timezone set`. See [Time zones](#time-zones).
- "Mods" below means anyone with *Manage Roles*, *Manage Server* or *Administrator*.

## Time zones

Every time Pingwin posts (game days, event reminders, poll deadlines) is a Discord timestamp, so each person
sees it in **their own** time automatically. Time zones only matter when someone *types* a time, and for
the hour birthday shout-outs go out.

| Command | What |
|---|---|
| `/pingwin timezone set zone` | Pick yours (Eastern, Central, Mountain, Pacific, ... or any zone like `America/Boise`) |
| `/pingwin timezone show` | See which one Pingwin uses for you |
| `/pingwin timezone remove` | Go back to the server's |

**Time zone menu.** On the dashboard's **Role menu** tab, click **+ Time zone menu**. It makes a second
menu (Eastern, Central, Mountain, Pacific; change them as you like) where picking a role also sets that
person's time zone, and picking another swaps it. **＋ Add every time zone** adds about 20 more: Arizona,
Alaska, Hawaii, Atlantic and common zones abroad (UK, Central Europe, India, Japan & Korea, Australia and
more). A menu with more than 10 roles shows as a dropdown in Discord instead of a wall of buttons.
`/pingwin timezone set` gives the matching role too, so the two always agree. Click **Create missing roles**,
then post it with **Post it** (or **Update posted menus** if it's already posted).

**Posted menus** are listed on the Role menu tab, each with a **Remove** button that deletes Pingwin's
message in Discord (nobody loses their roles). **Who can use the menus** only lists roles that existed before
the first menu was posted, so the menu roles themselves (and later ones, like a birthday role) aren't offered.

- `/pingwin gameday create when:fri 8pm` means 8 pm in the creator's zone. Anyone can also add a zone to the
  time: `sat 7pm CT`, `8:30pm MT`, `tomorrow 6pm eastern`. Pingwin replies with how it read the time.
- Birthday shout-outs go out at the chosen hour in the birthday person's own zone.
- Members who haven't picked one use the server's time zone from the Features tab.

## Event reminders

Create an event in Discord as usual (the **Events** button at the top of the channel list). Pingwin reads
its name and pings every role whose keywords appear in it (the description only counts when nothing
matches the name, so a Friday event that says "movie night" in its description doesn't ping the Monday
movie role).

1. Turn on **Event reminders** and pick the channel to post in (for example `#events`).
2. Under **Which roles to ping**, add a row per role with its keywords, for example:

   | Role | Keywords |
   |---|---|
   | Movie Night | movie, film, cinema |
   | Gamer | game, gaming, lan |

   Keywords match whole words, any case, and a plural is fine: `game` matches "Game Day" and "Games" but
   not "Endgame", and `art` doesn't match "Arthur". A two-word keyword like `game day` also matches
   "Gameday".
3. Choose whether to announce new events, how many minutes before to remind (0 = don't), whether to post
   when it starts, and whether to also ping people who clicked *Interested*.

Each event is announced, reminded and started only once, even when several PCs are running Pingwin.

### Repeating events

A repeating Discord Event (like a weekly movie night) is one event that moves to its next date. Pingwin
reminds people again for each date, and:

- **Keep one message per event** (on by default): each new post about an event (a reminder, "starting now",
  the next date) deletes Pingwin's last one, so it stays at the bottom and the channel doesn't fill up.
- **Say when a repeating event's next one is** (on): when a date is over, Pingwin posts the next date, with
  no pings. If nobody clicked *Start* on a date, Pingwin treats it as over 4 hours after it was meant to
  start and moves on to the next one.
- **Keep repeating events at their local time** (on): Discord keeps repeating events at the same UTC time, so
  they move an hour when the clocks change. Pingwin moves them back to their time in the server's time zone
  (and fixes the time in its "next one is" post without pinging anyone again). This needs *Manage Events*.
- **Show the movie in movie night posts** (on): a movie night's posts get a card with the poster, IMDb link,
  rating and runtime of the movie leading the vote, or the franchise's next part.

### More reminders

Under **More reminders**, add as many as you like, each with:

| How long before | Only events with | Message (optional) | Ping |
|---|---|---|---|
| `1 day` | | | off |
| `2 hours` | `MM, movie` | `🍿 {event} is {when}! {poll} {nudge}` | on |
| `15 min` | `game` | `Grab your snacks, {event} starts {when}!` | on |

*How long before* reads things like `1 day`, `2h`, `1h30m` or `15 min`. *Only events with* takes keywords
(blank = every event). A blank message is the usual reminder. If Pingwin was off and several reminders are
due at once, only the nearest one is sent.

**Movie nights:** when an event is for a movie night series (its short or full name is in the event's name),
reminders say where the vote stands, from the polls in *Polls go to* (Features → Movie night): for
example "🗳️ **Horror** is ahead (3–2), so it's looking like **Monster Squad**.", or both sides' movies on a tie.
It follows Horror / Not Horror rounds: this week's genre poll picks the side, and that side's latest movie
poll picks the movie. For a franchise queue it's tonight's part instead. **Vote nudges in reminders**
(Features → Movie night → Polls) adds a message when few people have voted, like "Only 3 people have voted
so far! Get yours in at #polls 🗳️". The lowest row that applies wins. In a custom message, `{poll}` and
`{nudge}` put these where you like.

## Event attendance and Frumples

Pingwin takes attendance at your Discord Events and pays the reward into **UnbelievaBoat**, so balances
stay where everyone already checks them.

- **Voice events** (location: a voice channel): anyone in the event's voice channel while it runs is
  noted. Staying 30 minutes (adjustable) counts; events shorter than that need half their length.
- **In-person events** (location: Somewhere Else): when the event starts, Pingwin posts an **I'm here**
  button. Optionally it needs a 4-letter code that the host announces; the host gets it with
  `/pingwin attendance code`.
- **When it ends** (the host ends it, its end time passes, or everyone has left the voice channel for 15
  minutes, once someone has stayed long enough to count), Pingwin adds the reward in UnbelievaBoat (plus an optional host bonus) and posts a recap.
- **Where things go**: check-in buttons go in *Post check-in buttons in* (everyone attending needs to see it).
  Recaps (who came, what they got, payouts that failed) go in *Post recaps in*, such as your mod log, or the
  check-in channel if that's empty. *Post payouts in* gets one message each time Pingwin adds Frumples or takes
  them back, like UnbelievaBoat's own add-money replies; leave it empty for none. Payouts through the
  UnbelievaBoat API don't show up in Discord on their own.
- **A mod approves each payout** (optional): when an event ends, Pingwin posts who it counted in *Post recaps
  in* with **Pay them** and **Skip (paid by hand)** buttons, and pings the event's host, instead of paying
  straight away. Until someone presses one, people can still be added or removed (on the dashboard, or with
  `/pingwin attendance`) and the card follows. Mods and the host can press them; the dashboard's Attendance
  panel has a *Pay them* button too. Skip it when someone already paid with `/add-money`, so nobody is paid
  twice.
- **Different rewards per event**: *Frumples by event* lists keywords and an amount, like the event reminders'
  roles. An event uses the first row whose keywords are in its name (whole words, any case); the description only
  counts when no row matches the name. A row with 0 means Pingwin doesn't take attendance at those events (no
  button, no recap). *Events that match no row* get the usual *Frumples per event attended*, or are skipped.
  **Also count people in** is a list of voice channels to tick: the ones people gather in besides the event's
  own (or for an in-person event). Pingwin counts all of them and the event's own, and moving between them keeps
  your time going. Nothing ticked means just the event's own.
  Only the person who made an event (or someone with Manage Events) can change its location in Discord, so this
  is the way to cover it from the dashboard.

| Command | Who | What |
|---|---|---|
| `/pingwin attendance add member [event]` | Mods | Count someone (pays them if the event already ended) |
| `/pingwin attendance remove member [event]` | Mods | Take someone off (takes the reward back if it was paid) |
| `/pingwin attendance code` | Host or mods | The check-in code for an event happening now |
| `/pingwin attendance history [member]` | Everyone | Events someone came to recently |

The **Event attendance** panel on the Features tab shows recent events and who came, with buttons to add
or remove people and to retry payments that didn't go through.

**UnbelievaBoat token**

1. Go to [unbelievaboat.com/applications](https://unbelievaboat.com/applications) and sign in with Discord.
2. With **New application** picked (there's no Create button), paste your bot's client ID into **Bot Client ID**:
   it's the **Application ID** under General Information in the Discord Developer Portal. Copy the **token** it
   shows into the Features tab. (**Regenerate** makes a new one and stops the old one working.)
3. Open the application's **Authorize** link and add it to your server with the **Economy** permission. Your server
   under *Authorized applications* then lists it.

Pingwin only adds to (or takes back from) balances for attendance; it doesn't read or change anything else.

## Birthdays

| Command | Who | What |
|---|---|---|
| `/pingwin birthday set month day` | Everyone | Save your birthday (month and day, never the year) |
| `/pingwin birthday remove` | Everyone | Remove yours |
| `/pingwin birthday upcoming` | Everyone | The next birthdays |
| `/pingwin birthday set_for member month day` | Manage Roles | Set someone else's |
| `/pingwin birthday remove_for member` | Manage Roles | Remove someone else's |
| `/pingwin birthday add_other name birthday [note]` | Mods | A birthday for someone without Discord, like a celebrity |
| `/pingwin birthday remove_other name` | Mods | Remove one |

You can also add, change or remove anyone's birthday in the **Birthday list** on the Features tab: type
the start of their name, pick them, choose the date, and click **Save birthday**.

On the dashboard, pick the channel, the hour to post (in each member's own time zone) and the message (`{mentions}`
becomes the birthday people). Optionally ping a role, or give a role for the day (Pingwin takes it back
the next day). Feb 29 birthdays are celebrated on Feb 28 in other years.

### Birthdays of people without Discord

For friends who aren't on Discord, or stars from your movies, fill in **Birthdays of people without
Discord** on the Features tab (or use `/pingwin birthday add_other`): a name, the birthday (`Sep 2`, `9/2` or
`1964-09-02`), an optional note, and when they died (a date or a year), if they have. They're in
`/pingwin birthday upcoming` with a ⭐. Pingwin never pings anyone for them.

**The Star birthdays message** (*Keep them in one Star birthdays message*, on by default): one ⭐ Star
birthdays message in the birthdays channel. From the birthday hour (in the server's time zone), Pingwin edits
it each day to show today's birthdays, using *Birthday line*, and who's coming up in the next 14 days (*Show
birthdays coming up in the next (days)*). With the year it adds their age ("62 today", or "who would have
been 53" and how old they were when they died), and if they're in the cast or crew of your movie nights, which
ones and when. On a day with a birthday it deletes the message and posts it again at the bottom, since Discord
doesn't notify anyone about edits.

Turn that off to get a separate *Birthday line* message on each birthday instead, ending with "We've watched
them in …" when they're in your movie nights.

## Movie night

Each **series** (for example *Movie Mondays* and *Franchise Fridays*) has a short name for commands (like
`MM`), a **full name** shown on the movie pages and used to recognise it when importing, and its own
watchlist, role and channel. There's always a **General** watchlist too, for movies that aren't for a
particular series. Members nominate movies, then a mod (or whoever you allow) turns the watchlist into a
poll. Polls are Pingwin's own message, with a button for each movie, so they can rank and a movie can be
swapped while one runs. When the poll ends, Pingwin replies with the winner.

**Where things go:** polls go to *Polls go to* (like #polls), or each series' own channel when that's blank
(a General poll then goes where it was started). Pingwin also reads the polls there, like a Horror / Not
Horror round followed by a movie poll for each side, for event reminders and to suggest which movie a night
was. A Discord poll that names a series (like "December 4th FFF") only counts for that series, so it doesn't
show up in another series' reminder or night card. *Announcements go to* (like #events) gets franchise queue posts and new watchlist suggestions; blank =
each series' channel. Rate it buttons always go to the series' channel.

**Watchlist additions:** by default a day's additions to a watchlist share one post, which Pingwin updates as
movies are added (who added what), so adding twenty movies sends one notification instead of twenty: an edited
message doesn't notify anyone. *Watchlist additions* can instead post every movie on its own, or nothing.
*Remove watchlist posts after* deletes those posts after that many days (7 by default; 0 keeps them); the
watchlists themselves stay on the movie pages and in `/pingwin movie list`.

**Poll types:** `/pingwin movie poll`'s `poll-type` (and *Poll type* in the dashboard's **Start a poll**) picks
**Plurality** (one vote each: tap a movie, tap another to change it, or the same one to take it back; most votes
wins), **Ranked** (below) or **Approval** (tap every movie you'd be happy to watch; most votes wins). The poll shows
the votes so far as bars. Left blank, a series with *Ranked polls* ticked gets a ranked poll, and the others
follow *Let people vote for more than one*. Under each poll, **Who voted (mods)** shows the movie mods who voted
for what (just for them; anyone else is told it's for the mods). Polls started before 0.42.0 were Discord polls; they still finish as
before.

**Ranked-choice polls:** tick *Ranked polls* on a series (or pick `poll-type: Ranked`). Everyone taps **Vote**
and ranks their top picks: how many is set for each poll with `ranks` (*How many to rank* on the dashboard), 2 to
5, else *Ranked polls: choices to rank* (3 by default), and never more than the poll has. So a poll of 5 movies
can ask for the top 3, or all 5. Voting again changes their ranking. While it's
open, the poll shows each option's first-choice votes. When it closes, it's counted as an instant runoff:
if no option has more than half the votes, the last one drops out and its votes go to each voter's next
choice, round after round. The poll then shows the winner and how each round went, and the winner goes
through the same steps as any poll's (ties, the movie mods' card, franchise queues).

**Swapping a movie while a poll runs:** `/pingwin movie swap series old new` (movie mods, and whoever started
the poll) takes `old` out and puts `new` in its place: a movie from the series' watchlist, or any title or
IMDb link you type (it joins the watchlist). The dashboard's **Movie watchlists** panel has **Swap a movie**
beside a running poll, which does the same. Votes for the old
one come off: on a ranked ballot the picks after it move up, and an approval voter's other picks still count.
Pingwin DMs everyone who had voted for it, with a link back to the poll, and the poll notes the swap. Older
Discord polls can't be changed (Discord doesn't allow it).

**Showtimes:** give a series a weekly showtime, like `Mon 8:30pm` (in the time zone under *General*). Then
`/pingwin movie poll` closes the poll exactly when the movie starts, and the poll message shows the closing time
in everyone's own time zone.
Passing `hours` still overrides it.

**How Pingwin picks a poll's movies** (*Movies in a poll*, or *Automatic polls pick* for the polls below):

- **Oldest** or **Random** nominations: *How many Pingwin picks* of them.
- **Last poll's movies, the one we watched swapped for a random one:** the series' last poll again, in the same
  order. The movie you watched (and any taken off the watchlist) gives way to a random movie from the same
  watchlist list, so a Horror movie is replaced by a Horror movie; from the whole watchlist if that list has none
  left. If the night was skipped, every movie stays.
- **Random, a set number from each watchlist list** or **from each IMDb genre:** set the mix under *Mix for random
  by list or genre* (like Horror 2, Not horror 4, or Comedy 2, Thriller 2). Genres come from the movie details,
  so a movie Pingwin hasn't looked up yet isn't picked by genre.

**Polls that post themselves:** tick *Post the next poll by itself* on a series with a showtime. *Post the next
poll* minutes after showtime (90 by default), once a movie mod has answered that night's
[did it happen?](#did-movie-night-happen) card, Pingwin posts next week's poll the way *Automatic polls pick* says,
closing at the next showtime. Not after a week off, not while a poll is already running, not while a movie is held for the next showing, and not for franchise
queues. Turning it on starts with the next showing.

| Command | What |
|---|---|
| `/pingwin movie nominate series title [year]` | Add a movie to the watchlist (goes to the mods first, if approvals are on) |
| `/pingwin movie list series` | Show the watchlist |
| `/pingwin movie remove series movie` | Take one off |
| `/pingwin movie watched series movie [date] [rate]` | Mark watched (added to the history for `date`, like `11/2`, `Nov 2`, `yesterday` or `monday`; today if left out), or not. No Rate it button unless `rate` is on |
| `/pingwin movie tonight series title [year]` | Set tonight's movie on a night without a poll |
| `/pingwin movie history [search]` | The latest movie nights (search by title, director, star or year), with the group's average |
| `/pingwin movie rate` | Rate the latest movie (if you missed the button) |
| `/pingwin movie page` | The movie pages: the view-only link and your own sign-in link |
| `/pingwin movie queue series` | Where a franchise series is up to |
| `/pingwin movie franchise series` | Movie mods: line up a franchise's movies |
| `/pingwin movie poll series [hours] [question] [poll-type] [ranks]` | Start a poll and ping the series' role, in *Polls go to* (or the series' channel). Pick its movies from the watchlist, type them in with **Type movies** (one per line), or both, up to 10, then **Post poll**; typed movies join the watchlist. The dashboard's **Movie watchlists** panel (Features → Movie night) has a **Start a poll** button that does the same. `poll-type`: Plurality, Ranked or Approval (blank: the series' *Ranked polls* box). `ranks`: how many each voter ranks on a ranked poll, 2 to 5 (given alone, it makes the poll ranked). With *Movies in a poll* set to one of Pingwin's ways, it picks them for you |
| `/pingwin movie pollinfo [series]` | Everyone: the IMDb links, ratings, runtimes, genres and short plots of the movies in a running poll, just for you. Each poll mentions it (turn that off with *Point polls to the movie details*) |
| `/pingwin movie endpoll series` | End the running poll now |
| `/pingwin movie swap series old new` | Movie mods and whoever started the poll: swap a movie in the running poll for a watchlist movie, or any title you type (its voters get a DM). The dashboard's **Swap a movie** does the same |
| `/pingwin movie skip series [weeks] [starting] [reason]` | Movie mods: skip showings (a week off, or a break between franchises; up to 26). `starting` is a date like `11/13`, `Nov 13` or `friday` (default the next showing) |
| `/pingwin movie unskip series` | Movie mods: end a break early, or let go of a movie [held over](#did-movie-night-happen) from a skipped week |

What you control (all on the dashboard):

- **Who can nominate:** everyone, members with a certain role, or mods only. Plus a limit per person per
  series (0 = no limit).
- **Who can start polls:** mods only, a role, or everyone.
- **Poll options come from:** whoever starts the poll ticks the movies from a list, or one of Pingwin's ways
  (oldest, random, last poll's movies with the watched one swapped, or a random mix by list or genre). Plus how
  many movies go in a poll (2 to 10), and whether a series posts its next poll by itself.
- **Approvals, Rate it, and how long ratings stay open.**
- **Poll length, single or multiple votes,** whether the movie mods are asked to confirm the winner, and
  **what happens on a tie** (announce it so a mod decides, or pick one at random). With *Ask the movie mods
  to confirm the winner* off, a poll's winner isn't added to the history by itself: add the night on the
  movie pages or with `/pingwin movie watched`.

The watchlists are on the movie pages (the Features tab shows a summary with a link): movie mods can mark a
movie watched, move it to another watchlist, or remove it there.

### Breaks (weeks off)

Skip a week (a holiday) or take a few weeks off (between franchises) with `/pingwin movie skip`, or on the
movie pages (Watchlists tab, under each series' next showing). Only a series with a showtime can take a
break. While a series is on a break, no poll closes on a skipped night, no franchise part is announced or
asked about, the voice check doesn't watch, and Pingwin moves the series' repeating Discord Event to the first
showing after the break (this needs *Manage Events*), so the event, its reminders and the "next one is..."
post in the events channel show the real date. **End break** (or `/pingwin movie unskip`) brings it back to
the next regular showing. When a franchise is finished, the movie mods get a card asking **No break**, **2**,
**3** or **4 weeks off**.

### Did movie night happen?

Some weeks get skipped, so nothing joins the history on its own. When a poll picks a movie, the franchise
queue reaches a part (at showtime), or someone sets `/pingwin movie tonight`, the movie mods get one
"🎬 Did ... happen?" card for that night in the approval channel (and under *Waiting for a mod* on the movie
pages):

- **Yes, we watched** (the movie's name) adds it to the history, marks it watched and posts the Rate it
  button (not before the movie is over: showtime + its runtime).
- **Which movie did we watch?** picks another movie (or *Something else…* to type one) and logs that one
  instead.
- **We skipped it** leaves the history alone, and a franchise part stays next in line for the following week.
- **Skipped till next week** also leaves the history alone, and keeps that movie for the next showing (after any
  break). Reminders name it, its own card comes when it starts, and the next automatic poll waits until that card is
  answered. A poll that's already running for that night stays open one showing longer, votes included (Pingwin edits
  the closing time, without a ping). To undo it, use `/pingwin movie unskip` or **Let it go** under the series' next
  showing on the movie pages. The button isn't there when Pingwin doesn't know the movie, for a series without a
  showtime, or for franchise queues, where a skipped part stays next anyway.
- **Who rates first?** (optional) picks who Pingwin pings first when the Rate it button goes up.

On the movie pages, movie mods see a warning at the top while a night's card is waiting, with **Post the Rate it
button**, **Log it, no Rate it** (it joins the history without the button) and **We didn't watch it**. The card
under *Waiting for a mod* has a **Post the Rate it button when it's logged** box too (ticked to begin with).

A night in a break gets no card. If the voice check also noticed the night, it adds who was there to the same
card. Adding that night on the movie pages' **Add a movie we watched** answers its card: the page first asks
whether it gets its Rate it button. `/pingwin movie watched` closes the card too. Either way, who was in voice
goes on the history entry.

### Franchise queues

Tick **Franchise queue** on a series (like *Franchise Fridays*) to work through one franchise's movies in
order instead of polling every week:

- **Each showtime**, Pingwin announces the next part a few hours before (*Announce a franchise's next part*,
  6 hours by default; 0 = no announcement), pinging the series' role: "**Alien 3 (1992)**, part 3 of 6 of
  Alien". When the movie starts, the movie mods get the [did it happen?](#did-movie-night-happen) card.
  Confirming it logs that part in the history (so the **Rate it** button still comes) and the queue moves on.
- **When the last part is done**, Pingwin says so, and a mod runs `/pingwin movie poll` for that series. Its
  watchlist holds the *franchises* to choose from, and the winner becomes the next queue.
- **Lining up the movies:** on the movie pages' **Watchlists** tab, mods click **Edit list** (or **Start a
  franchise**) and paste the movies in watching order, one per line; a ✅ in front marks one already watched.
  **Suggest from OMDb** gives a starting list to trim (with an OMDb key). `/pingwin movie franchise` does the
  same from Discord.
- **When plans change:** **Not this week** keeps the same part for next time, **Pause** stops the
  announcements, and each movie has buttons to move it earlier or later, mark it watched, or skip it.
  `/pingwin movie queue` shows where a series is up to.

### Approvals

With **Members' changes need a mod's OK** on (the default), anything a member does that changes the lists (a
nomination, removing a movie, marking one watched, setting tonight's movie, a fix to the history) becomes a
card in the mod channel (*Approval cards go to*, or the approval channel under Welcome and approval). A movie
mod clicks **Approve** or **Deny**, and Pingwin applies it and tells the member. Movie mods' own changes apply
straight away. Pending cards also show on the movie pages, where movie mods can approve them too.

### Rate it

When a movie mod confirms a movie night (see above), Pingwin logs it in the history and, about when the
movie finishes (showtime + its runtime), posts a **Rate it** button in the series' channel. Each person
gives a score out of 10 and a comment; rating again changes yours. The message keeps a live average next
to IMDb's, and closes after *Ratings stay open for* hours (48 by default). Missed the button? Use
`/pingwin movie rate`.

**Rate for someone else:** the post's **Rate for someone else** button is for whoever's watching with you.
Pick someone in the server who isn't rating themselves, a guest who rated before, or **Someone not in the
Discord** (type their name). You get the same form, for them: their score, comment, the question waiting for
them and their own question. It's saved as theirs (a guest's under their name, like the movie pages' guest
reviews, so the same name keeps their ratings together), and the post shows *via* you next to it. You can
change a rating you entered for someone, but not one they entered themselves or that someone else entered for
them (movie mods can). A member can still change theirs later with their own Rate it.

**Who goes first (optional):** a movie mod can pick who rates first on the night's "did it happen?" card
(or on the movie pages), and until someone's picked or has rated, the Rate it post has a **Pick who starts**
button anyone can use. Pingwin pings that person under the Rate it post; everyone else can still rate.

**The question game:** each rater can ask a question (like "How many jump scares out of 10?") and pick
**who should answer it**. Pingwin pings that person under the Rate it post with their own Rate it button,
and their form shows the question; once they answer, the ping shows the answer. Leave the person empty and
the question goes to whoever rates next. Everyone gets one question to answer per movie, so Pingwin says so
if the person you pick already has one (or you pick yourself). The Rate it post's footer shows whose
questions are still waiting, and the movie pages show each question's **From** and **To** (the review form
there has the same picker). Rating from a DM has no picker, so your question keeps whoever you picked before.

**Rate by voice:** instead of typing, send Pingwin a **voice message**, in a DM or as a reply to the Rate it
post (or a question ping). When you reply in the server, keep the @ on (Discord only shows Pingwin a voice
message's recording when it's mentioned, unless the mod log's Message Content intent is on). Pingwin turns it
into text on the PC that's answering, finds the score you said ("I'd give it a seven and a half", "8 out of
10"), and replies with a card: **Save**, **Edit** (the Rate it form, filled in, to fix the score or words,
answer a question or ask one), **Other movie** when two are open, or **Cancel**. Only the person who spoke can
save it, and nothing is saved until they do; an unsaved card expires after 2 days. Recordings up to 3 minutes.

The speech-to-text is [Whisper](https://github.com/SYSTRAN/faster-whisper), free and offline: the recording
never leaves the PC, and isn't kept. It's an optional install. In the Pingwin folder, run
`.venv\Scripts\python -m pip install -e ".[voice]"` on every PC that may answer (a backup PC without it says
it can't listen yet). The model (about 0.5 GB) downloads into the `models` folder the first time someone uses
it. Turn voice ratings off with *Rate by voice message* under Ratings.

### Movie details (OMDb)

Pingwin can fill in runtime, director, writers, stars, poster and IMDb rating from
[OMDb](https://www.omdbapi.com/apikey.aspx) (the free key allows 1,000 lookups a day). Paste the key under
**Features → Movie night**. Each movie is looked up **once** and saved, so nothing is fetched again, and you
don't need a spreadsheet formula like `GETMOVIEINFO`. Without a key everything still works; you just won't
get the extra details.

With a key, Pingwin **fills in missing details by itself**: every 20 minutes it looks up a few movies (the
history first, newest first, then the watchlists), staying under *OMDb requests per day* (800 by default;
one movie takes 1 to 4 requests), and it leaves the last eighth of the day's requests for people searching
titles. If OMDb says the daily limit is reached it waits until the next day, and movies it can't find are
tried again a week later (three tries). When OMDb's year is one off ours it searches without the year and
keeps a match within a year; anything further off is treated as a miss, so a remake or a namesake never
replaces your movie. The movie pages' **Admin** tab shows the progress, and **Look up missing details** does
a bigger batch right away.

Title suggestions (on the movie pages and in `/pingwin movie nominate`) also use the day's requests. When
fewer than a tenth are left, the suggestions say so, and they come back the next day once they run out.

**Not matched to IMDb** on the **Admin** tab lists the movies OMDb couldn't find. **Find it** searches IMDb's
catalog so you can pick the right one, or paste the movie's IMDb link; its poster and details replace what
was there. If a movie was matched to the wrong one, open it from History and press **Wrong movie?**.
**Try them all again** looks every unmatched movie up again. Each movie's details have an **Open on IMDb**
link, and watchlist titles link to IMDb too.

### Movie pages

The movie pages live at **/movies** on the dashboard's web address (see [remote access](REMOTE-DASHBOARD.md)).
There are three ways in, and nobody has to type a Discord password:

- **The view-only link.** On **Features → Movie night → Movie pages**, *Copy view-only link* or *Post & pin*
  it in a channel. Anyone who opens it can browse everything below without signing in, but can't write a
  review or suggest anything. *Reset link* makes a new one: the old link stops working and the pinned post
  is updated.
- **A personal sign-in link.** `/pingwin movie page` replies (only to that person) with the view link and
  their own sign-in link. It opens a page with an **Open the movie pages** button that signs them in with
  no Discord screen, so they can write reviews and suggest movies. Each one works once, for 15 minutes.
  (Opening the link doesn't use it up, so Discord's link previews and link scanners can't spend it.)
- **Sign in with Discord.**

Members (with the member role, like **Friend**) see:

- **History:** every movie night with date, series, our average and IMDb's, searchable and sortable. Open
  one for the poster, details, everyone's ratings and the question chain. **Suggest a fix** sends a
  correction to the mods (including a poster image link, if a movie has no picture).
- **Add a movie we watched** (on History): for a movie night that isn't in the history yet. Pick the title
  (with IMDb suggestions), the date and the event. It comes off that event's watchlist, opens so people can
  review it, and can also post a **Rate it** button in Discord. Movie mods add it straight away; with approvals
  on, everyone else's goes to the movie mods first.
- **Reviews:** **Write a review** for any movie night: a score, what you thought, an answer to the question
  waiting for you, and one of your own (for someone you pick, or whoever rates next). Reviewing the same movie
  again updates yours. Admins can also enter a review for a member, or for a guest without Discord (saved
  under their name, like imported ratings, so **People** can group it). Each guest name is a separate guest;
  the box lists earlier guests. Below that, everyone's ratings and comments in one place. Filter by person,
  series or score, search them, or click someone's card for their average, how they compare with the group,
  and their favorites.
- **Watchlists:** each series' list as poster cards, with filters for named lists (like *Horror*), and a
  form to suggest a movie. Typing a title suggests matches from our library and from IMDb's catalog (via
  OMDb, with the key added), with posters; picking one pins down exactly which movie it is. The title in
  `/pingwin movie nominate` suggests the same way.
- **IMDb lists** (once an admin adds one): see below.
- **Stats:** charts of movie nights per year (by series), favorites and least favorites, where you
  disagreed with IMDb, how everyone scores, the most active critics, genres and directors. Hover or tab to
  any bar for the details.

On **History**, **Columns** picks what the table shows (year, rating count, us vs IMDb, director, writers,
stars, genre), and clicking a column heading sorts by it. Your choice is remembered in your browser. Like the
dashboard, long pages have an **On this page** list and sections that fold up.

Members only see the movie pages; the rest of the dashboard stays admin-only. With the view-only link,
everything above can be read (including names, scores, comments and questions) by anyone who has the link,
so share it only where you'd share the reviews themselves.

### Importing your old history

On the movie pages, the **Admin** tab imports from a spreadsheet log (columns like Date, Movie, Year,
Duration, Session, IMDb rating, our rating, Director, Writer, Stars) and a ratings document with sections
like:

```
The Fly
Date watched: 1/5/2026
Sam (8/10): Gross in the best way.
To Alex: How many times did you look away out of 10?
Alex (7/10): 3/10. Loved the ending.
```

Paste Google Sheets and Docs links (shared as *Anyone with the link can view*), or download them (File →
Download → CSV / Plain text) and upload the files. Names are matched to server members where possible.
Running it again only adds what's new. Then **Look up missing details** fills in OMDb info.

### People (who's who in the ratings)

Imported ratings keep the name they were written with, so one person can show up as a nickname, a typo
and their Discord name. On the **Admin** tab, **People** lists every name. Pick the **Discord member** each
name belongs to (likely matches are listed first), and those ratings join that member's own Discord ratings
under their current server name, on the Reviews tab, in the stats and in Discord recaps. For someone who
isn't in the server, type a name instead (like `Mrs. Smith` and `Mrs Smith` → `Sam`). The original names
stay as written; set it back to *not linked* and clear the name to undo. The table groups names under the
person they count as, with each person's total, and lists names that aren't linked yet at the bottom. To
group several at once, tick them and press **Combine**, then pick the Discord member (or type the name) they
all count as.

The **Admin** tab is split into **People**, **Imports** (history, Discord watchlists, IMDb lists), **Movie
details** (OMDb progress and movies not matched to IMDb) and **Backups**.

### Noticing movie nights in voice

Turn on **Features → Movie night → Notice movie nights in voice** and Pingwin keeps an eye on voice around each
series' showtime, so nobody has to remember to log the movie:

1. From 15 minutes before showtime, it notes who's in the movie night's voice channel: the voice channel of the
   series' Discord Event if there is one around showtime, otherwise the busiest voice channel. Only who and how
   long, never audio.
2. When everyone has been gone for 20 minutes (but not before showtime + 30 minutes), or 5 hours after
   showtime, it checks whether at least *At least this many people* stayed for *For at least (minutes)* (3
   and 45 by default).
3. If the night is already in the history, it just notes the turnout. If a poll, the franchise queue or
   `/pingwin movie tonight` already asked about that night, the turnout and who stayed are added to that
   [did it happen?](#did-movie-night-happen) card. Otherwise the movie mods get a card in the approvals
   channel asking **Which movie did we watch?** The menu lists likely picks: the franchise queue's next part,
   poll winners from *Polls go to* and the series' channel (it follows Horror / Not Horror rounds: the winning
   side's latest movie poll comes first), then recent watchlist suggestions. *Something else…* lets a mod type
   it, and **We skipped it** closes the card. The same choices are under *Waiting for a mod* on the movie pages.
4. Picking a movie adds it to the history on that date, takes it off the watchlist and posts the Rate it button.

Nights in a break aren't watched. Movie nights with no date get a 🦕 label and sort as the oldest.

### Movie mods

**Features → Movie night → Movie mods** names a role (like `Movie Mod`) for people who run movie night without
needing the rest of the dashboard. They can approve requests (the Approve/Deny card in the approvals channel, or
*Waiting for a mod* on the movie pages), use the movie pages' **Admin** tab (People, Imports, Movie details,
Backups), edit the history and franchise queues, and enter reviews for others. Server admins can always do all of
this, and so can anyone with Manage Roles or Manage Server. Movie mods also answer the "did it happen?"
cards, pick who rates first, take weeks off (`/pingwin movie skip`), and line up franchises
(`/pingwin movie franchise`). Make sure movie mods can see the approvals channel.

### Where reviews are kept

Everything on the movie pages (history, reviews, People, movie details, IMDb lists) is in
`state/movielib.json` in the shared settings folder, so SyncThing copies it to every PC. Pingwin keeps one
backup copy in `state/backups`, refreshed before the first change each day (a damaged file never replaces it).
To roll back, stop Pingwin and copy the backup over `movielib.json`. The **Backups** tab shows it and downloads the reviews
as a spreadsheet (one row per review, with the question chain) or the whole library as JSON.

### IMDb lists

IMDb has no public API, so lists come in as the CSV file IMDb makes. On IMDb, open the list and choose
**⋯ → Export** (or **Your ratings → ⋯ → Export**); when it's ready under **Your exports**, download it. On
the movie pages' **Admin** tab, under **IMDb lists**, give it a name (and the list's link, if you like), pick
the file and press **Review list…**. Nothing is saved yet: the review shows every row with whether we watched
it, whether it's on a watchlist, the library movie it matches and the details it would fill in. Untick
anything you don't want (*Tick shown* and *Untick shown* work on the filtered rows), then **Save**. Uploading
the same list again replaces it. TV series and episodes are skipped.

The **IMDb lists** tab then shows, for each movie on the list, whether we **watched** it at a movie night
(the date, event and our score; click for the details), whether it's **on a watchlist**, or **not yet**
(with an **Add** button that suggests it to a watchlist). Filter and sort it, and open **Watched with us,
not on this list** to see what a watched log is missing. Movies in our library also pick up missing details
from the file (IMDb ID, runtime, IMDb rating, genre, director), and OMDb lookups use the IMDb ID.

In ratings documents, a question line can say who it's for: `To Alex: How many …?`, or
`To Jordan from Alex and Sam: …` when it came from more than one person. A question without `To` goes to
the next person who rated.

### Importing a watchlist from Discord

If your club keeps a list in a pinned message (✅ for watched, 🇽 or ❌ for not yet), the **Admin** tab's
**Import a watchlist from Discord** adds it in one go: right-click the message → **Copy Message Link**, paste
it, pick the series and an optional list name (like *Horror*). Watched lines, movies already in the history
and ones already on the list are skipped. You can paste the list's text instead of a link.

## Game day sign-ups

`/pingwin gameday create title when [note]` posts a card with **I'm in**, **Maybe** and **Can't** buttons and
pings the game role. *when* can be things like `fri 8pm`, `tomorrow 7:30pm`, `10/31 9pm` or `in 2 hours`
(a bare `8` means 8 pm). The card goes to *Post game days in* if it's set (like #events), otherwise to the
channel you ran the command in. The time is in your own zone (`/pingwin timezone set`), or add one like `sat 7pm CT`. Pingwin reminds everyone who's in before it starts (set the minutes on the
dashboard) and pings them when it starts. `/pingwin gameday cancel` cancels it (the host or a mod) and lets
everyone who's in know.

## Stream alerts

Pingwin posts once per stream, with a link, when a streamer goes live:

- **In a Discord voice channel** (Go Live / screen share): instantly, no keys needed. The alert says which
  voice channel to join.
- **On Twitch or YouTube:** checked every few minutes, using free API keys.

1. Turn on **Stream alerts**, pick the channel and the role to ping (for example *Stream Squad*).
2. Add each streamer: a name, plus their **Discord username** (for Go Live alerts), Twitch login and/or
   YouTube handle (like `@name`). Fill in only what they use.
3. For Twitch or YouTube, paste the keys into the same section (**Twitch client ID**, **Twitch client secret**,
   **YouTube API key** at the bottom) and click **Save**. They're stored in `secrets.env`, never in `config.toml`.

**Finding a streamer's handles** (easiest: ask them)

- **Twitch login:** open their channel; it's the last part of the address. For `twitch.tv/coolstreamer`, enter
  `coolstreamer`.
- **YouTube handle:** open their channel; the handle starts with `@` and is under the channel name (and in the
  address, like `youtube.com/@coolstreamer`). Enter it with the `@`.
- On Discord, if they've linked Twitch or YouTube, it shows on their profile under **Connections**.

**Twitch keys**

1. Go to [dev.twitch.tv/console](https://dev.twitch.tv/console) and sign in (turn on two-factor
   authentication if Twitch asks).
2. **Register Your Application**: any name, OAuth Redirect URL `http://localhost`, Category *Other*,
   Client Type *Confidential*.
3. Open it, copy the **Client ID**, click **New Secret** and copy the **Client Secret**. Paste both into
   the dashboard.

**YouTube key**

1. Go to [console.cloud.google.com](https://console.cloud.google.com) and create a project (any name).
2. **APIs & Services → Library**, search for **YouTube Data API v3**, and click **Enable**.
3. **APIs & Services → Credentials → Create credentials → API key**. Copy it into the dashboard.
   Optional: *Restrict key* to the YouTube Data API v3.

The free YouTube quota is plenty for a few streamers at the default check interval.

## Welcome and approval

When someone joins, Pingwin welcomes them and posts a card for mods with **Approve** and **Deny** buttons.
Approve gives them the member role (Friend by default), so they can see the server and use the ping menu.
Deny just marks the card, or kicks them if you choose that.

This needs the **Server Members** intent (see below). Pingwin also needs *Manage Roles* (it has it), and its
own role must be **above** the role it gives. To kick on Deny, give Pingwin *Kick Members* too.

## Mod log

Posts server activity to a private channel: joins, leaves, kicks and bans, role changes, and deleted
messages (with what they said). It stays quiet on purpose:

- **Edited messages** are off by default, since every typo fix would show up. When you turn them on, quick
  fixes (within 10 minutes of posting, or only a few characters changed) are still skipped.
- **Ping-menu roles** are skipped by default because they change often.
- **Never logged:** Pingwin's own posts, other bots, the log channel itself, and mod-only channels (ones
  regular members can't see). Add more under *Don't log messages in these channels* (names, like
  `bots, music`).
- Only messages Pingwin saw since it last started can be shown when they're deleted.

This needs the **Server Members** intent, and the **Message Content** intent for deleted and edited messages.
Make the log channel mod-only: it shows message text from across the server.

## Posting a message as Pingwin

For a one-off note that should come from Pingwin instead of from you. Write it in a text file (UTF-8), then on the
PC that's answering, in the Pingwin folder:

```
.venv\Scripts\python -m pingwin.say --channel movies --file note.txt
```

(On a Mac: `.venv/bin/python`.) This posts nothing. It shows the message, the channel, and a code. To post it, run the
same command with `--send` and that code. The code only fits that text in that channel, so if either changes you
look at it again first.

- **It never pings anyone.** `@everyone`, `@here`, roles and people show up in the text, but nobody is notified.
- `--channel` takes a name (an emoji in front can be left out) or an ID. Pingwin must be able to post there.
- The running Pingwin does the posting, so the command never needs the bot token. A standby PC refuses.
- Only someone on that PC can use it. Admins who sign in to the dashboard from elsewhere can't.
- The same message can't go to the same channel twice within 10 minutes.
- To take a message back, delete it in Discord.

## Turning on intents

Discord makes bots ask for two kinds of extra access in the Developer Portal. Only turn on what you use.

1. Open the [Developer Portal](https://discord.com/developers/applications) → your app → **Bot**.
2. Under **Privileged Gateway Intents**, turn on:
   - **Server Members Intent** for *Welcome and approval* or *Mod log*
   - **Message Content Intent** for the mod log's deleted and edited messages
3. Click **Save Changes**, then restart Pingwin (the dashboard shows a banner when a restart is needed).

If you turn a feature on before the intent, Pingwin still starts, but without it: Welcome and the mod log
are paused, and the log and the **Setup** tab say which intent to switch on. Bots in fewer than 100 servers
don't need Discord's approval for these.

## Several PCs

Features follow failover: only the active PC posts, reminds or answers buttons, and what each feature keeps
(birthdays, watchlists, sign-ups, what's been announced) lives in the shared settings folder under
`state\`, so a backup PC picks up where the main one left off. Voice ratings are the exception: install the
`voice` extra on each PC that may answer (see [Rate it](#rate-it)).
