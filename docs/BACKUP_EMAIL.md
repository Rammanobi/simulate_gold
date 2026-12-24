# Backup email setup

Paper trading only; no real money. The daily report email is normally sent at 15:45 IST by the Claude
`daily_report` routine through the Gmail connector. When Claude is unavailable (usage limit), `report-retry.yml`
retries it (30 min after the close, then 60 min, then every 2 h).

**Guarantee (owner approval 2026-10-29):** if by `report.backup_after` (`config/params.yaml`, `"16:30"` IST) on a
trading day the report is not SENT (routine commit plus `reports/daily/D.sent.json`), `report-retry.yml` sends a
**backup email** at once, once. Extra crons at 16:30, 16:45, 17:00 and 17:30 IST make a run land right after 16:30;
GitHub may be late (up to ~9 h seen), so `engine-relay` also dispatches the workflow at 16:35 IST when the report is not sent
(`docs/RELAY.md`). Any run after 16:30 qualifies because the tool uses real time. Rules:

- After the backup, `state/report_retry.json` gets the status `backup_sent`: no second backup, and no more Claude
  retries for that day (saves usage). If Claude sends its report later anyway, nothing else happens.
- Before 16:30 the Claude retries run as before. Weekends and holidays: nothing is sent.
- `backup_sent` is pushed to main **before** sending; if that push fails nothing is sent. If the send fails the claim is
  released, the run fails and the next run tries again. A run killed between claim and send sends nothing (use `force_backup`).
- The old "after 8 failed retries" path (`GIVE_UP`) remains only as a legacy fallback and is normally unreachable.

- `tools/backup_email.py` builds the normal report with Python (numbers from the logs, no AI) and sends it with
  Gmail SMTP (`smtp.gmail.com:465`, SSL) to the single address in `REPORT_EMAIL`.
- Subject: the normal one plus ` · backup (Claude unavailable)`; it always starts with "Metals Daybook".
- If `DEEPSEEK_API_KEY` is set and Claude wrote no market notes for that day, a short DeepSeek summary paragraph
  (plain text, every number checked against the facts) is put in a labelled banner at the top. If DeepSeek fails,
  the deterministic report still goes.
- `state/report_retry.json` then gets the status `backup_sent`, so it is never sent twice.
- Addresses and the password are never printed or committed; logs show the recipient fully masked (first letter + `***` + `@***`; the domain is never shown).

## Owner steps (one time)

1. On the Google account that will **send** the email, turn on **2-Step Verification**
   (Google Account, Security, 2-Step Verification). App passwords need it.
2. Create an **App password** at https://myaccount.google.com/apppasswords (any name, for example "simgold backup").
   Google shows a 16-character password once; copy it.
3. Add three repository secrets at https://github.com/Rammanobi/simulate_gold/settings/secrets/actions
   (New repository secret):
   - `SMTP_USER`: the sending Gmail address (the account from step 1)
   - `SMTP_APP_PASSWORD`: the 16-character app password from step 2 (spaces are fine)
   - `REPORT_EMAIL`: the one address that receives the report (it may be the same Gmail address)
4. Optional: `DEEPSEEK_API_KEY` (already used by `fallback.yml`) adds the summary paragraph.

Never put any of these values in a file in the repository: it is public.

Without the three secrets the workflow writes "Backup email not configured: add SMTP_USER, SMTP_APP_PASSWORD,
REPORT_EMAIL secrets" to the run summary and does nothing else.

## Test it

Actions, **report-retry**, Run workflow: set `date` to a trading day (YYYY-MM-DD) and tick `force_backup`. The backup
email for that day is sent at once (same safety checks) and the run summary shows the subject, the masked recipient
and the sizes. Locally, `python tools/backup_email.py --date D --dry-run` builds it and sends nothing.

Note: `fallback.yml` has its own optional SMTP path that uses different secrets (`SMTP_HOST`, `SMTP_PASS`); setting
only the three secrets above does not turn that one on.

## Morning email (sent by GitHub, no Claude)

`morning-email.yml` runs `tools/morning_email.py`, which builds the compact morning email with
`python tools/send_report.py --date D --kind morning` and sends it through the same Gmail SMTP path and the same three
secrets as the backup email (subject from the renderer, always starting "Metals Daybook", no backup suffix; exactly one
recipient, `REPORT_EMAIL`).

- **Off by default:** `report.morning_email: false` in `config/params.yaml`. The owner turns it on after the compact email
  (`--kind morning`) has merged. Until the renderer exists the tool prints "morning renderer not available yet" and exits 0.
- **Triggers:** the engine relay dispatches the workflow at about 08:55 IST; fallback crons at 08:50 and 09:20 IST on weekdays.
- **Guards (never bypassed):** NSE trading days only; only before 11:00 IST (otherwise "too late, skipped", exit 0; GitHub
  crons can run hours late); once per day (marker `state/morning_sent.json` `{date, sent_at, status}`; a `claimed` marker is committed and pushed BEFORE sending, so a failed push can never cause a second email; if the claim cannot be pushed nothing is sent).
- **Manual run:** Actions, **morning-email**, Run workflow. `force` bypasses only the `morning_email` switch; `dry_run`
  builds and validates, sends nothing and writes no marker; `date` must be today.
- The subject must start "Metals Daybook" and contain no emoji or symbol characters; 11:00 IST is re-checked right before sending.
- A failed send exits 1 and releases the claim, so the next trigger tries again (still before 11:00 IST).
