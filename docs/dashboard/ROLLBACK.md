# Going back from the Daily view

## Email
Set `report.portfolio_style: COMPACT` in `config/params.yaml`. The email layout and the subject line are then as before
(a day with a profit is marked "(green)" again, even below ₹1,00,000).

## Dashboard
The switch above does not change the dashboard page. To take the Daily view off it, restore the page template from just
before the Daily view was merged, then rebuild it:

```
M=$(git log origin/main --merges --grep='#126 ' --format=%H -1)   # the merge of PR #126
git checkout "$M^1" -- docs/dashboard/template.html
python tools/build_dashboard_page.py --out /tmp/dashboard.html
```

If PR #126 was squash-merged, `M` is empty: use
`M=$(git log origin/main --grep='(#126)' --format=%H -1)` and the same `git checkout "$M^1" -- …` line.

Publish `/tmp/dashboard.html` to the URL in `config/dashboard_url.txt`. Remove
`test_dashboard_template_draws_the_daily_view` from `tests/test_daily_view.py` in the same commit.
