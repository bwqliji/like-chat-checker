# Matsuo Like Chat Checker

Private-admin Telegram bot with two independent check modules:
- **Like Chat:** create a weekly check, paste that week's participant roster (Rest can be marked on the same roster), choose weekday, enter post author, upload multiple screenshot images, close each day/week, and keep the check in the archive.
- **Chat Subscriptions:** create a weekly one-time check; enter each participant, source account (the account used to check), target account (the account whose subscription state is being checked), and public/private status; upload screenshots per participant.
- **Archive:** browse past checks and download saved check metadata as CSV.
- SQLite stores checks, participants, dates, posts, screenshot records and files locally.

## Run locally
1. Install Python 3.11+.
2. Install dependencies: `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env`.
4. Create a Telegram bot with BotFather and set its token as `BOT_TOKEN`.
5. Get your numeric Telegram user ID using the bot's `/id` command after launch (or an ID helper), then set `ADMIN_ID`.
6. Run `python bot.py`.

## Important status
The current code is the first integrated bot implementation for data collection, week/day/post workflows, subscription account pairs, local SQLite/file persistence, archive browsing, and CSV export. **It does not yet perform reliable automatic visual recognition of Instagram likes/comments/following lists, calculate final activity/absence counts, or identify mutual/non-mutual subscriptions from screenshots.** Those require a tested OCR/vision pipeline and a review screen; the bot explicitly does not fabricate results.

## Hosting and persistence
A public GitHub repository does not run a Telegram bot by itself. Deployment needs a host that supports a continuously running Python process, environment secrets, and persistent disk/volume for `data/` and `uploads/`. Do not deploy on an ephemeral filesystem if you need to keep original screenshots and the archive. Free host tiers can sleep, limit runtime, or delete local files; check the current provider conditions before choosing one.

Never commit the real `.env` or bot token.
