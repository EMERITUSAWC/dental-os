# Changes in 0.150: a start day on each row of a tariff list

Since 0.133 a tariff list could be imported with one start day for the whole file. A payer's list often gives each group its own effective
date, so a file like that had to be cut into several files, one per day. This version lets the file carry the day on each row.

Numbered 0.150, not 0.137: another build had already used 0.136 to 0.144 on its own unmerged branch (`renumber-0.130-0.138`), so the next
free number on main would have collided with it.

## What a clinic can do

- **Add a starts on column to the import file** (managers). It is optional. The four columns that were needed (code, name, applies to, price)
  are still the only ones that must be there. The column can sit anywhere and can be called starts on, start, start date, starts, effective
  from, effective, effective date, from or valid from (capitals and underscores do not matter).
- **A row's own day beats the day given for the file.** A blank cell uses the day given for the file. With neither, the price changes at once,
  as before.
- **A group that is new takes its price at once**, whatever its row says, because it has no earlier price to keep. This is the same rule as 0.133.
- **A list for a payer** works the same way: the row's day dates that payer's price and the payer's single price stays for earlier days (0.134).
- **A bad day on one row** (not a real calendar day, a day typed another way such as 01/08/2026, or outside 2000 to 2100) is listed with its line
  number and the reason. That row is skipped and the others go in. A bad day given for the whole file still refuses the file, as before.
- **Excel dates work.** A date cell, with or without a time, and a day typed as text are both read. The time is dropped.
- **The result card** shows how many rows had a day of their own. It shows nothing about it when no row had one.

## Rules the code keeps

- Nothing is saved until the manager ticks Import for real. A check of the file saves nothing, and a failure part way saves nothing.
- A charge already made never changes. A visit that ended before a row's day is charged the old price, even if it is charged later.
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31, as year-month-day (a time after it is allowed only in a cell).
- The audit line says how many rows had their own day, for example `0 new, 2 changed, 1 not read, 2 with their own day`. It never holds a
  code, a name or a day typed by someone. With no row day the line is the same as before.
- The download stays four columns (0.136). A file taken out and brought back in is unchanged by this.
- No new table, no new column, so no privacy entry. One new French file, `i18n_fr_staff150.py`.

## What it does not do

- The download does not write a starts on column, so a list with several dated prices per group cannot be taken out and brought back in as one file.
- A row cannot remove a dated price. Use the Price changes section for that.
- A new group cannot be given a future price in one step: it takes the price now and the next list can date a change.
- The payer's own Price list page (`/finance/payers/<id>/fees`) lists ordinary treatments only. Tariff group prices, dated or not, are on the
  tariff page with the payer chosen. Earlier notes (0.134 and 0.136) said that page "still shows only the single price"; that was a misreading
  of the code, because groups are not on that page at all.

## What was checked

(To be filled in after the whole suite has run.)
